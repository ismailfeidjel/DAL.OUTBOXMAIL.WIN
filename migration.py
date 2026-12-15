"""
ترحيل بيانات برنامج البريد الصادر القديم إلى البرنامج الجديد.

ضمانات صارمة:
- قاعدة البيانات القديمة تُفتح للقراءة فقط (mode=ro) ولا تُعدَّل أبدًا.
- الملفات القديمة تُنسخ فقط؛ لا تُنقل ولا تُحذف ولا تُستبدل.
- إعادة التشغيل آمنة (idempotent) عبر جدول legacy_map وبصمة الملف SHA-256.
- لا إعادة ترقيم صامتة: الرقم المكرر/غير الرقمي يبقى في مرجع المراسلة
  (ref_no) وتُضاف ملاحظة «رقم قديم: X» ويظهر في التقرير.
- يُرحَّل إلى مخطط البريد الوارد المنسوخ نفسه دون تغيير واجهته:
  senders = المرسل إليهم، received_date = تاريخ الإصدار.
- معاينة (dry-run) قبل أي كتابة، وتقرير CSV بكل سجل وما حدث له.
"""

import csv
import hashlib
import os
import re
import shutil
import sqlite3
from datetime import date, datetime

import paths
import repository as repo
from config import MONTHS_AR
from database import db, init_db
from paths import full_path, rel_path_for, safe_name, unique_rel
from pdf_tools import import_file_info, make_import_writer


IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}
SUPPORTED_EXTS = IMAGE_EXTS | {".pdf"}
UNKNOWN_RECIPIENT = "غير معروف"
EMPTY_SUBJECT = "بدون موضوع"

FLAG_LABELS = {
    "ready": "جاهز",
    "missing_file": "ملف مفقود (يُستورد السجل بدونه)",
    "duplicate_number": "رقم مكرر (يُحفظ الرقم القديم ويُعطى رقم حر)",
    "non_numeric_number": "رقم غير رقمي (يُحفظ ويُعطى رقم حر)",
    "image_to_pdf": "صورة تُحوَّل إلى PDF",
    "already_migrated": "مرحّل سابقًا (يُتخطى)",
    "duplicate_hash": "ملف مطابق لملف مرحّل (يُتخطى)",
    "orphan": "ملف يتيم بلا سجل في القاعدة القديمة",
    "empty_recipient": "مرسل إليه فارغ (يُستعمل «غير معروف»)",
    "empty_subject": "موضوع فارغ (يُستعمل «بدون موضوع»)",
    "invalid_date": "تاريخ قديم غير صالح (استُعمل تاريخ المسح)",
    "moved_file_found": "وُجد الملف في مكان مختلف عن المسار القديم",
    "conversion_failed": "فشل تحويل الصورة (نُسخ الأصل كما هو)",
    "error": "خطأ",
}

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest()


def _clean_name(name):
    return " ".join(str(name or "").split())


def _recipient_key(name):
    # مسافات وحالة أحرف فقط؛ لا دمج ة/ه أو ي/ى حتى لا تختلط جهات مختلفة
    return _clean_name(name).casefold()


def read_old_rows(old_db):
    """يقرأ سجلات القاعدة القديمة للقراءة فقط. يرفع ValueError برسالة واضحة."""
    if not old_db or not os.path.isfile(old_db):
        raise ValueError("ملف قاعدة البيانات القديمة غير موجود: " + str(old_db))
    uri = "file:" + os.path.abspath(old_db).replace("\\", "/") + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as e:
        raise ValueError(f"تعذّر فتح قاعدة البيانات القديمة: {e}") from e
    conn.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if "mail" not in tables:
            raise ValueError("هذا الملف ليس قاعدة برنامج البريد الصادر القديم "
                             "(لا يوجد جدول mail).")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(mail)")}
        wanted = ["id", "number", "subject", "recipient", "year", "month",
                  "scan_date", "folder_path", "file_name", "notes"]
        select = ", ".join(c if c in cols else f"NULL AS {c}" for c in wanted)
        rows = [dict(r) for r in conn.execute(
            f"SELECT {select} FROM mail ORDER BY id")]
    except sqlite3.Error as e:
        raise ValueError(f"تعذّرت قراءة قاعدة البيانات القديمة: {e}") from e
    finally:
        conn.close()
    return rows


def _index_old_root(old_root):
    """فهرس ملفات المجلد القديم: اسم الملف -> مساراته، وكل الملفات المدعومة."""
    by_name, all_files = {}, []
    if old_root and os.path.isdir(old_root):
        for folder, _dirs, files in os.walk(old_root):
            for name in files:
                path = os.path.join(folder, name)
                if os.path.splitext(name)[1].lower() in SUPPORTED_EXTS:
                    all_files.append(path)
                    by_name.setdefault(name.casefold(), []).append(path)
    return by_name, all_files


def _locate_file(row, old_root, by_name):
    """يجد ملف السجل حتى لو نُقل المجلد أو تغيّر الجهاز. يرجع (مسار, نُقل؟)."""
    folder_path = (row.get("folder_path") or "").strip()
    file_name = (row.get("file_name") or "").strip()
    if folder_path and file_name:
        direct = os.path.join(folder_path, file_name)
        if os.path.isfile(direct):
            return direct, False
    if not file_name:
        return None, False
    if old_root:
        # نفس اسم مجلد السجل تحت الجذر الجديد
        if folder_path:
            base = os.path.basename(folder_path.replace("\\", "/").rstrip("/"))
            cand = os.path.join(old_root, base, file_name)
            if os.path.isfile(cand):
                return cand, True
        cand = os.path.join(old_root, file_name)
        if os.path.isfile(cand):
            return cand, True
    matches = by_name.get(file_name.casefold(), [])
    if matches:
        if folder_path:
            base = os.path.basename(folder_path.replace("\\", "/").rstrip("/")).casefold()
            for m in matches:
                if os.path.basename(os.path.dirname(m)).casefold() == base:
                    return m, True
        return sorted(matches)[0], True
    return None, False


def _parse_issue_date(row):
    """(issue_date, precision, year, invalid?) — القديم يعرف السنة والشهر فقط."""
    try:
        year, month = int(row.get("year")), int(row.get("month"))
    except (TypeError, ValueError):
        year = month = 0
    if 1900 <= year <= 2100 and 1 <= month <= 12:
        return f"{year:04d}-{month:02d}-01", "month", year, False
    scan = str(row.get("scan_date") or "")[:10]
    try:
        d = date.fromisoformat(scan)
        return d.isoformat(), "day", d.year, True
    except ValueError:
        today = date.today()
        return today.isoformat(), "day", today.year, True


def _parse_number(raw):
    """العدد الصحيح في بداية الرقم القديم أو None."""
    text = str(raw or "").strip().translate(_AR_DIGITS)
    m = re.match(r"(\d+)", text)
    if not m:
        return None
    seq = int(m.group(1))
    return seq if seq >= 1 else None


def _parse_orphan(path, old_root):
    """استخراج الرقم/الموضوع/المرسل إليه/التاريخ من اسم مجلد قديم إن أمكن:
    {num}_{subject}_{recipient}_{year}-{month}"""
    folder = os.path.basename(os.path.dirname(path))
    info = {"number": "", "subject": folder or os.path.splitext(
                os.path.basename(path))[0],
            "recipient": UNKNOWN_RECIPIENT, "year": None, "month": None}
    parts = folder.split("_")
    if len(parts) >= 4:
        m = re.match(r"(\d{4})-(\d{1,2})$", parts[-1])
        if m:
            info["number"] = parts[0]
            info["recipient"] = parts[-2] or UNKNOWN_RECIPIENT
            info["subject"] = "_".join(parts[1:-2]) or info["subject"]
            info["year"], info["month"] = int(m.group(1)), int(m.group(2))
    try:
        mtime = datetime.fromtimestamp(os.path.getmtime(path))
    except OSError:
        mtime = datetime.now()
    info["scan_date"] = mtime.strftime("%Y-%m-%d %H:%M")
    return info


def _ensure_new_db(new_root):
    """يوجّه البرنامج إلى مجلد البيانات الجديد ويهيئ قاعدته إن لزم."""
    if paths.READ_ONLY:
        raise PermissionError("وضع الاطلاع فقط: لا يمكن الترحيل من هذا الجهاز.")
    if os.path.abspath(paths.ROOT or "") != os.path.abspath(new_root):
        paths.setup_paths(new_root)
    init_db()
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS legacy_map(
            old_id TEXT PRIMARY KEY, old_hash TEXT DEFAULT '',
            new_mail_id INTEGER, migrated_at TEXT DEFAULT '')""")


def _find_sender(name):
    """مرسل إليه موجود بمطابقة المسافات وحالة الأحرف فقط (لا ة/ه ولا ي/ى)."""
    key = _recipient_key(name)
    with db() as c:
        for row in c.execute("SELECT id, name FROM senders"):
            if _recipient_key(row["name"]) == key:
                return row
    return None


def plan_migration(old_db, old_root, new_root, include_orphans=False):
    """معاينة كاملة دون كتابة أي مراسلة أو ملف (dry-run).

    يرجع قاموسًا فيه items (خطة كل سجل) وcounts وtotals.
    """
    _ensure_new_db(new_root)
    rows = read_old_rows(old_db)
    by_name, all_files = _index_old_root(old_root)

    with db() as c:
        legacy = {r["old_id"]: dict(r) for r in c.execute("SELECT * FROM legacy_map")}
        existing_hashes = {r["old_hash"]: r["old_id"] for r in c.execute(
            "SELECT old_id, old_hash FROM legacy_map WHERE old_hash<>''")}
        taken = {(r["year"], r["seq"]) for r in c.execute("SELECT year, seq FROM mail")}
        counters = {r["year"]: r["last_seq"] for r in c.execute(
            "SELECT year, last_seq FROM counters")}
        live_ids = {r["id"] for r in c.execute("SELECT id FROM mail")}
    for (y, s) in taken:
        counters[y] = max(counters.get(y, 0), s)

    def alloc(year):
        counters[year] = counters.get(year, 0) + 1
        while (year, counters[year]) in taken:
            counters[year] += 1
        taken.add((year, counters[year]))
        return counters[year]

    items, referenced = [], set()
    seen_hashes = dict(existing_hashes)

    def plan_one(old_id, raw, orphan_path=None):
        flags = []
        subject = _clean_name(raw.get("subject"))
        recipient = _clean_name(raw.get("recipient"))
        if not subject:
            subject, _ = EMPTY_SUBJECT, flags.append("empty_subject")
        if not recipient:
            recipient, _ = UNKNOWN_RECIPIENT, flags.append("empty_recipient")
        issue_date, precision, year, invalid = _parse_issue_date(raw)
        if invalid:
            flags.append("invalid_date")
        if orphan_path:
            found, moved = orphan_path, False
            flags.append("orphan")
        else:
            found, moved = _locate_file(raw, old_root, by_name)
        if found:
            referenced.add(os.path.normcase(os.path.abspath(found)))
            if moved:
                flags.append("moved_file_found")
        else:
            flags.append("missing_file")
        file_hash = _sha256(found) if found else ""

        item = {
            "old_id": str(old_id), "raw_number": str(raw.get("number") or ""),
            "subject": subject, "recipient": recipient,
            "old_year": raw.get("year"), "old_month": raw.get("month"),
            "scan_date": str(raw.get("scan_date") or ""),
            "old_notes": str(raw.get("notes") or ""),
            "issue_date": issue_date, "date_precision": precision, "year": year,
            "source_file": found or "", "file_hash": file_hash,
            "flags": flags, "seq": None, "legacy_number": "",
            "action": "import", "new_mail_id": None,
        }

        previous = legacy.get(str(old_id))
        if previous and previous["new_mail_id"] in live_ids:
            item.update(action="skip", new_mail_id=previous["new_mail_id"])
            flags.append("already_migrated")
            return item
        if file_hash and file_hash in seen_hashes \
                and seen_hashes[file_hash] != str(old_id):
            item.update(action="skip")
            flags.append("duplicate_hash")
            return item
        if file_hash:
            seen_hashes[file_hash] = str(old_id)

        parsed = _parse_number(raw.get("number"))
        if parsed is None:
            flags.append("non_numeric_number")
            item["legacy_number"] = item["raw_number"].strip()
            item["seq"] = alloc(year)
        elif (year, parsed) in taken:
            flags.append("duplicate_number")
            item["legacy_number"] = item["raw_number"].strip()
            item["seq"] = alloc(year)
        else:
            item["seq"] = parsed
            taken.add((year, parsed))
            counters[year] = max(counters.get(year, 0), parsed)

        if found and os.path.splitext(found)[1].lower() in IMAGE_EXTS:
            flags.append("image_to_pdf")
        if not flags:
            flags.append("ready")
        return item

    for row in rows:
        items.append(plan_one(row["id"], row))

    orphans = []
    if include_orphans:
        for path in sorted(all_files):
            if os.path.normcase(os.path.abspath(path)) in referenced:
                continue
            info = _parse_orphan(path, old_root)
            raw = {"number": info["number"], "subject": info["subject"],
                   "recipient": info["recipient"], "year": info["year"],
                   "month": info["month"], "scan_date": info["scan_date"],
                   "notes": ""}
            rel = os.path.relpath(path, old_root) if old_root else path
            orphans.append(plan_one(f"orphan:{rel}", raw, orphan_path=path))

    counts = {}
    for item in items + orphans:
        for flag in item["flags"]:
            counts[flag] = counts.get(flag, 0) + 1
    recipients_new = set()
    for item in items + orphans:
        if item["action"] == "import" and \
                _find_sender(item["recipient"]) is None:
            recipients_new.add(_recipient_key(item["recipient"]))
    return {
        "old_db": old_db, "old_root": old_root, "new_root": new_root,
        "include_orphans": include_orphans,
        "items": items, "orphans": orphans,
        "counts": counts,
        "totals": {
            "old_rows": len(rows),
            "to_import": sum(1 for i in items if i["action"] == "import"),
            "to_skip": sum(1 for i in items if i["action"] == "skip"),
            "orphans": len(orphans),
            "orphans_to_import": sum(1 for i in orphans if i["action"] == "import"),
            "new_recipients": len(recipients_new),
        },
    }


def _recipient_id(name, cache):
    key = _recipient_key(name)
    if key in cache:
        return cache[key]
    existing = _find_sender(name)
    rid = existing["id"] if existing else repo.add_sender(
        {"name": name, "category": "أخرى", "address": "", "phone": "",
         "notes": ""})
    cache[key] = rid
    return rid


def _copy_source(item, folder_name):
    """ينسخ/يحوّل ملف السجل إلى مكانه الجديد. يرجع (rel_path, pages, flags).

    الملف المفقود: مسار متوقع غير موجود، فتظهر علامة «ملف مفقود» نفسها
    في الوارد (الجدول والمعاينة والفتح تتعامل معه بأمان)."""
    rel = unique_rel(rel_path_for(folder_name, item["year"], item["seq"],
                                  item["subject"]))
    src = item["source_file"]
    if not src:
        return rel, 0, []
    ext = os.path.splitext(src)[1].lower()
    dst = full_path(rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if ext == ".pdf":
        shutil.copy2(src, dst)
        try:
            pages = import_file_info(dst)["pages"]
        except Exception:
            pages = 1
        return rel, pages, []
    # صورة: تحويل إلى PDF بأداة الاستيراد نفسها، وعند الفشل نسخ الأصل
    try:
        pages = import_file_info(src)["pages"]
        make_import_writer([src], item["issue_date"])(dst, item["seq"],
                                                      item["year"])
        return rel, pages, []
    except Exception:
        if os.path.exists(dst):
            try:
                os.remove(dst)
            except OSError:
                pass
        rel = unique_rel(rel[:-len(".pdf")] + ext)
        dst = full_path(rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        return rel, 1, ["conversion_failed"]


REPORT_HEADERS = ["old_id", "old_number", "subject", "recipient", "old_year",
                  "old_month", "status", "flags", "new_mail_id", "new_number",
                  "legacy_number", "source_file", "new_rel_path", "note"]


def _write_report(rows, new_root):
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(new_root, f"migration_report_{stamp}.csv")
    n = 2
    while os.path.exists(path):
        path = os.path.join(new_root, f"migration_report_{stamp}_{n}.csv")
        n += 1
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=REPORT_HEADERS)
        w.writeheader()
        w.writerows(rows)
    return path


def execute_migration(plan, progress=None):
    """ينفّذ خطة معاينة. يرجع ملخصًا فيه مسار التقرير والتحقق من الأعداد."""
    _ensure_new_db(plan["new_root"])
    cache, report = {}, []
    imported = skipped = errors = 0
    all_items = plan["items"] + plan["orphans"]
    for index, item in enumerate(all_items, 1):
        if progress:
            progress(index, len(all_items), item)
        flags = list(item["flags"])
        note_parts = []
        try:
            if item["action"] == "skip":
                skipped += 1
                status = "skipped"
                new_id = item["new_mail_id"]
                if "duplicate_hash" in flags:
                    # ربطه بالسجل الموجود حتى تبقى إعادة التشغيل ثابتة
                    with db() as c:
                        row = c.execute(
                            "SELECT new_mail_id FROM legacy_map WHERE old_hash=?",
                            (item["file_hash"],)).fetchone()
                        new_id = row["new_mail_id"] if row else None
                        c.execute(
                            "INSERT INTO legacy_map(old_id,old_hash,new_mail_id,"
                            "migrated_at) VALUES(?,?,?,?) ON CONFLICT(old_id) "
                            "DO UPDATE SET old_hash=excluded.old_hash,"
                            "new_mail_id=excluded.new_mail_id",
                            (item["old_id"], item["file_hash"], new_id,
                             datetime.now().isoformat(timespec="seconds")))
                rel = ""
            else:
                rid = _recipient_id(item["recipient"], cache)
                with db() as c:
                    folder_name = c.execute(
                        "SELECT folder_name FROM senders WHERE id=?",
                        (rid,)).fetchone()["folder_name"] or safe_name(item["recipient"])
                rel, pages, extra = _copy_source(item, folder_name)
                flags += [f for f in extra if f not in flags]
                notes = item["old_notes"].strip()
                if item["legacy_number"]:
                    note_parts.append(f"رقم قديم: {item['legacy_number']}")
                if item["date_precision"] == "month":
                    month = int(item["issue_date"][5:7])
                    note_parts.append(
                        f"التاريخ القديم: {MONTHS_AR[month - 1]} {item['year']}")
                if "missing_file" in flags:
                    note_parts.append("ملف مفقود عند الترحيل من البرنامج القديم")
                if "orphan" in flags:
                    note_parts.append("ملف يتيم رُحّل من المجلد القديم")
                full_notes = " | ".join(p for p in [notes, *note_parts] if p)
                scan_date = item["scan_date"][:16] or datetime.now().strftime(
                    "%Y-%m-%d %H:%M")
                with db() as c:
                    cur = c.execute(
                        """INSERT INTO mail(year,seq,received_date,scan_date,
                           sender_id,dept_id,subject,importance,reply_status,
                           due_date,reply_no,reply_date,ref_no,ref_date,pages,
                           rel_path,notes,doc_type,dispatch_status,
                           dispatch_method,dispatch_date,attachments_count)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (item["year"], item["seq"], item["issue_date"],
                         scan_date, rid, None, item["subject"], "عادي", "none",
                         "", "", "", item["legacy_number"] or "", "", pages,
                         rel, full_notes, "أخرى",
                         # السجلات القديمة كانت صادرة فعلًا؛ تُعلَّم «تم الإرسال»
                         # دون طريقة/تاريخ لأنهما غير معروفين
                         "تم الإرسال", "", "", 0))
                    new_id = cur.lastrowid
                    c.execute(
                        "INSERT INTO counters(year,last_seq) VALUES(?,?) "
                        "ON CONFLICT(year) DO UPDATE SET "
                        "last_seq=MAX(last_seq,excluded.last_seq)",
                        (item["year"], item["seq"]))
                with db() as c:
                    c.execute(
                        "INSERT INTO legacy_map(old_id,old_hash,new_mail_id,"
                        "migrated_at) VALUES(?,?,?,?) ON CONFLICT(old_id) "
                        "DO UPDATE SET old_hash=excluded.old_hash,"
                        "new_mail_id=excluded.new_mail_id,"
                        "migrated_at=excluded.migrated_at",
                        (item["old_id"], item["file_hash"], new_id,
                         datetime.now().isoformat(timespec="seconds")))
                imported += 1
                status = "imported"
        except Exception as e:                     # سجل واحد فاسد لا يوقف الباقي
            errors += 1
            status, new_id, rel = "error", None, ""
            flags.append("error")
            note_parts.append(str(e))
        report.append({
            "old_id": item["old_id"], "old_number": item["raw_number"],
            "subject": item["subject"], "recipient": item["recipient"],
            "old_year": item["old_year"] if item["old_year"] is not None else "",
            "old_month": item["old_month"] if item["old_month"] is not None else "",
            "status": status,
            "flags": ";".join(flags),
            "new_mail_id": new_id or "",
            "new_number": f"{item['seq']}/{item['year']}" if item["seq"] else "",
            "legacy_number": item["legacy_number"],
            "source_file": item["source_file"],
            "new_rel_path": rel,
            "note": " | ".join(note_parts),
        })
    report_path = _write_report(report, plan["new_root"])
    old_rows = plan["totals"]["old_rows"]
    accounted = sum(1 for r in report if not str(r["old_id"]).startswith("orphan:"))
    return {
        "imported": imported, "skipped": skipped, "errors": errors,
        "old_rows": old_rows, "orphans": len(plan["orphans"]),
        "report_path": report_path,
        "verified": accounted == old_rows,
        "counts": plan["counts"],
    }


def run_migration(old_db, old_root, new_root, include_orphans=False,
                  dry_run=False, progress=None):
    """معاينة ثم (إن لم تكن dry-run) تنفيذ. يرجع (plan, summary|None)."""
    plan = plan_migration(old_db, old_root, new_root, include_orphans)
    if dry_run:
        return plan, None
    return plan, execute_migration(plan, progress=progress)


def format_plan(plan):
    lines = [f"سجلات القاعدة القديمة: {plan['totals']['old_rows']}",
             f"ستُستورد: {plan['totals']['to_import']}   "
             f"ستُتخطى: {plan['totals']['to_skip']}",
             f"مرسل إليهم جدد: {plan['totals']['new_recipients']}"]
    if plan["include_orphans"]:
        lines.append(f"ملفات يتيمة ستُستورد: {plan['totals']['orphans_to_import']}")
    for flag, n in sorted(plan["counts"].items()):
        lines.append(f"  - {FLAG_LABELS.get(flag, flag)}: {n}")
    return "\n".join(lines)

"""
عمليات المراسلات والمرسل إليهم والمصالح: إنشاء، تعديل، استعلام، ترقيم.
"""

import os
import re
import shutil
import unicodedata
from datetime import date, datetime, timedelta

import paths
from database import db
from paths import full_path, rel_path_for, safe_name, unique_rel
from pdf_tools import make_placeholder_pdf


_ARABIC_REPLACEMENTS = str.maketrans({
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",
    "ؤ": "و", "ئ": "ي", "ة": "ه", "ى": "ي",
    "ی": "ي", "ک": "ك", "ۀ": "ه",
    **{chr(0x660 + i): str(i) for i in range(10)},
    **{chr(0x6F0 + i): str(i) for i in range(10)},
})
_ARABIC_MARKS = set("ًٌٍَُِّْٰـ")
_ARABIC_MARKS.update(chr(code) for code in range(0x6D6, 0x6EE))

TRASH_DAYS = 30
ACTIVE_MAIL_SQL = "(m.deleted_at IS NULL OR m.deleted_at='')"


def normalize_arabic_with_map(text):
    """تطبيع عربي للبحث مع خريطة من كل حرف مطبّع إلى موضعه في النص الأصلي."""
    chars, positions = [], []
    pending_space = None
    for index, raw_char in enumerate(str(text or "")):
        for char in unicodedata.normalize("NFKC", raw_char):
            if char in _ARABIC_MARKS:
                continue
            char = char.translate(_ARABIC_REPLACEMENTS).casefold()
            if char.isspace():
                if chars and pending_space is None:
                    pending_space = index
                continue
            if pending_space is not None:
                chars.append(" ")
                positions.append(pending_space)
                pending_space = None
            # casefold قد يحوّل حرفًا واحدًا إلى أكثر من حرف في لغات أخرى.
            for normalized_char in char:
                chars.append(normalized_char)
                positions.append(index)
    return "".join(chars), positions


def normalize_arabic(text):
    """تجاهل الهمزات والتاء المربوطة والياء والتشكيل عند البحث."""
    return normalize_arabic_with_map(text)[0]


def next_seq(year):
    """الرقم التالي من جدول العدّاد (لا يُعاد استخدام رقم محذوف أبدًا)."""
    with db() as c:
        r = c.execute("SELECT last_seq FROM counters WHERE year=?", (year,)).fetchone()
    return (r["last_seq"] if r else 0) + 1


def unique_folder_name(name, exclude_id=None):
    """اسم مجلد آمن لا يتصادم مع مجلد مرسل إليه آخر أو مجلد غير فارغ."""
    base = safe_name(name)
    with db() as c:
        used = {r["folder_name"].casefold() for r in c.execute(
            "SELECT id,folder_name FROM senders WHERE folder_name<>''")
            if exclude_id is None or r["id"] != exclude_id}
    cand, n = base, 2
    while True:
        folder = os.path.join(paths.ROOT, cand)
        folder_free = (not os.path.exists(folder)
                       or (os.path.isdir(folder) and not os.listdir(folder)))
        if cand.casefold() not in used and folder_free:
            return cand
        suffix = f"_{n}"
        cand = f"{base[:100 - len(suffix)]}{suffix}"
        n += 1


def add_sender(v):
    folder_name = unique_folder_name(v["name"])
    with db() as c:
        cur = c.execute(
            "INSERT INTO senders(name,category,address,phone,notes,folder_name) "
            "VALUES(?,?,?,?,?,?)",
            (v["name"], v["category"], v["address"], v["phone"], v["notes"], folder_name))
        sid = cur.lastrowid
    try:
        os.makedirs(os.path.join(paths.ROOT, folder_name), exist_ok=True)
    except OSError:
        with db() as c:
            c.execute("DELETE FROM senders WHERE id=?", (sid,))
        raise
    return sid


def add_dept(name, address="", phone="", notes=""):
    with db() as c:
        return c.execute(
            "INSERT INTO departments(name,address,phone,notes) VALUES(?,?,?,?)",
            (name, address, phone, notes)).lastrowid


def rename_sender_folder(sender_id, old_name, new_name):
    """يعيد تسمية مجلد المرسل إليه وتحديث المسارات. يرجع نص الخطأ أو None."""
    with db() as c:
        row = c.execute("SELECT folder_name FROM senders WHERE id=?",
                        (sender_id,)).fetchone()
    old_f = (row["folder_name"] if row and row["folder_name"] else safe_name(old_name))
    new_f = unique_folder_name(new_name, exclude_id=sender_id)
    if old_f == new_f:
        return None
    od, nd = os.path.join(paths.ROOT, old_f), os.path.join(paths.ROOT, new_f)
    renamed = created = False
    try:
        if os.path.isdir(od):
            if os.path.isdir(nd) and not os.listdir(nd):
                os.rmdir(nd)
            os.rename(od, nd)
            renamed = True
        else:
            os.makedirs(nd, exist_ok=True)
            created = True
    except OSError as e:
        return f"تعذّر إعادة تسمية المجلد (قد يكون ملف مفتوحًا):\n{e}"
    try:
        with db() as c:
            c.execute("UPDATE senders SET folder_name=? WHERE id=?", (new_f, sender_id))
            for r in c.execute(
                    "SELECT id, rel_path, deleted_at, trash_original_path "
                    "FROM mail WHERE sender_id=?", (sender_id,)).fetchall():
                column = "trash_original_path" if r["deleted_at"] else "rel_path"
                parts = re.split(r"[\\/]+", r[column] or "")
                if parts and parts[0]:
                    parts[0] = new_f
                    c.execute(f"UPDATE mail SET {column}=? WHERE id=?",
                              ("\\".join(parts), r["id"]))
    except Exception as e:
        try:
            if renamed and os.path.isdir(nd) and not os.path.exists(od):
                os.rename(nd, od)
            elif created and os.path.isdir(nd) and not os.listdir(nd):
                os.rmdir(nd)
        except OSError:
            pass
        return f"تعذّر تحديث قاعدة البيانات، ولم يكتمل تغيير الاسم:\n{e}"
    return None


def create_mail(v, pages, writer=None):
    """ينشئ سجلًا جديدًا. writer(path, seq, year) يكتب ملف PDF الحقيقي (من المسح)،
    وإن لم يُعطَ يُنشأ ملف تجريبي."""
    year = int(v["received_date"][:4])
    seq = next_seq(year)
    with db() as c:
        sender = c.execute("SELECT name,folder_name FROM senders WHERE id=?",
                           (v["sender_id"],)).fetchone()
        folder_name = sender["folder_name"] or safe_name(sender["name"])
        rel = unique_rel(rel_path_for(folder_name, year, seq, v["subject"]))
        fp = full_path(rel)
        try:
            if writer:
                writer(fp, seq, year)
            else:
                make_placeholder_pdf(fp, pages, f"Sample Mail {seq}-{year}")
            cur = c.execute(
                """INSERT INTO mail(year,seq,received_date,scan_date,sender_id,dept_id,subject,importance,
                   reply_status,due_date,reply_no,reply_date,ref_no,ref_date,pages,rel_path,notes,
                   doc_type,dispatch_status,dispatch_method,dispatch_date,attachments_count)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (year, seq, v["received_date"], datetime.now().strftime("%Y-%m-%d %H:%M"),
                 v["sender_id"], v["dept_id"], v["subject"], v["importance"], v["reply_status"],
                 v["due_date"], v["reply_no"], v["reply_date"], v["ref_no"], v["ref_date"],
                 pages, rel, v["notes"],
                 v.get("doc_type") or "رسالة",
                 v.get("dispatch_status") or "لم تُرسل بعد",
                 v.get("dispatch_method") or "", v.get("dispatch_date") or "",
                 int(v.get("attachments_count") or 0)))
            c.execute("INSERT INTO counters(year,last_seq) VALUES(?,?) "
                      "ON CONFLICT(year) DO UPDATE SET last_seq=MAX(last_seq,excluded.last_seq)",
                      (year, seq))
        except Exception:
            if os.path.exists(fp):
                try:
                    os.remove(fp)
                except OSError:
                    pass
            raise
        return cur.lastrowid


def update_mail(mail_id, v):
    """تعديل مراسلة: ينقل الملف أو يعيد تسميته عند تغيير المرسل إليه أو الموضوع."""
    with db() as c:
        old = c.execute("SELECT * FROM mail WHERE id=?", (mail_id,)).fetchone()
        if old is None or old["deleted_at"]:
            raise ValueError("المراسلة غير موجودة أو موجودة في سلة المحذوفات.")
        sender = c.execute("SELECT name,folder_name FROM senders WHERE id=?",
                           (v["sender_id"],)).fetchone()
    folder_name = sender["folder_name"] or safe_name(sender["name"])
    new_rel = rel_path_for(folder_name, old["year"], old["seq"], v["subject"])
    rel = old["rel_path"]
    moved_from = moved_to = None
    if new_rel != rel:
        op = full_path(rel)
        if os.path.exists(op):
            target = unique_rel(new_rel)
            os.makedirs(os.path.dirname(full_path(target)), exist_ok=True)
            shutil.move(op, full_path(target))       # قد يرفع PermissionError
            moved_from, moved_to = op, full_path(target)
            rel = target
        else:
            rel = new_rel
    try:
        with db() as c:
            c.execute(
                """UPDATE mail SET received_date=?,sender_id=?,dept_id=?,subject=?,importance=?,
                   reply_status=?,due_date=?,reply_no=?,reply_date=?,ref_no=?,ref_date=?,
                   rel_path=?,notes=?,doc_type=?,dispatch_status=?,dispatch_method=?,
                   dispatch_date=?,attachments_count=? WHERE id=?""",
                (v["received_date"], v["sender_id"], v["dept_id"], v["subject"], v["importance"],
                 v["reply_status"], v["due_date"], v["reply_no"], v["reply_date"], v["ref_no"],
                 v["ref_date"], rel, v["notes"],
                 v.get("doc_type") or "رسالة",
                 v.get("dispatch_status") or "لم تُرسل بعد",
                 v.get("dispatch_method") or "", v.get("dispatch_date") or "",
                 int(v.get("attachments_count") or 0), mail_id))
    except Exception:
        if moved_from and moved_to and os.path.exists(moved_to):
            try:
                os.makedirs(os.path.dirname(moved_from), exist_ok=True)
                shutil.move(moved_to, moved_from)
            except OSError:
                pass
        raise


def get_mail(mail_id, include_deleted=False):
    deleted_filter = "" if include_deleted else f" AND {ACTIVE_MAIL_SQL}"
    with db() as c:
        return c.execute(
            f"""SELECT m.*, s.name AS sender, s.category AS cat, d.name AS dept FROM mail m
               JOIN senders s ON s.id=m.sender_id LEFT JOIN departments d ON d.id=m.dept_id
               WHERE m.id=?{deleted_filter}""", (mail_id,)).fetchone()


def query_mails(cat=None, year=None, month=None, reply=None, sender_id=None,
                need_only=False, text="", date_from="", date_to="",
                reply_statuses=None, sender_ids=None):
    sql = ("SELECT m.*, s.name AS sender, s.category AS cat, d.name AS dept FROM mail m "
           "JOIN senders s ON s.id=m.sender_id LEFT JOIN departments d ON d.id=m.dept_id "
           f"WHERE {ACTIVE_MAIL_SQL}")
    a = []
    if cat:
        sql += " AND s.category=?"; a.append(cat)
    if year:
        sql += " AND m.year=?"; a.append(year)
    if month:
        sql += " AND substr(m.received_date,6,2)=?"; a.append(f"{month:02d}")
    if reply:
        sql += " AND m.reply_status=?"; a.append(reply)
    if reply_statuses:
        values = list(reply_statuses)
        sql += f" AND m.reply_status IN ({','.join('?' * len(values))})"
        a += values
    if sender_id:
        sql += " AND m.sender_id=?"; a.append(sender_id)
    if sender_ids:
        values = list(sender_ids)
        sql += f" AND m.sender_id IN ({','.join('?' * len(values))})"
        a += values
    if need_only:
        sql += " AND m.reply_status='need'"
    if date_from:
        sql += " AND m.received_date>=?"; a.append(date_from)
    if date_to:
        sql += " AND m.received_date<=?"; a.append(date_to)
    sql += " ORDER BY m.received_date DESC, m.seq DESC"
    with db() as c:
        rows = c.execute(sql, a).fetchall()
    terms = normalize_arabic(text).split()
    if terms:
        def matches(row):
            keys = ["seq", "subject", "sender", "ref_no", "notes", "doc_type",
                    "dispatch_status", "dispatch_method"]
            if row["importance"] != "سري":
                keys.append("ocr_text")
            haystack = normalize_arabic(" ".join(str(row[key] or "") for key in keys))
            return all(term in haystack for term in terms)
        rows = [row for row in rows if matches(row)]
    return rows


def need_counts():
    with db() as c:
        rows = c.execute("SELECT s.category AS cat, COUNT(*) AS n FROM mail m JOIN senders s "
                         "ON s.id=m.sender_id WHERE m.reply_status='need' "
                         f"AND {ACTIVE_MAIL_SQL} GROUP BY s.category").fetchall()
    return {r["cat"]: r["n"] for r in rows}


def current_year_counts(year=None):
    """عدد مراسلات السنة الحالية: الكلي، وحسب الصنف، وحسب المرسل إليه."""
    year = year or date.today().year
    with db() as c:
        rows = c.execute(
            "SELECT s.category AS cat, m.sender_id AS sender_id, COUNT(*) AS n "
            "FROM mail m JOIN senders s ON s.id=m.sender_id "
            f"WHERE m.year=? AND {ACTIVE_MAIL_SQL} "
            "GROUP BY s.category, m.sender_id", (year,)).fetchall()
    by_cat, by_sender = {}, {}
    for r in rows:
        by_cat[r["cat"]] = by_cat.get(r["cat"], 0) + r["n"]
        by_sender[r["sender_id"]] = r["n"]
    return sum(by_cat.values()), by_cat, by_sender


def senders_by_usage(select_id=None):
    """المرسل إليهم مرتبون بالأكثر استعمالًا، ثم بالاسم عند التساوي."""
    with db() as c:
        return c.execute(
            f"""SELECT s.id, s.name, COUNT(m.id) AS usage_count
                FROM senders s
                LEFT JOIN mail m ON m.sender_id=s.id AND {ACTIVE_MAIL_SQL}
                WHERE s.active=1 OR s.id=?
                GROUP BY s.id, s.name
                ORDER BY usage_count DESC, s.name COLLATE NOCASE""",
            (select_id or -1,)).fetchall()


def _mail_row(mail_id):
    with db() as c:
        return c.execute("SELECT * FROM mail WHERE id=?", (mail_id,)).fetchone()


def trash_mail(mail_id, now=None):
    """ينقل مراسلة وملفها إلى سلة المحذوفات دون حذف السجل أو إعادة رقمها."""
    row = _mail_row(mail_id)
    if row is None:
        raise ValueError("المراسلة غير موجودة.")
    if row["deleted_at"]:
        return row
    original_rel = row["rel_path"]
    trash_name = f"{row['seq']}-{row['year']}-{os.path.basename(original_rel.replace('/', chr(92)))}"
    trash_rel = unique_rel("\\".join(("المحذوفات", trash_name)))
    source, target = full_path(original_rel), full_path(trash_rel)
    moved = False
    if os.path.exists(source):
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.move(source, target)
        moved = True
    deleted_at = (now or datetime.now()).isoformat(timespec="seconds")
    try:
        with db() as c:
            c.execute(
                "UPDATE mail SET rel_path=?, trash_original_path=?, deleted_at=? WHERE id=?",
                (trash_rel, original_rel, deleted_at, mail_id))
    except Exception:
        if moved and os.path.exists(target):
            try:
                os.makedirs(os.path.dirname(source), exist_ok=True)
                shutil.move(target, source)
            except OSError:
                pass
        raise
    return _mail_row(mail_id)


def list_trash():
    """مراسلات سلة المحذوفات، الأحدث حذفًا أولًا."""
    with db() as c:
        return c.execute(
            """SELECT m.*, s.name AS sender, s.category AS cat, d.name AS dept
               FROM mail m JOIN senders s ON s.id=m.sender_id
               LEFT JOIN departments d ON d.id=m.dept_id
               WHERE m.deleted_at IS NOT NULL AND m.deleted_at<>''
               ORDER BY m.deleted_at DESC, m.id DESC""").fetchall()


def trash_count():
    with db() as c:
        return c.execute(
            "SELECT COUNT(*) AS n FROM mail "
            "WHERE deleted_at IS NOT NULL AND deleted_at<>''").fetchone()["n"]


def restore_mail(mail_id):
    """يستعيد مراسلة من السلة إلى مسارها الأصلي، أو اسم فريد عند التصادم."""
    row = _mail_row(mail_id)
    if row is None:
        raise ValueError("المراسلة غير موجودة.")
    if not row["deleted_at"]:
        return row
    trash_rel = row["rel_path"]
    original_rel = row["trash_original_path"] or trash_rel
    restored_rel = unique_rel(original_rel)
    source, target = full_path(trash_rel), full_path(restored_rel)
    moved = False
    if os.path.exists(source):
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.move(source, target)
        moved = True
    else:
        restored_rel = original_rel
    try:
        with db() as c:
            c.execute(
                "UPDATE mail SET rel_path=?, trash_original_path='', deleted_at='' WHERE id=?",
                (restored_rel, mail_id))
    except Exception:
        if moved and os.path.exists(target):
            try:
                os.makedirs(os.path.dirname(source), exist_ok=True)
                shutil.move(target, source)
            except OSError:
                pass
        raise
    return _mail_row(mail_id)


def permanently_delete_mail(mail_id):
    """يحذف سجل مراسلة في السلة وملفها نهائيًا، مع إمكان التراجع عند فشل القاعدة."""
    row = _mail_row(mail_id)
    if row is None:
        return False
    if not row["deleted_at"]:
        raise ValueError("لا يمكن الحذف النهائي إلا من سلة المحذوفات.")
    path = full_path(row["rel_path"])
    staged_path = ""
    if os.path.exists(path):
        staged_path = os.path.join(
            os.path.dirname(path), f".purge_{mail_id}_{datetime.now():%Y%m%d%H%M%S%f}.pdf")
        os.replace(path, staged_path)
    try:
        with db() as c:
            c.execute("DELETE FROM mail WHERE id=? AND deleted_at<>''", (mail_id,))
    except Exception:
        if staged_path and os.path.exists(staged_path):
            try:
                os.replace(staged_path, path)
            except OSError:
                pass
        raise
    if staged_path and os.path.exists(staged_path):
        os.remove(staged_path)
    return True


def purge_expired_trash(days=TRASH_DAYS, now=None):
    """يحذف نهائيًا ما بقي في السلة أكثر من المدة المحددة. يرجع (العدد، الأخطاء)."""
    cutoff = ((now or datetime.now()) - timedelta(days=days)).isoformat(timespec="seconds")
    with db() as c:
        ids = [r["id"] for r in c.execute(
            "SELECT id FROM mail WHERE deleted_at IS NOT NULL AND deleted_at<>'' "
            "AND deleted_at<=? ORDER BY deleted_at", (cutoff,))]
    purged, errors = 0, []
    for mail_id in ids:
        try:
            if permanently_delete_mail(mail_id):
                purged += 1
        except Exception as e:
            errors.append(str(e))
    return purged, errors


def due_reply_reminders(days=7, today=None):
    """مراسلات تتطلب ردًا: المتأخرة والتي يحل أجلها خلال الأيام القادمة."""
    start = today or date.today()
    limit = (start + timedelta(days=days)).isoformat()
    with db() as c:
        return c.execute(
            f"""SELECT m.*, s.name AS sender, s.category AS cat, d.name AS dept
                FROM mail m JOIN senders s ON s.id=m.sender_id
                LEFT JOIN departments d ON d.id=m.dept_id
                WHERE {ACTIVE_MAIL_SQL} AND m.reply_status='need'
                  AND TRIM(COALESCE(m.due_date,''))<>'' AND m.due_date<=?
                ORDER BY m.due_date, m.seq""", (limit,)).fetchall()


def set_ocr_result(mail_id, text, status):
    with db() as c:
        c.execute("UPDATE mail SET ocr_text=?, ocr_status=? WHERE id=?",
                  (text, status, mail_id))


def pending_ocr(limit=20):
    """مراسلات بلا نص OCR بعد (جديدة أو قديمة)، الأحدث أولًا."""
    with db() as c:
        return c.execute(
            f"""SELECT m.id, m.rel_path FROM mail m
                WHERE {ACTIVE_MAIL_SQL} AND COALESCE(m.ocr_status,'') IN ('','pending')
                ORDER BY m.id DESC LIMIT ?""", (limit,)).fetchall()

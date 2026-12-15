"""
اختبار الترحيل من البرنامج القديم ببيانات اصطناعية تغطي:
PDF عادي، JPEG، TIFF متعدد الإطارات، ملف مفقود، رقم مراسلة مكرر وغير رقمي،
مرسل إليه فارغ، مسار قديم من جهاز آخر (نُقل المجلد)، ملف يتيم،
وإعادة التشغيل دون تكرار، وبقاء القديم دون أي تغيير.
التشغيل:  python tests/test_migration.py
"""

import hashlib
import os
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FAILED = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name
          + (f"  {detail}" if detail and not condition else ""))
    if not condition:
        FAILED.append(name)


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def main():
    from PIL import Image
    import migration
    import paths
    import repository as repo
    from pdf_tools import import_file_info, make_placeholder_pdf

    tmp = tempfile.mkdtemp(prefix="out_dal_mig_")
    old_root = os.path.join(tmp, "البريد_الصادر")
    new_root = os.path.join(tmp, "DAL OUTBOX")
    os.makedirs(old_root)

    def old_file(folder, name, kind="pdf", pages=1):
        path = os.path.join(old_root, folder, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if kind == "pdf":
            # محتوى مميز لكل ملف حتى لا تتطابق البصمات
            make_placeholder_pdf(path, pages, f"Old {folder} {name}")
        elif kind == "jpeg":
            Image.new("RGB", (300, 420), "white").save(path, "JPEG")
        elif kind == "tiff":
            frames = [Image.new("RGB", (300, 420), c)
                      for c in ("white", "gray", "silver")]
            frames[0].save(path, "TIFF", save_all=True, append_images=frames[1:])
        return path

    # ملفات قديمة
    f1 = old_file("1_طلب تجهيزات_بلدية بوسعادة_2024-08", "1_20240801_100000.pdf",
                  pages=2)
    f2 = old_file("2_محضر اجتماع_مديرية التجهيزات_2024-08", "2_20240802_100000.jpg",
                  kind="jpeg")
    f3 = old_file("3_جدول إرسال_بلدية بوسعادة_2024-09", "3_20240901_100000.tiff",
                  kind="tiff")
    f_dup = old_file("1_نسخة أخرى_بلدية بوسعادة_2024-08", "1_20240803_100000.pdf")
    f_nonnum = old_file("أ-12_رسالة خاصة_دائرة بوسعادة_2024-10",
                        "x_20241001_100000.pdf")
    f_empty = old_file("7_بدون مرسل_مجهول_2024-10", "7_20241002_100000.pdf")
    # سجل مساره القديم من جهاز آخر، لكن المجلد موجود تحت الجذر الجديد
    f_moved = old_file("9_مراسلة منقولة_بلدية بوسعادة_2024-11",
                       "9_20241101_100000.pdf")
    orphan = old_file("20_ملف يتيم_بلدية بوسعادة_2024-12",
                      "20_20241201_100000.pdf")

    old_db = os.path.join(tmp, "outgoing_mail.db")
    conn = sqlite3.connect(old_db)
    conn.execute("""CREATE TABLE mail(
        id INTEGER PRIMARY KEY AUTOINCREMENT, number TEXT NOT NULL,
        subject TEXT NOT NULL, recipient TEXT NOT NULL, year INTEGER NOT NULL,
        month INTEGER NOT NULL, scan_date TEXT NOT NULL,
        folder_path TEXT, file_name TEXT, notes TEXT)""")
    rows = [
        ("1", "طلب تجهيزات", "بلدية بوسعادة", 2024, 8, "2024-08-01 10:00",
         os.path.dirname(f1), os.path.basename(f1), None),
        ("2", "محضر اجتماع", "مديرية التجهيزات", 2024, 8, "2024-08-02 10:00",
         os.path.dirname(f2), os.path.basename(f2), None),
        ("3", "جدول إرسال", "بلدية بوسعادة ", 2024, 9, "2024-09-01 10:00",
         os.path.dirname(f3), os.path.basename(f3), None),
        ("4", "ملف ضائع", "بلدية بوسعادة", 2024, 9, "2024-09-05 10:00",
         os.path.join(old_root, "4_ملف ضائع_بلدية بوسعادة_2024-09"),
         "4_missing.pdf", None),
        ("1", "نسخة أخرى", "بلدية بوسعادة", 2024, 8, "2024-08-03 10:00",
         os.path.dirname(f_dup), os.path.basename(f_dup), None),
        ("أ-12", "رسالة خاصة", "دائرة بوسعادة", 2024, 10, "2024-10-01 10:00",
         os.path.dirname(f_nonnum), os.path.basename(f_nonnum), None),
        ("7", "بدون مرسل", "", 2024, 10, "2024-10-02 10:00",
         os.path.dirname(f_empty), os.path.basename(f_empty), None),
        ("9", "مراسلة منقولة", "بلدية بوسعادة", 2024, 11, "2024-11-01 10:00",
         r"C:\Users\OTHER\Documents\البريد_الصادر\9_مراسلة منقولة_بلدية بوسعادة_2024-11",
         os.path.basename(f_moved), None),
    ]
    conn.executemany(
        "INSERT INTO mail(number,subject,recipient,year,month,scan_date,"
        "folder_path,file_name,notes) VALUES(?,?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    conn.close()

    before = {p: sha(p) for p in
              [old_db, f1, f2, f3, f_dup, f_nonnum, f_empty, f_moved, orphan]}

    # ── معاينة ────────────────────────────────────────────────────────────────
    plan, summary = migration.run_migration(old_db, old_root, new_root,
                                            include_orphans=True, dry_run=True)
    counts = plan["counts"]
    print(migration.format_plan(plan))
    check("dry-run totals", plan["totals"]["old_rows"] == 8
          and plan["totals"]["to_import"] == 8
          and plan["totals"]["orphans_to_import"] == 1, str(plan["totals"]))
    check("dry-run flags",
          counts.get("missing_file") == 1
          and counts.get("repeated_ref_number") == 2
          and "duplicate_number" not in counts
          and "non_numeric_number" not in counts
          and counts.get("image_to_pdf") == 2
          and counts.get("empty_recipient") == 1
          and counts.get("moved_file_found") == 1
          and counts.get("orphan") == 1, str(counts))
    check("dry-run writes no mail", len(repo.query_mails()) == 0)

    # ── تنفيذ ─────────────────────────────────────────────────────────────────
    plan, summary = migration.run_migration(old_db, old_root, new_root,
                                            include_orphans=True)
    print(summary)
    check("imported all + orphan", summary["imported"] == 9
          and summary["skipped"] == 0 and summary["errors"] == 0, str(summary))
    check("counts verified", summary["verified"])
    check("report exists", os.path.isfile(summary["report_path"]))
    with open(summary["report_path"], encoding="utf-8-sig") as f:
        report = f.read()
    check("report lists flags", "repeated_ref_number" in report
          and "missing_file" in report and "orphan" in report)

    mails = {r["subject"]: r for r in repo.query_mails()}
    check("9 mails in register", len(mails) == 9, str(len(mails)))
    normal = mails["طلب تجهيزات"]
    check("normal pdf copied", normal["seq"] == 1
          and normal["ref_no"] == "1/2024"
          and normal["ref_date"] == "2024-08-01" and normal["pages"] == 2
          and os.path.isfile(paths.full_path(normal["rel_path"])))
    check("month date noted", normal["received_date"] == "2024-08-01"
          and "التاريخ القديم: أوت 2024" in normal["notes"], normal["notes"])
    check("scan_date preserved", normal["scan_date"] == "2024-08-01 10:00")
    jpeg = mails["محضر اجتماع"]
    check("jpeg converted to pdf", jpeg["rel_path"].endswith(".pdf")
          and import_file_info(paths.full_path(jpeg["rel_path"]))["pages"] == 1)
    tiff = mails["جدول إرسال"]
    check("multi-frame tiff -> 3 pages", tiff["pages"] == 3
          and import_file_info(paths.full_path(tiff["rel_path"]))["pages"] == 3,
          str(tiff["pages"]))
    check("recipient whitespace deduped",
          normal["sender_id"] == tiff["sender_id"])
    missing = mails["ملف ضائع"]
    check("missing file record imported", missing["rel_path"] != ""
          and not os.path.exists(paths.full_path(missing["rel_path"]))
          and "ملف مفقود" in missing["notes"])
    dup = mails["نسخة أخرى"]
    check("duplicate ref kept, seq is old id", dup["ref_no"] == "1/2024"
          and dup["seq"] == 5 and "رقم قديم" not in dup["notes"],
          f"seq={dup['seq']} ref={dup['ref_no']}")
    nonnum = mails["رسالة خاصة"]
    check("non-numeric ref kept, seq is old id",
          nonnum["ref_no"] == "أ-12/2024" and nonnum["seq"] == 6)
    check("empty recipient placeholder",
          mails["بدون مرسل"]["sender"] == "غير معروف")
    check("moved file found", mails["مراسلة منقولة"]["rel_path"] != ""
          and os.path.isfile(paths.full_path(mails["مراسلة منقولة"]["rel_path"])))
    check("orphan imported, ref from folder, seq allocated",
          "ملف يتيم" in mails and mails["ملف يتيم"]["seq"] == 9
          and mails["ملف يتيم"]["ref_no"] == "20/2024")
    check("counter after max old id", repo.next_seq(2024) == 10,
          str(repo.next_seq(2024)))
    check("join rows created",
          all(repo.recipient_ids_of(r["id"]) == [r["sender_id"]]
              for r in mails.values()))
    check("migrated archive OCR skipped, no background queue",
          all(r["ocr_status"] == "skipped" for r in mails.values())
          and not hasattr(repo, "pending_ocr"),
          str([(r["subject"], r["ocr_status"]) for r in mails.values()]))
    check("preview notes OCR only on new correspondence",
          "الأرشيف القديم لن يُعالج OCR" in migration.format_plan(plan)
          and "إضافة مراسلة جديدة" in migration.format_plan(plan))

    # ── إعادة التشغيل: لا تكرار ───────────────────────────────────────────────
    plan2, summary2 = migration.run_migration(old_db, old_root, new_root,
                                              include_orphans=True)
    print(summary2)
    check("second run imports nothing", summary2["imported"] == 0
          and summary2["skipped"] == 9 and summary2["errors"] == 0,
          str(summary2))
    check("still 9 mails", len(repo.query_mails()) == 9)
    check("already_migrated counted",
          plan2["counts"].get("already_migrated") == 9, str(plan2["counts"]))

    # ── مسارات الواجهة مع الملف المفقود + حظر وضع الاطلاع فقط ─────────────────
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import QApplication, QMessageBox
    app = QApplication.instance() or QApplication(sys.argv)
    app.setLayoutDirection(Qt.RightToLeft)
    from ui.main_window import MainWindow
    win = MainWindow("")
    win.show(); app.processEvents()
    win._set_detail(repo.get_mail(missing["id"]))
    check("missing preview safe", win.d_preview.text() == "ملف مفقود",
          win.d_preview.text())
    win.current_id = missing["id"]
    shown = []
    orig_exec = QMessageBox.exec_
    QMessageBox.exec_ = lambda self: shown.append(self.windowTitle()) or 0
    try:
        win._open_pdf()
    finally:
        QMessageBox.exec_ = orig_exec
    check("missing open dialog safe", shown == ["ملف مفقود"], str(shown))
    win.close()
    paths.READ_ONLY = True
    try:
        migration.run_migration(old_db, old_root, new_root, dry_run=True)
        viewer_blocked = False
    except PermissionError:
        viewer_blocked = True
    finally:
        paths.READ_ONLY = False
    check("viewer mode blocks migration", viewer_blocked)

    # ── القديم لم يُمس ────────────────────────────────────────────────────────
    after = {p: sha(p) for p in before}
    check("old db and files unchanged", before == after)

    # CLI dry-run عبر migrate_old
    import subprocess
    out = subprocess.run(
        [sys.executable, os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "migrate_old.py"),
         "--old-db", old_db, "--old-root", old_root,
         "--new-root", new_root, "--dry-run"],
        capture_output=True, text=True)
    check("CLI dry-run works", out.returncode == 0
          and "معاينة فقط" in out.stdout, out.stdout + out.stderr)

    # ── جدول مقابلة المرسل إليهم المعتمد ─────────────────────────────────────
    tmp2 = tempfile.mkdtemp(prefix="out_dal_map_")
    old2_root = os.path.join(tmp2, "old")
    new2_root = os.path.join(tmp2, "new")
    os.makedirs(old2_root)
    # فئة اختارها المستخدم مسبقًا لا تُستبدل
    paths.setup_paths(new2_root)
    from database import init_db
    init_db()
    repo.add_sender({"name": "ولاية المسيلة", "category": "مؤسسات",
                     "address": "", "phone": "", "notes": ""})
    map_rows = [
        ("1", "إلى كل الدوائر", "كل الدوائر"),
        ("2", "إلى الوالي", "والي المسيلة"),
        ("3", "قائمة دوائر", "بوسعادة امجدل"),
        ("4", "ست دوائر", "06دوائر"),
        ("5", "جهة خارج الجدول", "جهة جديدة"),
    ]
    old2_db = os.path.join(tmp2, "outgoing_mail.db")
    conn = sqlite3.connect(old2_db)
    conn.execute("""CREATE TABLE mail(
        id INTEGER PRIMARY KEY AUTOINCREMENT, number TEXT, subject TEXT,
        recipient TEXT, year INTEGER, month INTEGER, scan_date TEXT,
        folder_path TEXT, file_name TEXT, notes TEXT)""")
    for num, subj, recip in map_rows:
        folder = os.path.join(old2_root, f"{num}_{subj}")
        os.makedirs(folder)
        make_placeholder_pdf(os.path.join(folder, f"{num}.pdf"), 1,
                             f"Map {num} {subj}")
        conn.execute("INSERT INTO mail(number,subject,recipient,year,month,"
                     "scan_date,folder_path,file_name) VALUES(?,?,?,?,?,?,?,?)",
                     (num, subj, recip, 2025, 1, "2025-01-01 10:00",
                      folder, f"{num}.pdf"))
    conn.commit(); conn.close()
    mplan, msummary = migration.run_migration(old2_db, old2_root, new2_root)
    print(migration.format_plan(mplan)); print(msummary)
    check("mapping counts", mplan["counts"].get("recipient_expanded") == 1
          and mplan["counts"].get("recipient_split") == 1
          and mplan["counts"].get("recipient_merged") == 1
          and mplan["counts"].get("recipient_not_expanded") == 1
          and mplan["counts"].get("recipient_unmapped") == 1
          and mplan["counts"].get("category_conflict") == 1,
          str(mplan["counts"]))
    mmails = {r["subject"]: r for r in repo.query_mails()}
    from database import db as _db
    with _db() as c:
        cats = {r["name"]: r["category"] for r in
                c.execute("SELECT name, category FROM senders")}
        n_senders = c.execute("SELECT COUNT(*) n FROM senders").fetchone()["n"]
    check("expanded to 8 dairas",
          len(repo.recipient_ids_of(mmails["إلى كل الدوائر"]["id"])) == 8
          and mmails["إلى كل الدوائر"]["sender"] == "دائرة بوسعادة")
    check("split into named dairas",
          len(repo.recipient_ids_of(mmails["قائمة دوائر"]["id"])) == 2)
    check("alias merged, user category kept",
          mmails["إلى الوالي"]["sender"] == "ولاية المسيلة"
          and cats["ولاية المسيلة"] == "مؤسسات")
    check("06 not expanded", mmails["ست دوائر"]["sender"] == "06دوائر"
          and len(repo.recipient_ids_of(mmails["ست دوائر"]["id"])) == 1
          and cats["06دوائر"] == "دوائر")
    check("unmapped created in other", cats.get("جهة جديدة") == "أخرى")
    check("canonical categories", cats.get("دائرة أمجدل") == "دوائر")
    with open(msummary["report_path"], encoding="utf-8-sig") as f:
        mreport = f.read()
    check("report mapping columns", "old_recipient" in mreport
          and "mapped_recipients" in mreport and "كل الدوائر" in mreport
          and "دائرة الخبانة" in mreport)
    _p, msummary2 = migration.run_migration(old2_db, old2_root, new2_root)
    with _db() as c:
        n_senders2 = c.execute("SELECT COUNT(*) n FROM senders").fetchone()["n"]
    check("mapping re-run idempotent", msummary2["imported"] == 0
          and n_senders2 == n_senders and len(repo.query_mails()) == 5,
          f"{msummary2} senders {n_senders}->{n_senders2}")


    print("\nFAILED STEPS:", ", ".join(FAILED) if FAILED else "none")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())

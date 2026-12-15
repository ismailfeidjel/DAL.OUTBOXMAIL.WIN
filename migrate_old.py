"""
أداة ترحيل مستقلة من برنامج البريد الصادر القديم.

بدون وسائط: تفتح معالجًا رسوميًا.
من سطر الأوامر:
  python migrate_old.py --old-db outgoing_mail.db --old-root "Documents\\البريد_الصادر" --new-root "D:\\DAL OUTBOX" --dry-run
  python migrate_old.py --old-db ... --old-root ... --new-root ... [--orphans] [--report report.csv]

المعاينة (--dry-run) لا تكتب أي مراسلة أو ملف. البيانات القديمة لا تُمس أبدًا.
"""

import argparse
import csv
import os
import sys


def _cli(args):
    import migration

    plan, summary = migration.run_migration(
        args.old_db, args.old_root, args.new_root,
        include_orphans=args.orphans, dry_run=args.dry_run,
        progress=lambda i, n, item: print(f"\r{i}/{n}", end="", flush=True))
    print()
    print(migration.format_plan(plan))
    if args.dry_run:
        print("\nمعاينة فقط: لم يُكتب شيء.")
        if args.report:
            with open(args.report, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["old_id", "old_number", "subject", "old_recipient",
                            "mapped_recipients", "recipient_categories",
                            "mapping_action", "action", "flags", "new_number",
                            "seq", "ref_no", "source_file"])
                for item in plan["items"] + plan["orphans"]:
                    w.writerow([item["old_id"], item["raw_number"],
                                item["subject"], item.get("old_recipient", ""),
                                " + ".join(n for n, _c in item["recipients"]),
                                " + ".join(c for _n, c in item["recipients"]),
                                item["mapping_action"],
                                item["action"], ";".join(item["flags"]),
                                f"{item['seq']}/{item['year']}" if item["seq"] else "",
                                item["seq"], item["ref_no"],
                                item["source_file"]])
            print(f"تقرير المعاينة: {args.report}")
        return 0
    print(f"\nاستُورد: {summary['imported']}   تُخطي: {summary['skipped']}   "
          f"أخطاء: {summary['errors']}")
    print(f"التحقق من الأعداد: {'سليم' if summary['verified'] else 'غير مكتمل'}")
    print(f"التقرير المفصّل: {summary['report_path']}")
    print("اترك مجلد البرنامج القديم كما هو أرشيفًا احتياطيًا.")
    return 0 if summary["errors"] == 0 else 2


def _gui(new_root):
    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import QApplication

    import paths
    from config import D_ROOT, LOCAL_ROOT, USE_D_DRIVE
    from ui.icons import make_app_icon
    from ui.migration_dialog import MigrationDialog
    from ui.styles import STYLE

    app = QApplication(sys.argv)
    app.setWindowIcon(make_app_icon())
    app.setLayoutDirection(Qt.RightToLeft)
    app.setStyleSheet(STYLE)
    default_root = new_root or (D_ROOT if USE_D_DRIVE and os.path.isdir("D:\\")
                                else LOCAL_ROOT)
    paths.setup_paths(default_root)
    dlg = MigrationDialog(new_root=None)
    dlg.new_root.setText(default_root)
    dlg.show()
    return app.exec_()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="ترحيل بيانات البريد الصادر القديم إلى البرنامج الجديد")
    parser.add_argument("--old-db", help="مسار outgoing_mail.db القديم")
    parser.add_argument("--old-root",
                        default=os.path.expanduser(
                            os.path.join("~", "Documents", "البريد_الصادر")),
                        help="مجلد ملفات البرنامج القديم")
    parser.add_argument("--new-root", help="مجلد بيانات البرنامج الجديد")
    parser.add_argument("--dry-run", action="store_true",
                        help="معاينة فقط دون كتابة")
    parser.add_argument("--orphans", action="store_true",
                        help="استيراد الملفات اليتيمة أيضًا")
    parser.add_argument("--report", help="مسار تقرير المعاينة CSV (مع --dry-run)")
    args = parser.parse_args(argv)
    if not args.old_db and not args.new_root:
        return _gui(args.new_root)
    if not args.old_db or not args.new_root:
        parser.error("يلزم --old-db و --new-root معًا في وضع سطر الأوامر، "
                     "أو شغّل بلا وسائط للمعالج الرسومي.")
    try:
        return _cli(args)
    except (ValueError, PermissionError) as e:
        print(f"خطأ: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

"""اختبار تلقائي سريع: python tests/smoke_test.py
يعمل على مجلد مؤقت ببيانات تجريبية ولا يلمس بياناتك، وبماسح وهمي."""
import os, sys, re, shutil, tempfile, traceback
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PyQt5.QtWidgets import QApplication, QDialog, QMessageBox
from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
import paths, database, sample_data, repository
from ui.main_window import MainWindow
from ui.scan_dialog import ScanDialog
from ui.dialogs import MailDialog
from ui.migration_dialog import MigrationDialog
import ui.main_window as mw_module
app = QApplication(sys.argv); app.setLayoutDirection(Qt.RightToLeft)
fails = []
def step(name, fn):
    try:
        r = fn(); print("OK  ", name, "->", r if r is not None else ""); return r
    except Exception:
        fails.append(name); print("FAIL", name); traceback.print_exc(limit=5)
step("setup", lambda: (paths.setup_paths(tempfile.mkdtemp(prefix="outmail_test_")), database.init_db(), sample_data.seed_sample()) and None)
print("paths.ROOT =", paths.ROOT, "| DB exists:", os.path.exists(paths.DB_PATH))
last = step("backup", database.weekly_backup)
print("backup dir has files:", os.path.isdir(paths.BACKUP_DIR) and len(os.listdir(paths.BACKUP_DIR)))
w = step("MainWindow", lambda: MainWindow(last)); w.show(); app.processEvents()
step("rows", lambda: w.table.rowCount())
step("status shows root", lambda: paths.ROOT in w.statusBar().currentMessage())
def navs():
    for d in ["cat:", "page:1", "page:2", "page:3", "page:4", "cat:"]:
        w._on_nav(d); app.processEvents()
step("navigate all pages", navs)
step("settings page shows paths", lambda: (w.settings_page.refresh(), paths.ROOT in w.settings_page.lbl_root.text())[1])
step("select + search", lambda: (w.table.setCurrentCell(0,0), w.search.setText("المال"), w.table.rowCount(), w.search.setText(""))[2])
d = step("ScanDialog", lambda: ScanDialog(w)); d.show()
def wait():
    while d.worker and d.worker.isRunning(): QTest.qWait(50)
    QTest.qWait(150)
step("feeder scan", lambda: (d._start_scan("feeder"), wait(), len(d.pages))[2])
step("glass scan", lambda: (d._start_scan("glass"), wait(), len(d.pages))[2])
saved = []; d.mail_saved.connect(saved.append)
def fake(self):
    self.set_selected_sender_ids([self.lst_senders.item(0).data(Qt.UserRole)])
    self.ed_subject.setText("اختبار بعد التقسيم"); return QDialog.Accepted
MailDialog.exec_ = fake
def save():
    for i in (0,1,2): d.grid.item(i).setSelected(True)
    d._save_selected(); return saved[-1] if saved else None
mid = step("save mail from scan", save)
if mid:
    mail = repository.get_mail(mid); pth = paths.full_path(mail["rel_path"])
    step("pdf exists + pages", lambda: (os.path.exists(pth), re.findall(rb"/Count (\d+)", open(pth,'rb').read())))
    step("open mail in main window", lambda: (w._refresh_all(mid), w.current_id)[1])
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
step("close scan dialog", lambda: d.reject())
step("edit dialog builds", lambda: MailDialog(w, repository.get_mail(mid)).lbl_num.text() if mid else None)
for nm in ("senders_page","depts_page","stats_page"):
    step("refresh "+nm, getattr(w, nm).refresh)
step("password roundtrip", lambda: (__import__("security").set_password("x1"), __import__("security").check_password("x1"), __import__("security").check_password("no")))
def removed_fields():
    d = MailDialog(w)
    for attr in ("cmb_doc_type", "cmb_dispatch", "cmb_dispatch_method",
                 "dt_dispatch", "sp_attachments", "rb", "ed_rno"):
        assert not hasattr(d, attr), attr
    assert "الرد" not in w.COLS and "رقم المراسلة" in w.COLS
    assert "تاريخ المراسلة" in w.COLS
    return "removed fields absent"
step("removed fields absent", removed_fields)
def multi_recipients():
    from database import db as _db
    with _db() as c:
        sids = [r["id"] for r in c.execute(
            "SELECT id FROM senders ORDER BY id LIMIT 3")]
        names = [r["name"] for r in c.execute(
            "SELECT name FROM senders ORDER BY id LIMIT 3")]
    v = dict(received_date="2026-12-15", sender_id=sids[0],
             sender_ids=sids, dept_id=None, subject="مراسلة لعدة جهات اختبار",
             importance="عادي", ref_no="999/2026", ref_date="2026-12-14",
             notes="")
    mid = repository.create_mail(v, 1)
    mail = repository.get_mail(mid)
    assert repository.recipient_ids_of(mid) == sids
    assert all(n in mail["senders"] for n in names), mail["senders"]
    assert any(r["id"] == mid for r in repository.query_mails(text=names[1]))
    assert any(r["id"] == mid for r in repository.query_mails(sender_ids={sids[2]}))
    total, by_cat, by_sender = repository.current_year_counts(2026)
    assert by_sender[sids[1]] >= 1
    d = MailDialog(w, mail)
    assert d.selected_sender_ids() == sids
    # تعديل: إبقاء اثنين فقط
    v2 = dict(v); v2["sender_ids"] = sids[:2]; v2["sender_id"] = sids[0]
    repository.update_mail(mid, v2)
    assert repository.recipient_ids_of(mid) == sids[:2]
    # تعبئة رجعية من sender_id وحده
    with _db() as c:
        c.execute("DELETE FROM mail_recipients WHERE mail_id=?", (mid,))
    database.init_db()
    assert repository.recipient_ids_of(mid) == [sids[0]]
    repository.update_mail(mid, v)   # استرجاع الثلاثة لفحص CSV
    return mail["senders"]
step("multi recipients", multi_recipients)
step("stats labels", lambda: (w.stats_page.refresh(), "المرسل إليهم" in w.stats_page.lbl["recipients"].text())[1])
def csv_export():
    path = os.path.join(tempfile.mkdtemp(prefix="outmail_csv_"), "سجل.csv")
    orig = mw_module.QFileDialog.getSaveFileName
    mw_module.QFileDialog.getSaveFileName = staticmethod(
        lambda *a, **k: (path, "CSV (*.csv)"))
    try:
        w._load_table(); w._export_csv()
    finally:
        mw_module.QFileDialog.getSaveFileName = orig
    data = open(path, "rb").read()
    assert data.startswith(b"\xef\xbb\xbf") and "رقم المراسلة".encode() in data
    assert "مراسلة لعدة جهات اختبار".encode() in data
    for gone in ("حالة الرد", "نوع المراسلة", "حالة الإرسال", "عدد المرفقات"):
        assert gone.encode() not in data, gone
    return len(data)
step("csv export with BOM", csv_export)
step("migration dialog builds", lambda: MigrationDialog(w).windowTitle())

def preview_and_validation():
    from PyQt5.QtGui import QPixmap, QColor
    pm = QPixmap(595, 842); pm.fill(QColor("white"))
    d = MailDialog(w, scan_pages=1, preview=pm)
    d.show(); app.processEvents()
    assert d.lbl_preview is not None
    assert d.lbl_preview.mapTo(d, d.lbl_preview.rect().topLeft()).x() < \
        d.ed_subject.mapTo(d, d.ed_subject.rect().topLeft()).x(), "preview not on left"
    assert d.lbl_preview.pixmap() is not None and not d.lbl_preview.pixmap().isNull()
    # صفر مرسل إليهم: يُرفض
    d.ed_subject.setText("بلا مرسل إليه")
    warned = []
    orig_warn = QMessageBox.warning
    QMessageBox.warning = staticmethod(lambda *a, **k: warned.append(a))
    try: d._ok()
    finally: QMessageBox.warning = orig_warn
    assert warned and d.result() != QDialog.Accepted
    # تحديد اثنين يحفظ
    ids = [d.lst_senders.item(i).data(Qt.UserRole) for i in range(2)]
    d.set_selected_sender_ids(ids)
    d._ok(); assert d.result() == QDialog.Accepted
    v = d.values(); assert v["sender_ids"] == ids and v["sender_id"] == ids[0]
    # تعديل مراسلة سرية: لا معاينة
    secret = next((r for r in repository.query_mails()
                   if r["importance"] == "سري"), None)
    if secret is not None:
        ds = MailDialog(w, repository.get_mail(secret["id"]))
        assert ds.lbl_preview is None and ds._preview_pm is None
    return "preview-left + zero-recipient rejected + two selected + secret"
step("save dialog preview + recipients", preview_and_validation)
print("FAILED STEPS:", fails or "none")
shutil.rmtree(paths.ROOT, ignore_errors=True)
sys.exit(1 if fails else 0)

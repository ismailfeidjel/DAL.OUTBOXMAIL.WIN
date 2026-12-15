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
    self.cmb_sender.setCurrentIndex(0); self.ed_subject.setText("اختبار بعد التقسيم"); return QDialog.Accepted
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
def outgoing_fields():
    d = MailDialog(w)
    d.cmb_doc_type.setCurrentText("محضر")
    d.cmb_dispatch.setCurrentText("تم الإرسال")
    d.cmb_dispatch_method.setCurrentIndex(
        d.cmb_dispatch_method.findData("يدوي"))
    d.sp_attachments.setValue(2)
    v = d.values()
    assert v["doc_type"] == "محضر" and v["dispatch_status"] == "تم الإرسال"
    assert v["dispatch_method"] == "يدوي" and v["attachments_count"] == 2
    return v["doc_type"]
step("outgoing dialog fields", outgoing_fields)
step("search by doc type", lambda: (w.search.setText("محضر"), w.table.rowCount(), w.search.setText(""))[1] or (_ for _ in ()).throw(AssertionError("no rows")))
step("stats dispatch labels", lambda: (w.stats_page.refresh(), "لم تُرسل بعد" in w.stats_page.lbl_dispatch["لم تُرسل بعد"].text())[1])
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
    assert data.startswith(b"\xef\xbb\xbf") and "حالة الإرسال".encode() in data
    return len(data)
step("csv export with BOM", csv_export)
step("migration dialog builds", lambda: MigrationDialog(w).windowTitle())

def preview_and_reply():
    from PyQt5.QtGui import QPixmap, QColor
    pm = QPixmap(595, 842); pm.fill(QColor("white"))
    d = MailDialog(w, scan_pages=1, preview=pm)
    d.show(); app.processEvents()
    assert d.lbl_preview is not None
    assert d.lbl_preview.mapTo(d, d.lbl_preview.rect().topLeft()).x() < \
        d.ed_subject.mapTo(d, d.ed_subject.rect().topLeft()).x(), "preview not on left"
    assert d.lbl_preview.pixmap() is not None and not d.lbl_preview.pixmap().isNull()
    # تم الرد دون رقم ودون تاريخ
    d.cmb_sender.setCurrentIndex(0); d.ed_subject.setText("رد بلا رقم")
    d.rb["done"].setChecked(True); d.ed_rno.setText(""); d.ed_rdate_day.setText("")
    assert d.ed_rdate_year.text() and d.ed_rdate_month.text()
    d._ok(); assert d.result() == QDialog.Accepted
    v = d.values(); assert v["reply_status"] == "done" and v["reply_no"] == "" and v["reply_date"] == ""
    # تاريخ رد غير صحيح (يوم ممتلئ) يُرفض
    d2 = MailDialog(w); d2.cmb_sender.setCurrentIndex(0); d2.ed_subject.setText("تاريخ خاطئ")
    d2.rb["done"].setChecked(True); d2.ed_rdate_month.setText("13"); d2.ed_rdate_day.setText("40")
    warned = []
    orig_warn = QMessageBox.warning
    QMessageBox.warning = staticmethod(lambda *a, **k: warned.append(a))
    try: d2._ok()
    finally: QMessageBox.warning = orig_warn
    assert warned and d2.result() != QDialog.Accepted
    # تعديل مراسلة سرية: لا معاينة
    secret = None
    for r in repository.query_mails():
        if r["importance"] == "سري":
            secret = r; break
    if secret is not None:
        ds = MailDialog(w, repository.get_mail(secret["id"]))
        assert ds.lbl_preview is None and ds._preview_pm is None
    return "preview-left + done-empty + invalid-date + secret-no-preview"
step("save dialog preview + reply optional", preview_and_reply)
print("FAILED STEPS:", fails or "none")
shutil.rmtree(paths.ROOT, ignore_errors=True)
sys.exit(1 if fails else 0)

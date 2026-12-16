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
from ui.dialogs import MailDialog, RecipientsPopupDialog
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
    self.set_selected_sender_ids([repository.senders_by_usage()[0]["id"]])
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
                 "dt_dispatch", "sp_attachments", "rb", "ed_rno",
                 "ed_ref_year", "ed_ref_month", "ed_ref_day", "w_ref"):
        assert not hasattr(d, attr), attr
    assert "الرد" not in w.COLS and "رقم المراسلة" in w.COLS
    # تاريخ واحد: تاريخ الإصدار فقط، بلا عمود تاريخ آخر
    assert w.COLS == ["الرقم", "تاريخ الإصدار", "رقم المراسلة",
                      "المرسل إليهم", "الموضوع", "المصلحة المعنية", "الملاحظة"]
    assert d.values()["ref_date"] == d.values()["received_date"]
    return "removed fields absent, one date"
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
    # ref_date الخامل يُزامَن مع تاريخ الإصدار رغم اختلاف المُدخل
    assert mail["ref_date"] == mail["received_date"] == "2026-12-15"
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
    assert "تاريخ الإصدار".encode() in data
    for gone in ("حالة الرد", "نوع المراسلة", "حالة الإرسال", "عدد المرفقات",
                 "تاريخ المراسلة"):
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
    # تحديد اثنين يحفظ (لا قائمة داخل النافذة: الاختيار منبثق)
    assert not hasattr(d, "lst_senders") and d.b_recipients.text()
    ids = [r["id"] for r in repository.senders_by_usage()[:2]]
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

def recipients_popup():
    from database import db as _db
    # جهات إضافية للاختبار: دائرتان ومؤسسة فارغة الفئة تبقى كما هي
    extra = [repository.add_sender(dict(
        name=f"دائرة اختبار {i}", category="دوائر", address="",
        phone="", notes="")) for i in (1, 2)]
    with _db() as c:
        dawair = [r["id"] for r in c.execute(
            "SELECT id FROM senders WHERE category='دوائر' AND active=1")]
        baladiyat = [r["id"] for r in c.execute(
            "SELECT id FROM senders WHERE category='بلديات' AND active=1")]
        wizarat = [r["id"] for r in c.execute(
            "SELECT id FROM senders WHERE category='وزارة' AND active=1")]
        muassasat = [r["id"] for r in c.execute(
            "SELECT id FROM senders WHERE category='مؤسسات' AND active=1")]
    assert len(dawair) >= 3 and baladiyat and wizarat
    # بلا تحديد سابق: دوائر افتراضيًا، بلا تأشير = كل الدوائر
    pop = RecipientsPopupDialog(w, [])
    assert pop.category() == "دوائر", pop.category()
    assert pop.checked_ids() == [] and pop.is_all()
    assert set(pop.result_ids()) == set(dawair)
    assert "كل دوائر" in pop.summary_text(), pop.summary_text()
    assert pop.b_ok.isEnabled()
    # تأشير جهة واحدة = هي فقط
    pop.lst.item(0).setCheckState(Qt.Checked)
    only = pop.lst.item(0).data(Qt.UserRole)
    assert pop.result_ids() == [only] and not pop.is_all()
    # تحديد الكل ثم إلغاء التحديد: كلاهما «الكل»
    pop._set_all(Qt.Checked)
    assert pop.is_all() and "كل دوائر" in pop.summary_text()
    pop._set_all(Qt.Unchecked)
    assert pop.is_all() and set(pop.result_ids()) == set(dawair)
    # تبديل الفئة يصفّر التأشير
    pop.lst.item(0).setCheckState(Qt.Checked)
    pop.rb_cats["بلديات"].setChecked(True)
    assert pop.category() == "بلديات" and pop.checked_ids() == []
    assert set(pop.result_ids()) == set(baladiyat)
    assert sum(rb.isChecked() for rb in pop.rb_cats.values()) == 1
    # فئة فارغة: لا تأكيد
    if not muassasat:
        pop.rb_cats["مؤسسات"].setChecked(True)
        assert not pop.b_ok.isEnabled() and pop.result_ids() == []
        assert "لا توجد جهات" in pop.summary_text()
    # تعديل: استنتاج الفئة وتأشير الحاليين؛ الكل يُعرض بلا تأشير
    pop2 = RecipientsPopupDialog(w, wizarat[:2])
    assert pop2.category() == "وزارة"
    assert set(pop2.checked_ids()) == set(wizarat[:2])
    pop3 = RecipientsPopupDialog(w, dawair)
    assert pop3.category() == "دوائر" and pop3.checked_ids() == []
    assert pop3.is_all()
    # قديم متعدد الفئات: تحذير، والتأكيد يُبقي فئة الأول فقط
    pop4 = RecipientsPopupDialog(w, [wizarat[0], baladiyat[0]])
    assert pop4.category() == "وزارة" and pop4.lbl_legacy.isVisibleTo(pop4)
    assert pop4.result_ids() == [wizarat[0]]
    # ملخص نافذة الحفظ: كل الدوائر
    d = MailDialog(w)
    d.set_selected_sender_ids(pop.result_ids() if False else dawair)
    assert "كل دوائر" in d.lbl_recipients_hint.text(), \
        d.lbl_recipients_hint.text()
    # حفظ «كل الدوائر» بسطور صريحة
    v = dict(received_date="2026-12-15", sender_id=dawair[0],
             sender_ids=dawair, dept_id=None,
             subject="مراسلة إلى كل الدوائر اختبار", importance="عادي",
             ref_no="", ref_date="", notes="")
    mid = repository.create_mail(v, 1)
    assert set(repository.recipient_ids_of(mid)) == set(dawair)
    return f"popup: all-dawair={len(dawair)} explicit rows"
step("recipients popup", recipients_popup)
def ocr_auto():
    import time
    import ui.dialogs as dlg_module
    from ocr import extract_fields
    # صيغ التاريخ في الترويسات الرسمية
    for txt in ("بوسعادة في: 15/12/2026", "في 15 ديسمبر 2026",
                "15-12-2026", "15.12.2026", "15 ديسمبر سنة 2026",
                "١٥/١٢/٢٠٢٦", "Bou Saada, le 15 décembre 2026"):
        assert extract_fields(txt).get("ref_date") == "2026-12-15", txt
    assert extract_fields("الموضوع: متابعة المشاريع")["subject"] == \
        "متابعة المشاريع"
    orig = dlg_module.ocr_file
    calls = []
    def stub(path, quick=False):
        calls.append(path)
        return ("الموضوع: متابعة دورية للمشاريع\n"
                "بوسعادة في: 15/12/2026\n"
                "نص كامل فيه كلمةفريدة123 للبحث")
    def wait_ocr(d):
        for _ in range(100):
            app.processEvents()
            if d._ocr_worker is None or not d._ocr_worker.isRunning():
                break
            QTest.qWait(20)
        app.processEvents()
    try:
        # تلقائي عند الفتح: يملأ الموضوع وتاريخ الإصدار دون ضغط الزر
        dlg_module.ocr_file = stub
        d = MailDialog(w, ocr_source="page1.png")
        d.show(); wait_ocr(d)
        assert calls == ["page1.png"], calls
        assert d.ed_subject.text() == "متابعة دورية للمشاريع", \
            d.ed_subject.text()
        assert d.dt_recv.date().toString("yyyy-MM-dd") == "2026-12-15"
        assert d.b_ocr.isEnabled() and d.b_ocr.text() == "OCR"
        # النص الكامل يمرّ في values ويُحفظ مع المراسلة الجديدة للبحث،
        # فلا حاجة لأي OCR خلفي بعد الحفظ
        assert "كلمةفريدة123" in d.values()["ocr_text"]
        d.set_selected_sender_ids([repository.senders_by_usage()[0]["id"]])
        new_id = repository.create_mail(d.values(), 1)
        saved = repository.get_mail(new_id)
        assert saved["ocr_status"] == "done", saved["ocr_status"]
        assert "كلمةفريدة123" in saved["ocr_text"]
        assert [r["id"] for r in repository.query_mails(
            text="كلمةفريدة123")] == [new_id]
        # السري: لا يُحفظ نص OCR ولا يُبحث فيه
        sid = repository.senders_by_usage()[0]["id"]
        secret_id = repository.create_mail(dict(
            received_date="2026-12-15", sender_id=sid, sender_ids=[sid],
            dept_id=None, subject="سرية بنص OCR", importance="سري",
            ref_no="", ref_date="", notes="",
            ocr_text="سركلمةفريدة456"), 1)
        secret = repository.get_mail(secret_id)
        assert secret["ocr_text"] == "" and secret["ocr_status"] == "skipped"
        assert repository.query_mails(text="سركلمةفريدة456") == []
        d.reject()
        # تحرير المستخدم أثناء الانتظار لا يُكتب فوقه
        def slow(path, quick=False):
            time.sleep(0.4)
            return stub(path)
        dlg_module.ocr_file = slow
        d2 = MailDialog(w, ocr_source="page1.png")
        d2.show(); app.processEvents()
        d2.ed_subject.setText("موضوعي")
        d2.ed_subject.textEdited.emit("موضوعي")
        from PyQt5.QtCore import QDate
        d2.dt_recv.setDate(QDate(2026, 1, 2))
        wait_ocr(d2)
        assert d2.ed_subject.text() == "موضوعي", d2.ed_subject.text()
        assert d2.dt_recv.date().toString("yyyy-MM-dd") == "2026-01-02"
        d2.reject()
        # التعديل: لا OCR أصلًا — لا تلقائي ولا زر، ولو وُجد مصدر
        calls.clear()
        dlg_module.ocr_file = stub
        mail = repository.get_mail(mid)
        d3 = MailDialog(w, mail, ocr_source="page1.png",
                        on_rescan=lambda: True)
        d3.show(); wait_ocr(d3)
        assert calls == [], calls
        assert d3.b_ocr is None
        d3._run_ocr()                      # حتى الاستدعاء المباشر لا يعمل
        wait_ocr(d3)
        assert calls == [], calls
        assert d3.values()["ocr_text"] == ""
        assert d3.ed_subject.text() == mail["subject"]
        d3.reject()
        # فشل التلقائي صامت: لا نافذة تحذير
        warned = []
        orig_warn = QMessageBox.warning
        QMessageBox.warning = staticmethod(
            lambda *a, **k: warned.append(a))
        try:
            dlg_module.ocr_file = lambda path, quick=False: (_ for _ in ()).throw(
                RuntimeError("no tesseract"))
            d4 = MailDialog(w, ocr_source="page1.png")
            d4.show(); wait_ocr(d4)
            assert warned == [], warned
            assert d4.b_ocr.isEnabled()
            d4.reject()
        finally:
            QMessageBox.warning = orig_warn
    finally:
        dlg_module.ocr_file = orig
    return "OCR new only: fills, stored+searchable, secret excluded, edit none"
step("ocr auto", ocr_auto)
def save_not_blocked_by_ocr():
    # انحدار: الضغط على حفظ أثناء OCR تلقائي عالق لا يجمّد الحفظ،
    # وإغلاق النافذة لا ينتظر الخيط ولا يلمس نتيجته المتأخرة.
    import time
    import ui.dialogs as dlg_module
    from PyQt5.QtCore import QTimer
    from pdf_tools import make_placeholder_pdf
    orig = dlg_module.ocr_file
    del MailDialog.exec_   # إلغاء محاكاة exec_ من خطوة المسح
    dlg_module.ocr_file = lambda p, quick=False: (
        time.sleep(3), "الموضوع: متأخر")[1]
    try:
        src = os.path.join(tempfile.mkdtemp(prefix="outmail_src_"), "a.pdf")
        make_placeholder_pdf(src, 1, "T")
        def fill(tries=0):
            for tl in app.topLevelWidgets():
                if isinstance(tl, MailDialog) and tl.isVisible():
                    assert tl._ocr_worker and tl._ocr_worker.isRunning()
                    tl.set_selected_sender_ids(
                        [repository.senders_by_usage()[0]["id"]])
                    tl.ed_subject.setText("حفظ أثناء OCR عالق")
                    tl._ok()
                    return
            if tries < 50:
                QTimer.singleShot(100, lambda: fill(tries + 1))
        QTimer.singleShot(300, fill)
        t0 = time.time()
        w._import_files([src])
        elapsed = time.time() - t0
        assert elapsed < 2.5, f"save blocked {elapsed:.1f}s"
        assert any(r["subject"] == "حفظ أثناء OCR عالق"
                   for r in repository.query_mails())
    finally:
        dlg_module.ocr_file = orig
    # تحجيم OCR: لا تكبير 2× لصورة 200dpi
    import ocr as ocr_module
    from PIL import Image
    img_path = os.path.join(tempfile.mkdtemp(prefix="outmail_img_"), "p.png")
    Image.new("L", (1654, 2339), 255).save(img_path)
    tmp = ocr_module._preprocess(img_path)
    try:
        with Image.open(tmp) as im:
            assert im.width <= 2200, im.width
    finally:
        os.remove(tmp)
    # quick: مرور Tesseract واحد وصفحة أولى فقط
    calls = []
    orig_run = ocr_module._run_tesseract
    orig_path = ocr_module.tesseract_path
    ocr_module._run_tesseract = lambda exe, p, psm: (
        calls.append(psm), "نص بلا سطر")[1]
    ocr_module.tesseract_path = lambda: "tesseract"
    try:
        ocr_module.ocr_file(img_path, quick=True)
        assert calls == [6], calls
    finally:
        ocr_module._run_tesseract = orig_run
        ocr_module.tesseract_path = orig_path
    # كاتب PDF لا يحجز القاعدة: كتابة أخرى تنجح أثناء الكتابة
    from database import db as _db
    def writer(path, seq, year):
        with _db() as c:
            c.execute("INSERT INTO settings(key,value) VALUES('probe','1') "
                      "ON CONFLICT(key) DO UPDATE SET value='1'")
        make_placeholder_pdf(path, 1, "T")
    sid = repository.senders_by_usage()[0]["id"]
    v = dict(received_date="2026-12-15", sender_id=sid, sender_ids=[sid],
             dept_id=None, subject="كاتب لا يحجز القاعدة", importance="عادي",
             ref_no="", ref_date="", notes="")
    assert repository.create_mail(v, 1, writer=writer)
    return "save <2.5s with stuck OCR, preprocess capped, quick=1 pass"
step("save not blocked by OCR", save_not_blocked_by_ocr)
def ocr_new_only_no_background():
    # OCR عند إضافة مراسلة جديدة فقط: لا طابور خلفي إطلاقًا، فالأرشيف
    # المرحّل (236 سجلًا) لا يجمّد الحفظ، والجديدة بلا نص OCR skipped
    # لا pending، والتحديث/الحفظ لا يبدآن أي عامل OCR.
    import time
    from database import db as _db
    assert not hasattr(repository, "pending_ocr")
    assert not hasattr(repository, "set_ocr_result")
    assert not hasattr(mw_module, "_OcrQueueWorker")
    assert not hasattr(w, "_start_ocr_queue")
    sid = repository.senders_by_usage()[0]["id"]
    with _db() as c:
        for seq in range(1, 237):
            status = "" if seq <= 234 else ("skipped" if seq == 235
                                            else "done")
            c.execute(
                "INSERT INTO mail(year,seq,received_date,scan_date,sender_id,"
                "subject,importance,ref_no,ref_date,pages,rel_path,notes,"
                "ocr_status) VALUES(2025,?,'2025-01-01','2025-01-01',?,"
                "?,'عادي','','2025-01-01',1,?,'',?)",
                (seq, sid, f"أرشيف قديم {seq}", f"old/{seq}.pdf", status))
    v = dict(received_date="2026-12-15", sender_id=sid, sender_ids=[sid],
             dept_id=None, subject="جديدة بعد الأرشيف", importance="عادي",
             ref_no="", ref_date="", notes="")
    t0 = time.time()
    mid = repository.create_mail(v, 1)
    elapsed = time.time() - t0
    assert elapsed < 2.5, f"save with 236 old records took {elapsed:.1f}s"
    row = repository.get_mail(mid)
    assert row["ocr_status"] == "skipped", row["ocr_status"]
    assert row["ocr_text"] == ""
    # التحديث بعد الحفظ لا يبدأ OCR خلفيًا
    w._refresh_all(mid); app.processEvents()
    assert not hasattr(w, "_ocr_worker")
    t0 = time.time()
    rows = repository.query_mails(year=2025)
    assert len(rows) == 236 and time.time() - t0 < 2.5
    return "no background OCR queue, new w/o text skipped, save fast"
step("ocr new only, no background queue", ocr_new_only_no_background)
def edit_does_not_move_file():
    # انحدار: rel_path مخزن بـ \، وقسمة update_mail كانت على / فقط،
    # فصار المسار كله اسم مجلد ونُقل PDF عند كل تعديل ولو بلا تغيير:
    # A\2026\1-2026-test.pdf -> A_2026_1-2026-test.pdf\2026\...
    from database import db as _db
    old_root = paths.ROOT
    new_root = tempfile.mkdtemp(prefix="outmail_editpath_")
    try:
        paths.setup_paths(new_root); database.init_db()
        sid = repository.add_sender(dict(
            name="A", category="أخرى", address="", phone="", notes=""))
        sid2 = repository.add_sender(dict(
            name="B", category="أخرى", address="", phone="", notes=""))
        def insert(seq, rel, subject):
            fp = paths.full_path(rel)
            os.makedirs(os.path.dirname(fp), exist_ok=True)
            with open(fp, "wb") as f:
                f.write(b"%PDF-1.4 test")
            with _db() as c:
                mid = c.execute(
                    "INSERT INTO mail(year,seq,received_date,scan_date,"
                    "sender_id,subject,importance,ref_no,ref_date,pages,"
                    "rel_path,notes) VALUES(2026,?,'2026-01-01',"
                    "'2026-01-01',?,?,'عادي','','2026-01-01',1,?,'')",
                    (seq, sid, subject, rel)).lastrowid
                c.execute("INSERT INTO mail_recipients(mail_id,sender_id) "
                          "VALUES(?,?)", (mid, sid))
            return mid
        def values(subject, primary=sid):
            return dict(received_date="2026-01-01", sender_id=primary,
                        sender_ids=[primary], dept_id=None, subject=subject,
                        importance="عادي", ref_no="", ref_date="", notes="")
        rel = r"A\2026\1-2026-test.pdf"
        mid = insert(1, rel, "test")
        # unique_rel عند التصادم يبقى داخل المجلد نفسه
        assert paths.unique_rel(rel) == r"A\2026\1-2026-test_2.pdf"
        # تعديل بلا أي تغيير: لا نقل ولا مجلد مشوّه
        repository.update_mail(mid, values("test"))
        assert repository.get_mail(mid)["rel_path"] == rel
        assert os.path.exists(paths.full_path(rel))
        assert not any(n.startswith("A_2026") for n in os.listdir(new_root)), \
            os.listdir(new_root)
        # تغيير الموضوع: إعادة تسمية داخل A\2026 فقط
        repository.update_mail(mid, values("test2"))
        rel2 = r"A\2026\1-2026-test2.pdf"
        assert repository.get_mail(mid)["rel_path"] == rel2
        assert os.path.exists(paths.full_path(rel2))
        assert not os.path.exists(paths.full_path(rel))
        # تغيير المرسل الرئيسي لا ينقل الملف
        repository.update_mail(mid, values("test2", primary=sid2))
        assert repository.get_mail(mid)["rel_path"] == rel2
        assert os.path.exists(paths.full_path(rel2))
        # صيغة / الأمامية: تبقى في مجلدها (تُطبَّع إلى \ دون تشويه)
        mid3 = insert(2, "B/2026/2-2026-test.pdf", "test")
        repository.update_mail(mid3, values("test"))
        rel3 = repository.get_mail(mid3)["rel_path"]
        assert rel3 == r"B\2026\2-2026-test.pdf", rel3
        assert os.path.exists(paths.full_path(rel3))
        assert not any(n.startswith("B_2026") for n in os.listdir(new_root))
        return "no-change edit keeps A\\2026\\1-2026-test.pdf in place"
    finally:
        paths.setup_paths(old_root)
        shutil.rmtree(new_root, ignore_errors=True)
step("edit does not move file (backslash rel_path)", edit_does_not_move_file)
print("FAILED STEPS:", fails or "none")
shutil.rmtree(paths.ROOT, ignore_errors=True)
sys.exit(1 if fails else 0)

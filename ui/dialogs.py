"""
نوافذ الإدخال: المرسل إليه، المصلحة، المراسلة، ومعاينة الصفحات.
"""

import difflib
import os
from datetime import date, datetime

from PyQt5.QtCore import QDate, QLocale, QSize, Qt, QThread, pyqtSignal
from PyQt5.QtGui import QIcon, QImage, QKeySequence, QPixmap, QTransform
from PyQt5.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QComboBox, QDateEdit, QDialog,
    QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListView,
    QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
    QHeaderView, QShortcut, QSpinBox, QTableWidget,
    QTableWidgetItem, QToolButton, QVBoxLayout, QWidget
)

from config import CATEGORIES, IMPORTANCE
from database import db
from repository import (add_sender, next_seq, normalize_arabic,
                        recipient_ids_of, senders_by_usage)
from deps import FITZ_OK, fitz
from ocr import extract_fields, ocr_file
from paths import full_path
from ui.icons import make_nav_icon


class SenderDialog(QDialog):
    def __init__(self, parent, row=None):
        super().__init__(parent)
        self.row = row
        self.setWindowTitle("تعديل مرسل إليه" if row else "إضافة مرسل إليه")
        self.setMinimumWidth(400)
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.ed_name = QLineEdit(row["name"] if row else "")
        self.cmb_cat = QComboBox()
        self.cmb_cat.addItems(CATEGORIES)
        if row:
            self.cmb_cat.setCurrentText(row["category"])
        self.ed_addr = QLineEdit(row["address"] if row else "")
        self.ed_phone = QLineEdit(row["phone"] if row else "")
        self.ed_notes = QLineEdit(row["notes"] if row else "")
        for lbl, w in [("اسم المرسل إليه", self.ed_name), ("التصنيف", self.cmb_cat),
                       ("العنوان", self.ed_addr), ("الهاتف", self.ed_phone),
                       ("ملاحظات", self.ed_notes)]:
            f.addRow(lbl, w)
        lay.addLayout(f)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("حفظ")
        bb.button(QDialogButtonBox.Cancel).setText("إلغاء")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _ok(self):
        name = self.ed_name.text().strip()
        if not name:
            QMessageBox.warning(self, "بيانات ناقصة", "يرجى إدخال اسم المرسل إليه.")
            return
        sid = self.row["id"] if self.row else -1
        with db() as c:
            others = c.execute("SELECT name FROM senders WHERE id<>?", (sid,)).fetchall()
        names = [r["name"] for r in others]
        if name.lower() in [n.lower() for n in names]:
            QMessageBox.warning(self, "اسم مكرر", "يوجد مرسل إليه بهذا الاسم مسبقًا.")
            return
        close = [n for n in names if difflib.SequenceMatcher(None, name, n).ratio() >= 0.85]
        if close and QMessageBox.question(
                self, "اسم مشابه", f"يوجد اسم مشابه جدًا: «{close[0]}».\nهل تريد المتابعة؟",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        dup_subject = self._duplicate_subject()
        if dup_subject and QMessageBox.question(
                self, "موضوع مكرر",
                f"يوجد مراسلة سابقة بنفس الموضوع وتشترك في مرسل إليه: "
                f"الصادر {dup_subject['seq']}/{dup_subject['year']} — "
                f"بتاريخ {dup_subject['received_date']}\n"
                f"الموضوع: {dup_subject['subject'] or '—'}\n\n"
                "هل تريد حفظ هذه المراسلة رغم ذلك؟",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.accept()

    def values(self):
        return dict(name=self.ed_name.text().strip(), category=self.cmb_cat.currentText(),
                    address=self.ed_addr.text().strip(), phone=self.ed_phone.text().strip(),
                    notes=self.ed_notes.text().strip())


class DeptDialog(QDialog):
    def __init__(self, parent, row=None):
        super().__init__(parent)
        self.row = row
        self.setWindowTitle("تعديل مصلحة" if row else "إضافة مصلحة")
        self.setMinimumWidth(400)
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.ed_name = QLineEdit(row["name"] if row else "")
        self.ed_addr = QLineEdit(row["address"] if row else "")
        self.ed_phone = QLineEdit(row["phone"] if row else "")
        self.ed_notes = QLineEdit(row["notes"] if row else "")
        for lbl, w in [("اسم المصلحة", self.ed_name), ("العنوان", self.ed_addr),
                       ("الهاتف", self.ed_phone), ("ملاحظات", self.ed_notes)]:
            f.addRow(lbl, w)
        lay.addLayout(f)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("حفظ")
        bb.button(QDialogButtonBox.Cancel).setText("إلغاء")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _ok(self):
        name = self.ed_name.text().strip()
        if not name:
            QMessageBox.warning(self, "بيانات ناقصة", "يرجى إدخال اسم المصلحة.")
            return
        did = self.row["id"] if self.row else -1
        with db() as c:
            names = [r["name"] for r in c.execute(
                "SELECT name FROM departments WHERE id<>?", (did,))]
        if name.casefold() in {n.casefold() for n in names}:
            QMessageBox.warning(self, "اسم مكرر", "توجد مصلحة بهذا الاسم مسبقًا.")
            return
        self.accept()

    def values(self):
        return dict(name=self.ed_name.text().strip(),
                    address=self.ed_addr.text().strip(),
                    phone=self.ed_phone.text().strip(),
                    notes=self.ed_notes.text().strip())


class _OcrWorker(QThread):
    done = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, path):
        super().__init__()
        self.path = path

    def run(self):
        try:
            self.done.emit(ocr_file(self.path))
        except Exception as e:
            self.failed.emit(str(e))


class MailDialog(QDialog):
    """نموذج بيانات المراسلة: إضافة يدوية (تجريبية) أو تعديل. يُعاد استعماله مع المسح لاحقًا."""

    def __init__(self, parent, row=None, scan_pages=0, prefill=None, thumbs=None,
                 on_rescan=None, ocr_source=None, preview=None):
        super().__init__(parent)
        self.row = row
        self.prefill = prefill
        self.scan_pages = scan_pages
        self.on_rescan = on_rescan
        self.ocr_source = ocr_source
        self._ocr_worker = None
        self.rescanned = False
        self.setWindowTitle("تعديل مراسلة" if row else
                            ("بيانات المراسلة" if scan_pages
                             else "إضافة مراسلة (يدوية - تجريبية)"))
        self.setMinimumWidth(500)
        self._preview_pm = preview if (preview is not None and not preview.isNull()) else self._load_preview(ocr_source, row, thumbs)
        outer = QHBoxLayout(self)
        self.setLayoutDirection(Qt.LeftToRight)   # المعاينة يسارًا دائمًا
        outer.setDirection(QHBoxLayout.LeftToRight)
        form_w = QWidget()
        form_w.setLayoutDirection(Qt.RightToLeft)
        form_w.setMinimumWidth(520)
        lay = QVBoxLayout(form_w)
        lay.setContentsMargins(0, 0, 0, 0)
        self.lbl_preview = None
        if self._preview_pm is not None:
            panel = QWidget()
            panel.setFixedWidth(440)
            pl = QVBoxLayout(panel)
            pl.setContentsMargins(0, 0, 0, 0)
            title = QLabel("الصفحة الأولى")
            title.setAlignment(Qt.AlignCenter)
            title.setStyleSheet("font-weight:bold;color:#3C3489;")
            pl.addWidget(title)
            self.lbl_preview = QLabel()
            self.lbl_preview.setAlignment(Qt.AlignCenter)
            self.lbl_preview.setObjectName("preview")
            self.lbl_preview.setMinimumHeight(400)
            pl.addWidget(self.lbl_preview, 1)
            outer.addWidget(panel)
            self.setMinimumWidth(980)
            screen = QApplication.primaryScreen()
            if screen:
                av = screen.availableGeometry()
                self.resize(min(1020, int(av.width() * 0.95)),
                            min(820, int(av.height() * 0.95)))
        outer.addWidget(form_w, 1)
        self.thumb_strip = None
        if thumbs:                                   # شريط مصغّرات للعرض فقط
            lay.addWidget(QLabel("صفحات المراسلة:"))
            strip = QListWidget()
            strip.setViewMode(QListView.IconMode)
            strip.setFlow(QListView.LeftToRight)
            strip.setWrapping(False)
            strip.setMovement(QListView.Static)
            strip.setDragDropMode(QAbstractItemView.NoDragDrop)
            strip.setIconSize(QSize(54, 72))
            strip.setFixedHeight(112)
            strip.setSelectionMode(QAbstractItemView.NoSelection)
            for i, pm in enumerate(thumbs):
                it = QListWidgetItem(QIcon(pm.scaled(54, 72, Qt.KeepAspectRatio,
                                                     Qt.SmoothTransformation)), str(i + 1))
                it.setData(Qt.UserRole, i)
                strip.addItem(it)
            self.thumb_strip = strip
            lay.addWidget(strip)
        if prefill:
            b_same = QPushButton("نفس معلومات السابقة (المرسل إليهم وتاريخ الإصدار)")
            b_same.clicked.connect(self._apply_prefill)
            lay.addWidget(b_same)
        self.form = f = QFormLayout()

        self.lbl_num = QLabel()
        self.lbl_num.setStyleSheet("font-weight:bold;color:#3C3489;font-size:15px;")
        self.dt_recv = QDateEdit()
        self.dt_recv.setCalendarPopup(True)
        self.dt_recv.setDisplayFormat("yyyy-MM-dd")
        self.dt_recv.setLocale(QLocale(QLocale.English))
        self.dt_recv.setDate(QDate.fromString(row["received_date"], "yyyy-MM-dd")
                             if row else QDate.currentDate())
        self.dt_recv.dateChanged.connect(self._upd_num)

        # تحديد عدة مرسل إليهم: قائمة قابلة للتأشير + بحث سريع.
        # أول محدد هو الرئيسي (مجلد حفظ الملف).
        self._selected_sender_ids = []
        self.ed_sender_search = QLineEdit()
        self.ed_sender_search.setPlaceholderText("بحث عن مرسل إليه…")
        self.ed_sender_search.textChanged.connect(self._filter_recipients)
        btn_add = QToolButton()
        btn_add.setIcon(make_nav_icon("add"))
        btn_add.setIconSize(QSize(20, 20))
        btn_add.setToolTip("إضافة مرسل إليه جديد")
        btn_add.clicked.connect(self._new_sender)
        search_row = QHBoxLayout()
        search_row.setContentsMargins(0, 0, 0, 0)
        search_row.addWidget(self.ed_sender_search, 1)
        search_row.addWidget(btn_add)
        self.lst_senders = QListWidget()
        self.lst_senders.setMaximumHeight(132)
        self.lst_senders.setSelectionMode(QAbstractItemView.NoSelection)
        self.lst_senders.itemChanged.connect(self._recipient_toggled)
        self.lbl_recipients_hint = QLabel()
        self.lbl_recipients_hint.setObjectName("sub")
        self.lbl_recipients_hint.setWordWrap(True)
        sw = QWidget()
        sh = QVBoxLayout(sw)
        sh.setContentsMargins(0, 0, 0, 0)
        sh.setSpacing(4)
        sh.addLayout(search_row)
        sh.addWidget(self.lst_senders)
        sh.addWidget(self.lbl_recipients_hint)

        self.cmb_dept = QComboBox()
        self.cmb_dept.addItem("—", None)
        with db() as c:
            for r in c.execute("SELECT id,name FROM departments WHERE active=1 OR id=? ORDER BY name",
                               (row["dept_id"] if row else -1,)):
                self.cmb_dept.addItem(r["name"], r["id"])
        if row and row["dept_id"]:
            self.cmb_dept.setCurrentIndex(max(0, self.cmb_dept.findData(row["dept_id"])))

        self.ed_subject = QLineEdit(row["subject"] if row else "")
        self.cmb_imp = QComboBox()
        self.cmb_imp.addItems(IMPORTANCE)
        if row:
            self.cmb_imp.setCurrentText(row["importance"])
        # رقم المراسلة: سنة / رقم، والسنة الحالية جاهزة
        ref_parts = (row["ref_no"] if row else "").split("/")
        ref_number = ref_parts[0] if len(ref_parts) > 1 else (ref_parts[0] if ref_parts else "")
        ref_year = ref_parts[1] if len(ref_parts) > 1 else str(date.today().year)
        self.ed_refno_year = QLineEdit(ref_year)
        self.ed_refno_number = QLineEdit(ref_number if row else "")
        for ed, ph, width in [(self.ed_refno_year, "السنة", 70),
                              (self.ed_refno_number, "الرقم", 110)]:
            ed.setPlaceholderText(ph)
            ed.setMaxLength(10)
            ed.setFixedWidth(width)
            ed.setAlignment(Qt.AlignCenter)
        refno_w = QWidget()
        refno_l = QHBoxLayout(refno_w)
        refno_l.setContentsMargins(0, 0, 0, 0)
        refno_l.addWidget(QLabel("السنة"))
        refno_l.addWidget(self.ed_refno_year)
        refno_l.addWidget(QLabel("/"))
        refno_l.addWidget(QLabel("الرقم"))
        refno_l.addWidget(self.ed_refno_number)
        refno_l.addStretch()
        self.w_refno = refno_w
        # تاريخ المراسلة: سنة وشهر جاهزان، واليوم فارغ
        ref_date_parts = (row["ref_date"] if row else "").split("-")
        today = date.today()
        self.ed_ref_year = QLineEdit(ref_date_parts[0] if len(ref_date_parts) == 3 else str(today.year))
        self.ed_ref_month = QLineEdit(ref_date_parts[1] if len(ref_date_parts) == 3 else f"{today.month:02d}")
        self.ed_ref_day = QLineEdit(ref_date_parts[2] if len(ref_date_parts) == 3 else "")
        for ed, ph, width in [(self.ed_ref_year, "السنة", 70),
                              (self.ed_ref_month, "الشهر", 55),
                              (self.ed_ref_day, "اليوم", 55)]:
            ed.setPlaceholderText(ph)
            ed.setMaxLength(4 if ed is self.ed_ref_year else 2)
            ed.setFixedWidth(width)
            ed.setAlignment(Qt.AlignCenter)
        refdate_w = QWidget()
        refdate_l = QHBoxLayout(refdate_w)
        refdate_l.setContentsMargins(0, 0, 0, 0)
        for lbl, ed in [("السنة", self.ed_ref_year), ("الشهر", self.ed_ref_month),
                        ("اليوم", self.ed_ref_day)]:
            refdate_l.addWidget(QLabel(lbl))
            refdate_l.addWidget(ed)
        refdate_l.addStretch()
        self.w_ref = refdate_w

        self.sp_pages = QSpinBox()
        self.sp_pages.setRange(1, 500)
        self.sp_pages.setValue(row["pages"] if row else (scan_pages or 3))
        self.sp_pages.setEnabled(not row and not scan_pages)
        self.ed_notes = QPlainTextEdit(row["notes"] if row else "")
        self.ed_notes.setFixedHeight(60)

        f.addRow("رقم الصادر", self.lbl_num)
        f.addRow("تاريخ الإصدار", self.dt_recv)
        f.addRow("المرسل إليهم", sw)
        f.addRow("المصلحة المعنية", self.cmb_dept)
        subject_w = QWidget()
        subject_l = QHBoxLayout(subject_w)
        subject_l.setContentsMargins(0, 0, 0, 0)
        subject_l.addWidget(self.ed_subject, 1)
        if ocr_source:
            self.b_ocr = QPushButton("OCR")
            self.b_ocr.setToolTip("استخراج الموضوع والرقم والتاريخ من الصفحة الأولى")
            self.b_ocr.clicked.connect(self._run_ocr)
            subject_l.addWidget(self.b_ocr)
        f.addRow("الموضوع", subject_w)
        f.addRow("الأهمية", self.cmb_imp)
        f.addRow("رقم المراسلة", self.w_refno)
        f.addRow("تاريخ المراسلة", self.w_ref)
        f.addRow("ملاحظات", self.ed_notes)
        lay.addLayout(f)

        if row and on_rescan:
            rescan_row = QHBoxLayout()
            self.b_rescan_file = QPushButton("إعادة مسح الملف")
            self.b_rescan_file.setIcon(make_nav_icon("rescan"))
            self.b_rescan_file.setIconSize(QSize(20, 20))
            self.b_rescan_file.setToolTip(
                "مسح صفحات جديدة واستبدال ملف PDF الحالي عند حفظها في نافذة المسح")
            self.b_rescan_file.clicked.connect(self._rescan_file)
            self.lbl_rescan_state = QLabel("")
            self.lbl_rescan_state.setObjectName("sub")
            rescan_row.addWidget(self.b_rescan_file)
            rescan_row.addWidget(self.lbl_rescan_state, 1)
            lay.addLayout(rescan_row)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("حفظ")
        bb.button(QDialogButtonBox.Cancel).setText("إلغاء")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        self._fill_recipients(recipient_ids_of(row["id"]) if row else [])
        self._upd_num()

    @staticmethod
    def _load_preview(ocr_source, row, thumbs):
        path = ocr_source
        if not path and row and row["importance"] != "سري" and row["rel_path"]:
            path = full_path(row["rel_path"])
        if path and os.path.exists(path):
            try:
                if path.lower().endswith(".pdf"):
                    if FITZ_OK:
                        doc = fitz.open(path)
                        try:
                            page = doc.load_page(0)
                            zoom = 1000 / max(1, page.rect.width)
                            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                            pm = QPixmap.fromImage(QImage.fromData(pix.tobytes("png")))
                            if not pm.isNull():
                                return pm
                        finally:
                            doc.close()
                else:
                    pm = QPixmap(path)
                    if not pm.isNull():
                        return pm
            except Exception:
                pass
        if thumbs and not thumbs[0].isNull():
            return thumbs[0]
        return None

    def _fit_preview(self):
        if self.lbl_preview is not None and self._preview_pm is not None:
            size = self.lbl_preview.size()
            if size.width() > 10 and size.height() > 10:
                self.lbl_preview.setPixmap(self._preview_pm.scaled(
                    size, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_preview()

    def showEvent(self, event):
        super().showEvent(event)
        self._fit_preview()

    def thumb_order(self):
        if not self.thumb_strip:
            return []
        return [self.thumb_strip.item(i).data(Qt.UserRole)
                for i in range(self.thumb_strip.count())]

    def _fill_recipients(self, selected_ids=None):
        selected = list(selected_ids or [])
        self._selected_sender_ids = list(selected)
        self.lst_senders.blockSignals(True)
        self.lst_senders.clear()
        for r in senders_by_usage(selected):
            it = QListWidgetItem(f"{r['name']} ({r['category']})")
            it.setData(Qt.UserRole, r["id"])
            it.setData(Qt.UserRole + 1, r["name"])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if r["id"] in selected else Qt.Unchecked)
            self.lst_senders.addItem(it)
        self.lst_senders.blockSignals(False)
        self._filter_recipients(self.ed_sender_search.text())
        self._upd_recipients_hint()

    def _filter_recipients(self, text):
        needle = normalize_arabic(text or "")
        for i in range(self.lst_senders.count()):
            it = self.lst_senders.item(i)
            it.setHidden(bool(needle) and needle not in normalize_arabic(it.text()))

    def _recipient_toggled(self, item):
        sid = item.data(Qt.UserRole)
        if item.checkState() == Qt.Checked:
            if sid not in self._selected_sender_ids:
                self._selected_sender_ids.append(sid)
        elif sid in self._selected_sender_ids:
            self._selected_sender_ids.remove(sid)
        self._upd_recipients_hint()

    def _upd_recipients_hint(self):
        by_id = {}
        for i in range(self.lst_senders.count()):
            it = self.lst_senders.item(i)
            by_id[it.data(Qt.UserRole)] = it.data(Qt.UserRole + 1)
        names = [by_id[sid] for sid in self._selected_sender_ids if sid in by_id]
        if names:
            self.lbl_recipients_hint.setText(
                f"المحددون ({len(names)}): {'، '.join(names)} — "
                f"الرئيسي: {names[0]} (مجلد حفظ الملف).")
        else:
            self.lbl_recipients_hint.setText(
                "أشّر على مرسل إليه واحد على الأقل؛ أول محدد هو الرئيسي "
                "(مجلد حفظ الملف).")

    def selected_sender_ids(self):
        return list(self._selected_sender_ids)

    def set_selected_sender_ids(self, ids):
        wanted = list(dict.fromkeys(int(x) for x in ids if x))
        self._selected_sender_ids = wanted
        self.lst_senders.blockSignals(True)
        for i in range(self.lst_senders.count()):
            it = self.lst_senders.item(i)
            it.setCheckState(Qt.Checked if it.data(Qt.UserRole) in wanted
                             else Qt.Unchecked)
        self.lst_senders.blockSignals(False)
        self._upd_recipients_hint()

    def _rescan_file(self):
        if not self.row or not self.on_rescan:
            return
        if QMessageBox.question(
                self, "إعادة مسح الملف",
                "ستُفتح نافذة المسح. عند حفظ الصفحات المحددة فيها سيُستبدل ملف PDF الحالي فورًا، حتى لو ألغيت تعديل البيانات بعد ذلك.\nهل تتابع؟",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        if self.on_rescan():
            self.rescanned = True
            self.lbl_rescan_state.setText("تمت إعادة مسح الملف.")

    def _new_sender(self):
        d = SenderDialog(self)
        if d.exec_() == QDialog.Accepted:
            new_id = add_sender(d.values())
            self._fill_recipients([*self._selected_sender_ids, new_id])

    def _upd_num(self):
        if self.row:
            self.lbl_num.setText(f"{self.row['seq']} / {self.row['year']}  (مقفل)")
        else:
            y = self.dt_recv.date().year()
            self.lbl_num.setText(f"{next_seq(y)} / {y}  (يُمنح تلقائيًا)")

    def _run_ocr(self):
        self.b_ocr.setEnabled(False)
        self.b_ocr.setText("جارٍ OCR…")
        self._ocr_worker = _OcrWorker(self.ocr_source)
        self._ocr_worker.done.connect(self._ocr_done)
        self._ocr_worker.failed.connect(self._ocr_failed)
        self._ocr_worker.start()

    def _ocr_done(self, text):
        self.b_ocr.setEnabled(True)
        self.b_ocr.setText("OCR")
        fields = extract_fields(text)
        if fields.get("subject"):
            self.ed_subject.setText(fields["subject"])
        if fields.get("ref_no") and not self.ed_refno_number.text():
            self.ed_refno_number.setText(fields["ref_no"])
        if fields.get("ref_date"):
            y, m, d = fields["ref_date"].split("-")
            self.ed_ref_year.setText(y)
            self.ed_ref_month.setText(m)
            self.ed_ref_day.setText(d)
        if fields.get("importance"):
            self.cmb_imp.setCurrentText(fields["importance"])
        if fields.get("sender"):
            needle = normalize_arabic(fields["sender"])
            for i in range(self.lst_senders.count()):
                it = self.lst_senders.item(i)
                name = normalize_arabic(it.data(Qt.UserRole + 1))
                if needle and (needle in name or name in needle):
                    if it.data(Qt.UserRole) not in self._selected_sender_ids:
                        self.set_selected_sender_ids(
                            [*self._selected_sender_ids, it.data(Qt.UserRole)])
                    break
        if not fields.get("subject"):
            excerpt = (text or "").strip()[:600] or "(نص فارغ)"
            QMessageBox.information(
                self, "OCR",
                "لم يُعثر على سطر «الموضوع». بداية النص المستخرج:\n\n"
                + excerpt)

    def _ocr_failed(self, message):
        self.b_ocr.setEnabled(True)
        self.b_ocr.setText("OCR")
        QMessageBox.warning(self, "OCR", message)

    def _apply_prefill(self):
        p = self.prefill or {}
        ids = p.get("sender_ids") or ([p["sender_id"]] if p.get("sender_id") else [])
        if ids:
            self.set_selected_sender_ids(ids)
        if p.get("received_date"):
            self.dt_recv.setDate(QDate.fromString(p["received_date"], "yyyy-MM-dd"))
        if p.get("dept_id"):
            i = self.cmb_dept.findData(p["dept_id"])
            if i >= 0:
                self.cmb_dept.setCurrentIndex(i)

    def _ref_no_value(self):
        number = self.ed_refno_number.text().strip()
        year = self.ed_refno_year.text().strip()
        if not number:
            return ""
        return f"{number}/{year}" if year else number

    def _ref_date_value(self):
        day = self.ed_ref_day.text().strip()
        if not day:
            return ""
        try:
            return date(int(self.ed_ref_year.text()), int(self.ed_ref_month.text()),
                        int(day)).isoformat()
        except (TypeError, ValueError):
            return None

    def _duplicate_ref(self):
        """مراسلة سابقة لأي من المرسل إليهم وبالرقم نفسه (تنبيه لا منع)."""
        ref = self._ref_no_value()
        if not ref or not self._selected_sender_ids:
            return None
        exclude = self.row["id"] if self.row else -1
        target = "".join(ref.split()).casefold()
        marks = ",".join("?" * len(self._selected_sender_ids))
        with db() as c:
            rows = c.execute(
                "SELECT DISTINCT m.id,m.seq,m.year,m.subject,m.received_date,m.ref_no "
                "FROM mail m LEFT JOIN mail_recipients mr ON mr.mail_id=m.id "
                f"WHERE (m.sender_id IN ({marks}) OR mr.sender_id IN ({marks})) "
                "AND m.id<>? AND TRIM(COALESCE(m.ref_no,''))<>'' "
                "AND (m.deleted_at IS NULL OR m.deleted_at='')",
                (*self._selected_sender_ids, *self._selected_sender_ids,
                 exclude)).fetchall()
        for r in rows:
            if "".join((r["ref_no"] or "").split()).casefold() == target:
                return r
        return None

    def _duplicate_subject(self):
        """مراسلة سابقة بنفس الموضوع وتشترك في مرسل إليه واحد على الأقل."""
        subject = self.ed_subject.text().strip()
        if not subject or not self._selected_sender_ids:
            return None
        exclude = self.row["id"] if self.row else -1
        marks = ",".join("?" * len(self._selected_sender_ids))
        with db() as c:
            rows = c.execute(
                "SELECT DISTINCT m.id,m.seq,m.year,m.subject,m.received_date "
                "FROM mail m LEFT JOIN mail_recipients mr ON mr.mail_id=m.id "
                f"WHERE (m.sender_id IN ({marks}) OR mr.sender_id IN ({marks})) "
                "AND m.id<>? AND (m.deleted_at IS NULL OR m.deleted_at='')",
                (*self._selected_sender_ids, *self._selected_sender_ids,
                 exclude)).fetchall()
        target = normalize_arabic(subject)
        for r in rows:
            if normalize_arabic(r["subject"]) == target:
                return r
        return None

    def _ok(self):
        if not self._selected_sender_ids:
            QMessageBox.warning(self, "لم يُحدد مرسل إليه",
                                "أشّر على مرسل إليه واحد على الأقل من القائمة، "
                                "أو أضفه بزر +.")
            return
        if not self.ed_subject.text().strip():
            QMessageBox.warning(self, "بيانات ناقصة", "يرجى إدخال الموضوع.")
            return
        if self.row and self.dt_recv.date().year() != self.row["year"]:
            QMessageBox.warning(self, "لا يمكن تغيير السنة",
                                "السنة مرتبطة برقم الصادر واسم الملف، ويمكن التعديل داخل السنة نفسها فقط.")
            self.dt_recv.setDate(QDate.fromString(self.row["received_date"], "yyyy-MM-dd"))
            return
        rd = self._ref_date_value()
        if rd is None:
            QMessageBox.warning(self, "تاريخ غير صحيح",
                                "تحقق من سنة وشهر ويوم تاريخ المراسلة.")
            return
        if rd and rd > self.dt_recv.date().toString("yyyy-MM-dd") and QMessageBox.question(
                self, "تنبيه", "تاريخ المراسلة بعد تاريخ الإصدار، هل أنت متأكد؟",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        dup = self._duplicate_ref()
        if dup and QMessageBox.question(
                self, "مراسلة مكررة",
                f"يوجد لأحد المرسل إليهم مراسلة سابقة بنفس رقم المراسلة: {dup['ref_no']}\n"
                f"الصادر {dup['seq']}/{dup['year']} — بتاريخ {dup['received_date']}\n"
                f"الموضوع: {dup['subject'] or '—'}\n\n"
                "هل تريد حفظ هذه المراسلة رغم ذلك؟",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.accept()

    def values(self):
        return dict(
            received_date=self.dt_recv.date().toString("yyyy-MM-dd"),
            sender_id=self._selected_sender_ids[0] if self._selected_sender_ids else None,
            sender_ids=list(self._selected_sender_ids),
            dept_id=self.cmb_dept.currentData(),
            subject=self.ed_subject.text().strip(),
            importance=self.cmb_imp.currentText(),
            ref_no=self._ref_no_value(), ref_date=self._ref_date_value() or "",
            notes=self.ed_notes.toPlainText().strip(), pages=self.sp_pages.value())


class PageViewerDialog(QDialog):
    """عارض كبير لقراءة الصفحة قبل توزيعها، مع تنقل بالأسهم."""

    def __init__(self, parent, pages, index):
        super().__init__(parent)
        self.pages, self.index = pages, index
        self.setWindowTitle("عارض الصفحات")
        screen = QApplication.primaryScreen()
        if screen:
            available = screen.availableGeometry()
            self.resize(min(1100, int(available.width() * 0.9)),
                        min(950, int(available.height() * 0.92)))
        lay = QVBoxLayout(self)
        self.lbl = QLabel()
        self.lbl.setAlignment(Qt.AlignCenter)
        self.lbl.setObjectName("preview")
        lay.addWidget(self.lbl, 1)
        row = QHBoxLayout()
        self.b_prev = QPushButton("◀ السابق")
        self.b_next = QPushButton("التالي ▶")
        self.lbl_no = QLabel()
        self.lbl_no.setAlignment(Qt.AlignCenter)
        b_close = QPushButton("إغلاق")
        self.b_prev.clicked.connect(lambda: self._move(-1))
        self.b_next.clicked.connect(lambda: self._move(1))
        b_close.clicked.connect(self.close)
        row.addWidget(self.b_prev)
        row.addWidget(self.lbl_no, 1)
        row.addWidget(self.b_next)
        row.addWidget(b_close)
        lay.addLayout(row)
        QShortcut(QKeySequence(Qt.Key_Left), self, activated=lambda: self._move(1))
        QShortcut(QKeySequence(Qt.Key_Right), self, activated=lambda: self._move(-1))
        self._show()

    def _move(self, step):
        self.index = min(len(self.pages) - 1, max(0, self.index + step))
        self._show()

    def _show(self):
        p = self.pages[self.index]
        pm = QPixmap(p["path"])
        if p["rot"]:
            pm = pm.transformed(QTransform().rotate(p["rot"]),
                                Qt.SmoothTransformation)
        self._pix = pm
        self.lbl_no.setText(f"صفحة {self.index + 1} من {len(self.pages)}")
        self.b_prev.setEnabled(self.index > 0)
        self.b_next.setEnabled(self.index < len(self.pages) - 1)
        self._render()

    def _render(self):
        size = self.lbl.size()
        if size.width() > 50 and size.height() > 50:
            self.lbl.setPixmap(self._pix.scaled(
                size, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_pix"):
            self._render()


class DailyWelcomeDialog(QDialog):
    """نافذة أول فتح في اليوم: تحية متغيرة فقط."""

    GREETINGS = (
        "طاب يومك، وبالتوفيق في عملك.",
        "يوم موفق وإنجاز طيب.",
        "أهلًا بك، نتمنى لك يومًا هادئًا ومنظمًا.",
        "بداية موفقة ليوم جديد.",
        "نتمنى لك يومًا مثمرًا وخفيفًا.",
        "أهلًا وسهلًا.",
        "يوم سعيد وعمل موفق بإذن الله.",
    )

    def __init__(self, parent, now=None):
        super().__init__(parent)
        now = now or datetime.now()
        self.setWindowTitle("أهلًا بك")
        self.setMinimumSize(460, 180)
        lay = QVBoxLayout(self)
        if now.hour < 12:
            greeting = "صباح الخير"
        elif now.hour < 18:
            greeting = "طاب يومك"
        else:
            greeting = "مساء الخير"
        phrase = self.GREETINGS[now.date().toordinal() % len(self.GREETINGS)]
        self.lbl_greeting = QLabel(f"{greeting}، {phrase}")
        self.lbl_greeting.setStyleSheet(
            "font-size:20px;font-weight:bold;color:#3C3489;")
        self.lbl_greeting.setWordWrap(True)
        self.lbl_greeting.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.lbl_greeting, 1)
        buttons = QHBoxLayout()
        buttons.addStretch()
        b_close = QPushButton("إغلاق")
        b_close.setObjectName("primary")
        b_close.clicked.connect(self.accept)
        buttons.addWidget(b_close)
        lay.addLayout(buttons)

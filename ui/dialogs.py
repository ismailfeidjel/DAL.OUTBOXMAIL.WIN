"""
نوافذ الإدخال: المرسل إليه، المصلحة، المراسلة، ومعاينة الصفحات.
"""

import difflib
import os
from datetime import date, datetime

from PyQt5.QtCore import QDate, QLocale, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QIcon, QImage, QKeySequence, QPixmap, QTransform
from PyQt5.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QComboBox, QDateEdit, QDialog,
    QDialogButtonBox, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QListView, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
    QPushButton, QRadioButton,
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
    def __init__(self, parent, row=None, category=None):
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
        elif category in CATEGORIES:
            self.cmb_cat.setCurrentText(category)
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


_live_ocr_workers = set()   # يبقي خيوط OCR حية حتى تنتهي، ولو أُغلقت النافذة


class _OcrWorker(QThread):
    done = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, path):
        super().__init__()
        self.path = path

    def run(self):
        try:
            # quick: صفحة أولى ومرور واحد عند إضافة مراسلة جديدة فقط،
            # حتى لا ينافس الحفظ على المعالج. لا OCR خلفي بعد الحفظ.
            self.done.emit(ocr_file(self.path, quick=True))
        except Exception as e:
            self.failed.emit(str(e))


class RecipientsPopupDialog(QDialog):
    """اختيار المرسل إليهم: فئة واحدة (radio) ثم جهاتها (checkboxes).

    بدون تأشير أي جهة = الإرسال إلى كل جهات الفئة المختارة.
    """

    def __init__(self, parent, selected_ids=None):
        super().__init__(parent)
        self.setWindowTitle("اختيار المرسل إليهم")
        self.setMinimumWidth(520)
        self._initial_ids = list(dict.fromkeys(
            int(x) for x in (selected_ids or []) if x))
        self._senders = []
        self._category = None
        self._legacy_multi = False

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("١- اختر الفئة (فئة واحدة فقط):"))
        self.rb_cats = {}
        self._cat_group = QButtonGroup(self)
        grid = QGridLayout()
        for i, cat in enumerate(CATEGORIES):
            rb = QRadioButton(cat)
            self.rb_cats[cat] = rb
            self._cat_group.addButton(rb)
            rb.toggled.connect(
                lambda on, c=cat: self._category_changed(c) if on else None)
            grid.addWidget(rb, i // 4, i % 4)
        lay.addLayout(grid)

        hint = QLabel("٢- أشّر على الجهات المطلوبة — "
                      "بدون تأشير = الإرسال إلى كل جهات الفئة.")
        hint.setStyleSheet("font-weight:bold;color:#3C3489;")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        self.lbl_legacy = QLabel(
            "تنبيه: المرسل إليهم الحاليون من عدة فئات. التأكيد هنا سيُبقي "
            "جهات هذه الفئة فقط؛ الإلغاء يحفظهم كما هم.")
        self.lbl_legacy.setStyleSheet("color:#A32D2D;")
        self.lbl_legacy.setWordWrap(True)
        self.lbl_legacy.setVisible(False)
        lay.addWidget(self.lbl_legacy)

        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("بحث في جهات الفئة…")
        self.ed_search.textChanged.connect(self._filter)
        lay.addWidget(self.ed_search)

        self.lst = QListWidget()
        self.lst.setMinimumHeight(220)
        self.lst.setSelectionMode(QAbstractItemView.NoSelection)
        self.lst.itemChanged.connect(lambda _it: self._upd_summary())
        lay.addWidget(self.lst, 1)

        helpers = QHBoxLayout()
        self.b_all = QPushButton("تحديد الكل")
        self.b_all.clicked.connect(lambda: self._set_all(Qt.Checked))
        self.b_none = QPushButton("إلغاء التحديد (يعني الكل)")
        self.b_none.clicked.connect(lambda: self._set_all(Qt.Unchecked))
        self.b_add = QPushButton("إضافة مرسل إليه جديد…")
        self.b_add.clicked.connect(self._new_sender)
        helpers.addWidget(self.b_all)
        helpers.addWidget(self.b_none)
        helpers.addStretch()
        helpers.addWidget(self.b_add)
        lay.addLayout(helpers)

        self.lbl_summary = QLabel()
        self.lbl_summary.setWordWrap(True)
        self.lbl_summary.setStyleSheet(
            "background:#EEEDFE;border-radius:6px;padding:8px;color:#26215C;")
        lay.addWidget(self.lbl_summary)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.b_ok = bb.button(QDialogButtonBox.Ok)
        self.b_ok.setText("تأكيد الاختيار")
        bb.button(QDialogButtonBox.Cancel).setText("إلغاء")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        self._reload()
        category, checked = self._infer_initial()
        self._category = category
        self.rb_cats[category].blockSignals(True)
        self.rb_cats[category].setChecked(True)
        self.rb_cats[category].blockSignals(False)
        self.lbl_legacy.setVisible(self._legacy_multi)
        self._fill_list(checked)

    # ── البيانات ──────────────────────────────────────────────────────────
    def _reload(self):
        self._senders = [dict(r) for r in senders_by_usage(self._initial_ids)]
        counts = {cat: 0 for cat in CATEGORIES}
        for r in self._senders:
            if r["category"] in counts:
                counts[r["category"]] += 1
        for cat, rb in self.rb_cats.items():
            rb.setText(f"{cat} ({counts[cat]})")

    def _members(self, category=None):
        category = category or self._category
        return [r for r in self._senders if r["category"] == category]

    def _infer_initial(self):
        """الفئة من أول مرسل إليه حالي؛ الكل يُعرض بلا تأشير."""
        by_id = {r["id"]: r for r in self._senders}
        known = [by_id[sid] for sid in self._initial_ids if sid in by_id]
        if not known:
            for cat in ("دوائر",) + tuple(CATEGORIES):
                if self._members(cat):
                    return cat, []
            return "دوائر", []
        category = known[0]["category"]
        if category not in CATEGORIES:
            category = "أخرى"
        checked = [r["id"] for r in known if r["category"] == category]
        self._legacy_multi = len(checked) != len(known)
        member_ids = [r["id"] for r in self._members(category)]
        if member_ids and set(checked) == set(member_ids):
            checked = []          # الكل: التمثيل الموحّد هو بلا تأشير
        return category, checked

    def _fill_list(self, checked_ids):
        checked = set(checked_ids)
        self.lst.blockSignals(True)
        self.lst.clear()
        for r in self._members():
            it = QListWidgetItem(r["name"])
            it.setData(Qt.UserRole, r["id"])
            it.setData(Qt.UserRole + 1, r["name"])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if r["id"] in checked else Qt.Unchecked)
            self.lst.addItem(it)
        self.lst.blockSignals(False)
        self._filter(self.ed_search.text())
        self._upd_summary()

    def _category_changed(self, category):
        if category == self._category:
            return
        self._category = category
        self.lbl_legacy.setVisible(False)
        self._fill_list([])       # تبديل الفئة يصفّر التأشير: بلا تأشير = الكل

    def _filter(self, text):
        needle = normalize_arabic(text or "")
        for i in range(self.lst.count()):
            it = self.lst.item(i)
            it.setHidden(bool(needle)
                         and needle not in normalize_arabic(it.text()))

    def _set_all(self, state):
        self.lst.blockSignals(True)
        for i in range(self.lst.count()):
            self.lst.item(i).setCheckState(state)
        self.lst.blockSignals(False)
        self._upd_summary()

    def _new_sender(self):
        was_all = self.is_all()
        checked = self.checked_ids()
        d = SenderDialog(self, category=self._category)
        if d.exec_() != QDialog.Accepted:
            return
        new_id = add_sender(d.values())
        if new_id not in self._initial_ids:
            self._initial_ids.append(new_id)
        self._reload()
        # إن كان الاختيار «الكل» يبقى «الكل» ويشمل الجديد؛ وإلا يُؤشَّر الجديد.
        self._fill_list([] if was_all else [*checked, new_id])

    # ── النتيجة ───────────────────────────────────────────────────────────
    def category(self):
        return self._category

    def checked_ids(self):
        return [self.lst.item(i).data(Qt.UserRole)
                for i in range(self.lst.count())
                if self.lst.item(i).checkState() == Qt.Checked]

    def is_all(self):
        members = self._members()
        checked = self.checked_ids()
        return bool(members) and (not checked
                                  or len(checked) == len(members))

    def result_ids(self):
        """المؤشَّرون فقط، أو كل جهات الفئة عند عدم التأشير.

        ترتيب الرئيسي: أول محدد سابقًا إن بقي محددًا، وإلا أول القائمة.
        """
        checked = self.checked_ids()
        if not checked:
            return [r["id"] for r in self._members()]
        prior = [sid for sid in self._initial_ids if sid in checked]
        return prior + [sid for sid in checked if sid not in prior]

    def summary_text(self):
        members = self._members()
        if not members:
            return (f"لا توجد جهات في فئة «{self._category}» بعد — "
                    "أضف مرسلًا إليه جديدًا أو اختر فئة أخرى.")
        ids = self.result_ids()
        by_id = {r["id"]: r["name"] for r in members}
        if self.is_all():
            return (f"سيُرسل إلى: كل {self._category} ({len(ids)}) — "
                    f"الرئيسي: {by_id[ids[0]]} (مجلد حفظ الملف).")
        names = [by_id[sid] for sid in ids]
        return (f"سيُرسل إلى ({len(names)}): {'، '.join(names)} — "
                f"الرئيسي: {names[0]} (مجلد حفظ الملف).")

    def _upd_summary(self):
        self.lbl_summary.setText(self.summary_text())
        self.b_ok.setEnabled(bool(self._members()))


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
        self._ocr_auto_run = False      # التشغيل الحالي تلقائي أم يدوي
        self._ocr_auto_started = False  # التلقائي مرة واحدة عند الفتح
        self._ocr_text = ""             # نص OCR الكامل للحفظ والبحث (جديدة فقط)
        self.b_ocr = None               # زر OCR للمراسلة الجديدة فقط
        self._subject_dirty = False     # حرّره المستخدم قبل انتهاء OCR
        self._date_dirty = False
        self._recipients_dirty = False
        self._setting_date = False      # تغيير برمجي للتاريخ لا تحرير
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
        self.dt_recv.dateChanged.connect(self._mark_date_dirty)

        # اختيار المرسل إليهم في نافذة منبثقة: فئة واحدة ثم جهاتها،
        # وبدون تأشير = كل جهات الفئة. هنا ملخص الاختيار فقط.
        self._selected_sender_ids = []
        self._recipients_category = None
        self._recipients_all = False
        self.lbl_recipients_hint = QLabel()
        self.lbl_recipients_hint.setObjectName("sub")
        self.lbl_recipients_hint.setWordWrap(True)
        self.b_recipients = QPushButton("اختيار المرسل إليهم…")
        self.b_recipients.clicked.connect(self._open_recipients)
        sw = QWidget()
        sh = QHBoxLayout(sw)
        sh.setContentsMargins(0, 0, 0, 0)
        sh.setSpacing(6)
        sh.addWidget(self.lbl_recipients_hint, 1)
        sh.addWidget(self.b_recipients)

        self.cmb_dept = QComboBox()
        self.cmb_dept.addItem("—", None)
        with db() as c:
            for r in c.execute("SELECT id,name FROM departments WHERE active=1 OR id=? ORDER BY name",
                               (row["dept_id"] if row else -1,)):
                self.cmb_dept.addItem(r["name"], r["id"])
        if row and row["dept_id"]:
            self.cmb_dept.setCurrentIndex(max(0, self.cmb_dept.findData(row["dept_id"])))

        self.ed_subject = QLineEdit(row["subject"] if row else "")
        self.ed_subject.textEdited.connect(
            lambda _t: setattr(self, "_subject_dirty", True))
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
        if ocr_source and not row:
            # OCR عند إضافة مراسلة جديدة فقط؛ التعديل وإعادة المسح بلا OCR.
            self.b_ocr = QPushButton("OCR")
            self.b_ocr.setToolTip("استخراج الموضوع والرقم والتاريخ من الصفحة الأولى")
            self.b_ocr.clicked.connect(self._run_ocr)
            subject_l.addWidget(self.b_ocr)
        f.addRow("الموضوع", subject_w)
        f.addRow("الأهمية", self.cmb_imp)
        f.addRow("رقم المراسلة", self.w_refno)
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
        # OCR تلقائي مرة واحدة عند فتح نافذة مراسلة جديدة من مسح/استيراد،
        # فيملأ الموضوع وتاريخ الإصدار دون ضغط الزر. لا OCR في التعديل.
        if (self.ocr_source and not self.row
                and not self._ocr_auto_started):
            self._ocr_auto_started = True
            QTimer.singleShot(0, lambda: self._run_ocr(auto=True))

    def _mark_date_dirty(self, _date):
        if not self._setting_date:
            self._date_dirty = True

    def _set_issue_date(self, qdate):
        self._setting_date = True
        try:
            self.dt_recv.setDate(qdate)
        finally:
            self._setting_date = False

    def thumb_order(self):
        if not self.thumb_strip:
            return []
        return [self.thumb_strip.item(i).data(Qt.UserRole)
                for i in range(self.thumb_strip.count())]

    def _fill_recipients(self, selected_ids=None):
        self.set_selected_sender_ids(selected_ids or [])

    def _open_recipients(self):
        d = RecipientsPopupDialog(self, self._selected_sender_ids)
        if d.exec_() == QDialog.Accepted:
            self._recipients_dirty = True
            self._selected_sender_ids = d.result_ids()
            self._recipients_category = d.category()
            self._recipients_all = d.is_all()
            self._upd_recipients_hint()

    def _upd_recipients_hint(self):
        if not self._selected_sender_ids:
            self.lbl_recipients_hint.setText(
                "لم يُحدد مرسل إليهم بعد — اضغط «اختيار المرسل إليهم…»")
            return
        by_id = {r["id"]: r for r in senders_by_usage(
            self._selected_sender_ids)}
        names = [by_id[sid]["name"] for sid in self._selected_sender_ids
                 if sid in by_id]
        if not names:
            self.lbl_recipients_hint.setText(
                "لم يُحدد مرسل إليهم بعد — اضغط «اختيار المرسل إليهم…»")
        elif self._recipients_all and self._recipients_category:
            self.lbl_recipients_hint.setText(
                f"كل {self._recipients_category} ({len(names)}) — "
                f"الرئيسي: {names[0]}.")
        else:
            self.lbl_recipients_hint.setText(
                f"المحددون ({len(names)}): {'، '.join(names)} — "
                f"الرئيسي: {names[0]}.")

    def selected_sender_ids(self):
        return list(self._selected_sender_ids)

    def set_selected_sender_ids(self, ids):
        wanted = list(dict.fromkeys(int(x) for x in ids if x))
        self._selected_sender_ids = wanted
        # استنتاج الفئة و«الكل» للملخص (تعديل/سابقة/OCR)
        self._recipients_category = None
        self._recipients_all = False
        if wanted:
            rows = [dict(r) for r in senders_by_usage(wanted)]
            by_id = {r["id"]: r for r in rows}
            known = [by_id[sid] for sid in wanted if sid in by_id]
            if known:
                cats = {r["category"] for r in known}
                if len(cats) == 1:
                    cat = known[0]["category"]
                    members = [r for r in rows if r["category"] == cat]
                    self._recipients_category = cat
                    self._recipients_all = (
                        len(members) > 1
                        and {r["id"] for r in members} == set(wanted))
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

    def _upd_num(self):
        if self.row:
            self.lbl_num.setText(f"{self.row['seq']} / {self.row['year']}  (مقفل)")
        else:
            y = self.dt_recv.date().year()
            self.lbl_num.setText(f"{next_seq(y)} / {y}  (يُمنح تلقائيًا)")

    def _run_ocr(self, auto=False):
        if self.row or not self.ocr_source or self.b_ocr is None:
            return
        if self._ocr_worker is not None and self._ocr_worker.isRunning():
            return
        self._ocr_auto_run = auto
        self.b_ocr.setEnabled(False)
        self.b_ocr.setText("جارٍ OCR…")
        worker = _OcrWorker(self.ocr_source)
        self._ocr_worker = worker
        # الخيط يعيش مستقلًا عن النافذة: الحفظ/الإغلاق أثناء OCR لا
        # ينتظره ولا يُتلف خيطًا يعمل، ونتيجته المتأخرة تُهمل (done()).
        _live_ocr_workers.add(worker)
        worker.finished.connect(
            lambda w=worker: _live_ocr_workers.discard(w))
        worker.done.connect(self._ocr_done)
        worker.failed.connect(self._ocr_failed)
        worker.start()

    def done(self, result):
        # فصل نتيجة OCR المتأخرة قبل الإغلاق: لا لمس لعناصر نافذة
        # أُغلقت، ولا انتظار للخيط عند الضغط على حفظ.
        worker = self._ocr_worker
        if worker is not None:
            for signal, slot in ((worker.done, self._ocr_done),
                                 (worker.failed, self._ocr_failed)):
                try:
                    signal.disconnect(slot)
                except (TypeError, RuntimeError):
                    pass
        super().done(result)

    def _ocr_done(self, text):
        auto = self._ocr_auto_run
        # يُحفظ النص الكامل مع المراسلة الجديدة للبحث داخله، فلا حاجة
        # لأي OCR خلفي بعد الحفظ. السري يُستبعد عند الحفظ (repository).
        self._ocr_text = text or ""
        self.b_ocr.setEnabled(True)
        self.b_ocr.setText("OCR")
        fields = extract_fields(text)
        # التلقائي لا يكتب فوق ما حرّره المستخدم أثناء الانتظار؛
        # اليدوي ضغطة صريحة فيملأ كما كان.
        if fields.get("subject") and not (auto and self._subject_dirty):
            self.ed_subject.setText(fields["subject"])
        if fields.get("ref_no") and not self.ed_refno_number.text():
            self.ed_refno_number.setText(fields["ref_no"])
        if fields.get("ref_date") and not (auto and self._date_dirty):
            # تاريخ واحد في الواجهة: يملأ تاريخ الإصدار.
            self._set_issue_date(
                QDate.fromString(fields["ref_date"], "yyyy-MM-dd"))
        if fields.get("importance"):
            self.cmb_imp.setCurrentText(fields["importance"])
        if fields.get("sender") and not (auto and self._recipients_dirty):
            # اقتراح OCR: تُختار فئة الجهة المطابقة وتُؤشَّر وحدها.
            needle = normalize_arabic(fields["sender"])
            for r in senders_by_usage(self._selected_sender_ids):
                name = normalize_arabic(r["name"])
                if needle and (needle in name or name in needle):
                    self.set_selected_sender_ids([r["id"]])
                    break
        if not fields.get("subject") and not auto:
            excerpt = (text or "").strip()[:600] or "(نص فارغ)"
            QMessageBox.information(
                self, "OCR",
                "لم يُعثر على سطر «الموضوع». بداية النص المستخرج:\n\n"
                + excerpt)

    def _ocr_failed(self, message):
        auto = self._ocr_auto_run
        self.b_ocr.setEnabled(True)
        self.b_ocr.setText("OCR")
        if auto:
            # فشل التلقائي صامت: تلميح على الزر فقط، والضغط يعيد المحاولة.
            self.b_ocr.setToolTip(
                "تعذّر OCR التلقائي: " + str(message)
                + "\nاضغط لإعادة المحاولة يدويًا.")
        else:
            QMessageBox.warning(self, "OCR", message)

    def _apply_prefill(self):
        p = self.prefill or {}
        ids = p.get("sender_ids") or ([p["sender_id"]] if p.get("sender_id") else [])
        if ids:
            self._recipients_dirty = True
            self.set_selected_sender_ids(ids)
        if p.get("received_date"):
            self._set_issue_date(
                QDate.fromString(p["received_date"], "yyyy-MM-dd"))
            self._date_dirty = True   # اختيار صريح: لا يكتبه OCR التلقائي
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
                                "اضغط «اختيار المرسل إليهم…» واختر الفئة؛ "
                                "بدون تأشير جهات تُرسل المراسلة إلى كل جهات الفئة.")
            return
        if not self.ed_subject.text().strip():
            QMessageBox.warning(self, "بيانات ناقصة", "يرجى إدخال الموضوع.")
            return
        if self.row and self.dt_recv.date().year() != self.row["year"]:
            QMessageBox.warning(self, "لا يمكن تغيير السنة",
                                "السنة مرتبطة برقم الصادر واسم الملف، ويمكن التعديل داخل السنة نفسها فقط.")
            self.dt_recv.setDate(QDate.fromString(self.row["received_date"], "yyyy-MM-dd"))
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
            ref_no=self._ref_no_value(),
            ref_date=self.dt_recv.date().toString("yyyy-MM-dd"),
            notes=self.ed_notes.toPlainText().strip(), pages=self.sp_pages.value(),
            ocr_text=self._ocr_text if not self.row else "")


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

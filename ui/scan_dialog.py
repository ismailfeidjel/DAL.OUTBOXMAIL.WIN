"""
نافذة المسح: المصغّرات، التحديد، التدوير، وحفظ كل مراسلة.
"""

import os
import shutil
import tempfile
import uuid

from PyQt5.QtCore import QEvent, QRect, QSize, QTimer, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPixmap, QTransform
from PyQt5.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QGroupBox,
    QHBoxLayout, QLabel, QListView, QListWidget, QListWidgetItem, QMenu,
    QMessageBox, QProgressBar, QPushButton, QScrollArea, QSlider, QSplitter,
    QVBoxLayout, QWidget
)

from config import SCAN_DEFAULTS
from database import db, get_setting, set_setting
from paths import full_path
from pdf_tools import append_pages_to_pdf, make_pdf_writer, truncate_pdf
from repository import create_mail, get_mail
from scanner import NO_SCANNER, ScanWorker, analyze_page, list_wia_devices, probe_scanner, simulating
from ui.dialogs import MailDialog, PageViewerDialog
from ui.icons import make_nav_icon


class ScanDialog(QDialog):
    mail_saved = pyqtSignal(int)
    TW, TH = 110, 150
    # ثلاث درجات فقط لحجم المصغّرات: صغير / متوسط / كبير
    THUMB_STEPS = ((80, "صغير"), (110, "متوسط"), (200, "كبير"))

    def __init__(self, parent, append_mail=None, replace_mail=None):
        super().__init__(parent)
        self.append_mail = append_mail
        self.replace_mail = replace_mail
        title = ("إضافة صفحات إلى مراسلة" if append_mail else
                 "إعادة مسح مراسلة" if replace_mail else "مسح جديد")
        self.setWindowTitle(title + (" — وضع المحاكاة" if simulating() else ""))
        self.workdir = tempfile.mkdtemp(prefix="outmail_")
        self.pages, self.undo_stack, self.saves = [], [], []   # الصفحات بالترتيب، لقطات التراجع، سجل الحفظ
        self.prefill, self.worker = None, None
        self._rescan_uid = self._insert_at = None
        self._thumbs, self._icons = {}, {}
        self._pix_path, self._pix, self.zoom = None, None, None  # None = ملاءمة
        self.thumb_w = self.THUMB_STEPS[1][0]
        self.thumb_h = int(self.thumb_w * self.TH / self.TW)
        self._scan_mode, self._scan_count, self._stop_requested = None, 0, False
        self._scan_warned = set()
        self._grid_margin = None
        self.caps = dict(flatbed=True, feeder=False)
        self._build()
        # حجم ثابت: لا تصغير ولا تكبير ولا سحب للحواف، مع احترام أصغر حجم يفرضه التصميم
        screen = QApplication.primaryScreen()
        if screen:
            available = screen.availableGeometry()
            width = min(1400, int(available.width() * 0.94))
            height = min(900, int(available.height() * 0.92))
        else:
            width, height = 1250, 760
        hint = self.minimumSizeHint()
        self.setFixedSize(max(width, hint.width()), max(height, hint.height()))
        self.setSizeGripEnabled(False)
        self._refresh_devices()
        self._rebuild([])
        QTimer.singleShot(0, lambda: self._rebuild([]))

    # ── البناء ───────────────────────────────────────────────────────────────
    def _btn(self, text, fn, name="", icon=None):
        b = QPushButton(text)
        if name:
            b.setObjectName(name)
        if icon:
            b.setIcon(make_nav_icon(icon))
            b.setIconSize(QSize(20, 20))
        b.clicked.connect(fn)
        return b

    def _build(self):
        lay = QVBoxLayout(self)
        if simulating():
            lb = QLabel("وضع المحاكاة: لا يوجد ماسح حقيقي. تُنشأ صفحات وهمية لتجربة الواجهة.")
            lb.setStyleSheet("background:#FFF1CC;color:#4A3000;border-radius:6px;padding:6px;")
            lay.addWidget(lb)
        # شريط أدوات مجمّع: مسح / تعديل / إعدادات
        def group(title, widgets):
            box = QGroupBox(title)
            row = QHBoxLayout(box)
            row.setContentsMargins(8, 4, 8, 6)
            row.setSpacing(5)
            for w in widgets:
                row.addWidget(w)
            return box

        self.b_glass = self._btn("مسح من الزجاج", lambda: self._start_scan("glass"), "primary", "scan")
        self.b_feed = self._btn("مسح كل الأوراق", lambda: self._start_scan("feeder"), "primary", "feeder")
        self.b_stop = self._btn("إيقاف", self._stop_scan, "danger", "stop")
        self.b_stop.setEnabled(False)
        self.b_stop.hide()
        self.chk_after = QCheckBox("إدراج بعد المحددة")
        self.chk_sound = QCheckBox("تنبيه صوتي")
        self.chk_sound.setChecked(get_setting("scan_sound", "1") != "0")
        self.chk_sound.setToolTip("صوت عند انتهاء الدفعة أو حدوث انحشار")
        self.chk_sound.toggled.connect(
            lambda on: set_setting("scan_sound", "1" if on else "0"))
        scan_group = group("المسح", [self.b_glass, self.b_feed, self.b_stop,
                                     self.chk_after, self.chk_sound])

        self.cmb_dev = QComboBox()
        self.cmb_dev.setMinimumWidth(170)
        self.cmb_dev.currentIndexChanged.connect(self._probe)
        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem("إعدادات الزجاج", "glass")
        self.cmb_mode.addItem("إعدادات التغذية", "feeder")
        self.cmb_mode.currentIndexChanged.connect(self._load_mode_settings)
        self.cmb_dpi, self.cmb_color = QComboBox(), QComboBox()
        for d in (150, 200, 300, 600):
            self.cmb_dpi.addItem(f"{d} DPI", d)
        self.cmb_color.addItem("رمادي", "Gray")
        self.cmb_color.addItem("ألوان", "Color")
        self.cmb_dpi.currentIndexChanged.connect(self._save_mode_settings)
        self.cmb_color.currentIndexChanged.connect(self._save_mode_settings)
        self.b_refresh_devices = self._btn("", self._refresh_devices, icon="refresh")
        self.b_refresh_devices.setToolTip("تحديث قائمة الماسحات")
        self.thumb_slider = QSlider(Qt.Horizontal)
        self.thumb_slider.setRange(0, len(self.THUMB_STEPS) - 1)
        self.thumb_slider.setSingleStep(1)
        self.thumb_slider.setPageStep(1)
        self.thumb_slider.setTickPosition(QSlider.TicksBelow)
        self.thumb_slider.setTickInterval(1)
        self.thumb_slider.setFixedWidth(112)
        self.thumb_slider.setValue(1)                # الوسط = متوسط
        self._update_thumb_tip(1)
        self.thumb_slider.valueChanged.connect(self._set_thumb_size)
        self.thumb_box = QWidget()
        tb = QVBoxLayout(self.thumb_box)
        tb.setContentsMargins(0, 0, 0, 0)
        tb.setSpacing(0)
        tb.addWidget(self.thumb_slider)
        marks = QHBoxLayout()
        marks.setContentsMargins(0, 0, 0, 0)
        marks.setSpacing(0)
        for text, align in (("صغير", Qt.AlignRight | Qt.AlignVCenter),
                            ("متوسط", Qt.AlignHCenter | Qt.AlignVCenter),
                            ("كبير", Qt.AlignLeft | Qt.AlignVCenter)):
            lb = QLabel(text)
            f = lb.font()
            f.setPointSize(max(6, f.pointSize() - 3))
            lb.setFont(f)
            lb.setStyleSheet("color:#6B6A65; background:transparent;")
            lb.setAlignment(align)
            marks.addWidget(lb, 1)
        tb.addLayout(marks)
        settings_group = group("الإعدادات", [self.cmb_dev, self.b_refresh_devices,
                                            self.cmb_mode, self.cmb_dpi, self.cmb_color,
                                            QLabel("المصغّرات"), self.thumb_box])

        self.b_rescan = self._btn("إعادة مسح", self._rescan, icon="rescan")
        rotate_r = self._btn("", lambda: self._rotate(90), icon="rotate")
        rotate_r.setToolTip("تدوير يمين")
        rotate_l = self._btn("", lambda: self._rotate(270), icon="undo")
        rotate_l.setToolTip("تدوير يسار")
        rotate_180 = self._btn("", lambda: self._rotate(180), icon="refresh")
        rotate_180.setToolTip("تدوير 180")
        shift_r = self._btn("", lambda: self._shift(-1), icon="shift")
        shift_r.setToolTip("تقديم")
        shift_l = self._btn("", lambda: self._shift(1), icon="shift")
        shift_l.setToolTip("تأخير")
        b_delete = self._btn("", self._delete, "danger", "delete")
        b_delete.setToolTip("حذف")
        b_undo = self._btn("", self._undo, icon="undo")
        b_undo.setToolTip("تراجع")
        self.b_select_unsaved = self._btn("تحديد غير المحفوظ", self._select_unsaved, icon="select")
        self.b_select_blank = self._btn("تحديد الصفحات الفارغة", self._select_blank, icon="select")
        self.b_select_blank.setToolTip(
            "يحدّد الصفحات البيضاء فقط دون حذفها؛ راجعها ثم اضغط حذف")
        self.b_preview = self._btn("المعاينة", lambda: self._set_preview_open(self.b_preview.isChecked()), icon="eye")
        self.b_preview.setCheckable(True)
        self.b_preview.setChecked(False)
        self.tools = [rotate_r, rotate_l, rotate_180, shift_r, shift_l,
                      b_delete, b_undo, self.b_select_unsaved, self.b_select_blank,
                      self.b_preview]
        edit_group = group("التعديل", [self.b_rescan, *self.tools])

        r1 = QHBoxLayout()
        r1.addWidget(scan_group)
        r1.addStretch()
        r1.addWidget(settings_group)
        lay.addLayout(r1)
        r2 = QHBoxLayout()
        r2.addWidget(edit_group)
        r2.addStretch()
        lay.addLayout(r2)

        sp = QSplitter(Qt.Horizontal)
        self.grid = QListWidget()
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setIconSize(QSize(self.thumb_w, self.thumb_h))
        self.grid.setGridSize(QSize(self.thumb_w + 26, self.thumb_h + 30))
        grid_font = self.grid.font()
        grid_font.setPointSize(9)
        self.grid.setFont(grid_font)
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setMovement(QListView.Snap)       # Snap item to grid
        self.grid.setDragDropMode(QAbstractItemView.InternalMove)
        self.grid.setDefaultDropAction(Qt.MoveAction)
        self.grid.setDragEnabled(True)
        self.grid.setAcceptDrops(True)
        self.grid.setDropIndicatorShown(True)
        self.grid.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.grid.setSpacing(4)
        self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._page_context_menu)
        self.grid.itemDoubleClicked.connect(self._open_viewer)
        self.grid.viewport().installEventFilter(self)
        self.grid.itemSelectionChanged.connect(self._on_sel)
        self.grid.model().rowsMoved.connect(self._on_moved)
        sp.addWidget(self.grid)
        right = QWidget()
        self.preview_widget = right
        self._preview_open = False
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.lbl_prev = QLabel("معاينة الصفحة المحددة")
        self.lbl_prev.setAlignment(Qt.AlignCenter)
        self.scroll.setWidget(self.lbl_prev)
        rl.addWidget(self.scroll, 1)
        zr = QHBoxLayout()
        for text, fn in [("تكبير +", lambda: self._zoom_step(1.25)),
                         ("تصغير −", lambda: self._zoom_step(0.8)),
                         ("ملاءمة", lambda: self._set_zoom(None))]:
            zr.addWidget(self._btn(text, fn))
        rl.addLayout(zr)
        sp.addWidget(right)
        self._splitter = sp
        right.hide()                         # المعاينة مغلقة افتراضيًا
        sp.setSizes([1200, 0])
        lay.addWidget(sp, 1)

        bot = QHBoxLayout()
        self.lbl_count = QLabel()
        self.lbl_count.setStyleSheet("font-size:15px; font-weight:bold;")
        self.pbar = QProgressBar()
        self.pbar.setRange(0, 0)
        self.pbar.setFixedWidth(160)
        self.pbar.setVisible(False)
        self.lbl_prog = QLabel("")
        self.lbl_prog.setStyleSheet("color:#534AB7;")
        bot.addWidget(self.lbl_count)
        bot.addWidget(self.pbar)
        bot.addWidget(self.lbl_prog)
        bot.addStretch()
        self.b_undo_save = self._btn("تراجع عن آخر حفظ", self._undo_last_save, "danger", "undo")
        save_text = ("إضافة المحدد إلى المراسلة" if self.append_mail else
                     "حفظ المحدد بدل الملف الحالي" if self.replace_mail else
                     "حفظ المحدد كمراسلة")
        self.b_save = self._btn(save_text, self._save_selected, "primary", "save")
        self.b_undo_save.hide()
        bot.addWidget(self.b_undo_save)
        bot.addWidget(self.b_save)
        lay.addLayout(bot)

    # ── الماسح ───────────────────────────────────────────────────────────────
    def _refresh_devices(self):
        names = list_wia_devices()
        last = get_setting("scan_device")
        self.cmb_dev.blockSignals(True)
        self.cmb_dev.clear()
        for n in names:
            self.cmb_dev.addItem(n, n)
        if not names:
            self.cmb_dev.addItem(NO_SCANNER, None)
        self.cmb_dev.setCurrentIndex(max(0, self.cmb_dev.findData(last)))
        self.cmb_dev.blockSignals(False)
        mode = get_setting("scan_mode", "glass")
        self.cmb_mode.blockSignals(True)
        self.cmb_mode.setCurrentIndex(max(0, self.cmb_mode.findData(mode)))
        self.cmb_mode.blockSignals(False)
        self._load_mode_settings()
        self._probe()

    def _load_mode_settings(self, *_):
        mode = self.cmb_mode.currentData() or "glass"
        dpi, color = SCAN_DEFAULTS[mode]
        self.cmb_dpi.blockSignals(True)
        self.cmb_color.blockSignals(True)
        self.cmb_dpi.setCurrentIndex(max(0, self.cmb_dpi.findData(
            int(get_setting(f"scan_dpi_{mode}", str(dpi))))))
        self.cmb_color.setCurrentIndex(max(0, self.cmb_color.findData(
            get_setting(f"scan_color_{mode}", color))))
        self.cmb_dpi.blockSignals(False)
        self.cmb_color.blockSignals(False)

    def _save_mode_settings(self, *_):
        mode = self.cmb_mode.currentData() or "glass"
        if self.cmb_dpi.currentData():
            set_setting(f"scan_dpi_{mode}", str(self.cmb_dpi.currentData()))
        if self.cmb_color.currentData():
            set_setting(f"scan_color_{mode}", self.cmb_color.currentData())

    def _probe(self, *_):
        name = self.cmb_dev.currentData()
        self.caps = probe_scanner(name) if name else dict(flatbed=False, feeder=False)
        self._busy(False)

    def _busy(self, b):
        running = bool(b)
        self.b_glass.setEnabled(self.caps["flatbed"] and not running)
        self.b_feed.setEnabled(self.caps["feeder"] and not running)
        self.b_rescan.setEnabled(self.caps["flatbed"] and not running)
        self.b_feed.setToolTip("" if self.caps["feeder"] else "هذا الماسح لا يدعم التغذية التلقائية")
        for widget in [self.chk_after, self.chk_sound, self.cmb_dev, self.b_refresh_devices,
                       self.cmb_mode, self.cmb_dpi, self.cmb_color,
                       self.thumb_box, *self.tools, self.b_save]:
            widget.setEnabled(not running)
        self.b_stop.setVisible(running and self._scan_mode == "feeder")
        self.b_stop.setEnabled(running and self._scan_mode == "feeder"
                               and not self._stop_requested)
        self.b_undo_save.setVisible(bool(self.saves))
        self.b_undo_save.setEnabled(bool(self.saves) and not running)
        self.pbar.setVisible(running)

    def _start_scan(self, mode, rescan_uid=None):
        if self.worker and self.worker.isRunning():
            return
        name = self.cmb_dev.currentData()
        if not name:
            QMessageBox.warning(self, "لا ماسح", "لم يُعثر على ماسح.\nتأكد من التوصيل ثم اضغط «تحديث».")
            return
        if self.cmb_mode.currentData() != mode:
            self.cmb_mode.blockSignals(True)
            self.cmb_mode.setCurrentIndex(max(0, self.cmb_mode.findData(mode)))
            self.cmb_mode.blockSignals(False)
            self._load_mode_settings()
        dpi, color = self.cmb_dpi.currentData(), self.cmb_color.currentData()
        set_setting("scan_device", name)
        set_setting("scan_mode", mode)
        set_setting(f"scan_dpi_{mode}", str(dpi))
        set_setting(f"scan_color_{mode}", color)
        self._push()
        sel = self._sel_indices()
        self._insert_at = sel[-1] + 1 if (self.chk_after.isChecked() and sel and not rescan_uid) else None
        self._rescan_uid = rescan_uid
        self._scan_mode, self._scan_count, self._stop_requested = mode, 0, False
        self._scan_warned = set()
        self._busy(True)
        self.worker = ScanWorker(self.workdir, name, mode, dpi, color, simulating(), len(self.pages) + 1)
        self.worker.page.connect(self._on_page)
        self.worker.page_issue.connect(self._on_page_issue)
        self.worker.progress.connect(self.lbl_prog.setText)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def _stop_scan(self):
        if self.worker and self.worker.isRunning():
            self._stop_requested = True
            self.worker.request_stop()
            self.b_stop.setEnabled(False)
            self.lbl_prog.setText("جارٍ الإيقاف بعد الصفحة الحالية ...")

    def _on_page(self, path, dpi):
        self._scan_count += 1
        if self._scan_mode == "feeder":
            self.lbl_prog.setText(f"صفحة {self._scan_count}...")
        p = dict(uid=uuid.uuid4().hex, path=path, rot=0, dpi=dpi, saved=None,
                 split_after=False, blank=None, warning="")
        keep = self._sel_uids()
        replace = False
        if self._rescan_uid:
            idx = [i for i, q in enumerate(self.pages) if q["uid"] == self._rescan_uid]
            if idx:
                at = idx[0]
                self.pages[at] = p
                replace = True
            else:
                at = len(self.pages)
                self.pages.append(p)
            self._rescan_uid = None
        else:
            at = len(self.pages)
            if self._insert_at is not None:
                at = self._insert_at
                self._insert_at += 1
            self.pages.insert(at, p)
        self._insert_page_item(at, keep, replace=replace)   # إضافة الصفحة فقط دون إعادة بناء الشبكة
        self.grid.scrollToItem(self.grid.item(at))

    def _on_page_issue(self, path, message):
        """تحذير السحب المزدوج أو الورقة الشاذة: علامة على الصفحة دون إيقاف المسح."""
        for i, p in enumerate(self.pages):
            if p["path"] == path:
                p["warning"] = message
                self._scan_warned.add(p["uid"])
                if i < self.grid.count() and self.grid.item(i).data(Qt.UserRole) == p["uid"]:
                    self._refresh_page_item(i)
                break

    def _on_done(self, n):
        self.worker.wait()
        mode, stopped = self._scan_mode, self._stop_requested
        self._scan_mode = None
        self._busy(False)
        warnings = len(self._scan_warned)
        text = (f"توقف المسح بعد {n} صفحة" if stopped else f"تم مسح {n} صفحة")
        if warnings:
            text += f" · تحذير على {warnings} صفحة"
        self.lbl_prog.setText(text)
        if mode == "feeder":
            self._alert()                # صوت قصير عند انتهاء الدفعة

    def _on_failed(self, msg):
        self.worker.wait()
        self._scan_mode = None
        self._busy(False)
        self.lbl_prog.setText("")
        self._alert(urgent=True)         # تنبيه صوتي عند الانحشار أو الخطأ
        QMessageBox.warning(self, "المسح", msg)

    def _alert(self, urgent=False):
        """نغمة عند انتهاء الدفعة، ونغمة متكررة أوضح عند الانحشار/الخطأ."""
        if not self.chk_sound.isChecked():
            return
        if urgent:
            try:
                import winsound
                winsound.MessageBeep(winsound.MB_ICONHAND)
                winsound.Beep(880, 160)
                winsound.Beep(660, 220)
                return
            except Exception:
                pass
            QApplication.beep()
            QTimer.singleShot(220, QApplication.beep)
            QTimer.singleShot(440, QApplication.beep)
            return
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception:
            QApplication.beep()

    def _rescan(self):
        sel = [p for p in self._sel_pages() if not p["saved"]]
        if len(sel) != 1:
            QMessageBox.information(self, "إعادة المسح", "حدّد صفحة واحدة غير محفوظة لإعادة مسحها.")
            return
        self._start_scan("glass", rescan_uid=sel[0]["uid"])

    # ── الحالة والتراجع ──────────────────────────────────────────────────────
    def _push(self):
        self.undo_stack.append([dict(p) for p in self.pages])
        del self.undo_stack[:-50]

    def _undo(self):
        if not self.undo_stack:
            return
        keep = {p["uid"]: p["saved"] for p in self.pages}      # حالة الحفظ لا تُلغى بالتراجع
        self.pages = self.undo_stack.pop()
        for p in self.pages:
            p["saved"] = keep.get(p["uid"], p["saved"])
        self._rebuild([])

    def _sel_uids(self):
        return [self.grid.item(i).data(Qt.UserRole) for i in range(len(self.pages))
                if self.grid.item(i).isSelected()]

    def _sel_indices(self):
        return [i for i in range(len(self.pages)) if self.grid.item(i).isSelected()]

    def _sel_pages(self):
        return [self.pages[i] for i in self._sel_indices()]

    def _select_unsaved(self):
        for i, p in enumerate(self.pages):
            self.grid.item(i).setSelected(not p["saved"])

    def _select_blank(self):
        """يحدّد الصفحات الفارغة غير المحفوظة لمراجعتها، ثم تُحذف بنقرة واحدة."""
        unsaved = [(i, p) for i, p in enumerate(self.pages) if not p["saved"]]
        if not unsaved:
            QMessageBox.information(self, "الصفحات الفارغة",
                                    "لا توجد صفحات غير محفوظة للفحص.")
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for _i, p in unsaved:
                if p.get("blank") is None:
                    m = analyze_page(p["path"])
                    p["blank"] = bool(m and m["blank"])
                    p["ink"] = m["ink"] if m else 0.0
        finally:
            QApplication.restoreOverrideCursor()
        targets = {i for i, p in unsaved if p.get("blank")}
        if not targets:
            QMessageBox.information(
                self, "الصفحات الفارغة",
                "لم تُعثر على صفحات فارغة في الصفحات غير المحفوظة.")
            return
        self.grid.blockSignals(True)
        try:
            for i in range(len(self.pages)):
                it = self.grid.item(i)
                if it is not None:
                    it.setSelected(i in targets)
            for i in targets:
                self._refresh_page_item(i)
        finally:
            self.grid.blockSignals(False)
        self._on_sel()
        first = min(targets)
        self.grid.scrollToItem(self.grid.item(first))
        self.lbl_prog.setText(
            f"حُدّدت {len(targets)} صفحة فارغة — راجعها ثم اضغط حذف.")

    # ── مجموعات التقسيم ──────────────────────────────────────────────────────
    def _group_ids(self):
        ids, group = [], 0
        for p in self.pages:
            ids.append(group)
            if p.get("split_after"):
                group += 1
        return ids

    def _next_group_indices(self):
        start = next((i for i, p in enumerate(self.pages) if not p["saved"]), None)
        if start is None:
            return []
        out = []
        for i in range(start, len(self.pages)):
            if self.pages[i]["saved"]:
                break
            out.append(i)
            if self.pages[i].get("split_after"):
                break
        return out

    def _select_next_group(self):
        idx = self._next_group_indices()
        for i in range(self.grid.count()):
            self.grid.item(i).setSelected(i in idx)
        if idx:
            self.grid.scrollToItem(self.grid.item(idx[0]))
        return idx

    def _save_next_group(self):
        if not self._select_next_group():
            QMessageBox.information(self, "حفظ المجموعة", "لا توجد صفحات غير موزعة.")
            return
        self._save_selected()

    def _toggle_split(self, index=None):
        if index is None:
            sel = self._sel_indices()
            index = sel[-1] if sel else None
        if index is None or not (0 <= index < len(self.pages)):
            QMessageBox.information(self, "التقسيم", "حدّد صفحة أولًا.")
            return
        p = self.pages[index]
        if p["saved"]:
            return
        self._push()
        p["split_after"] = not p.get("split_after")
        self._rebuild(self._sel_uids())

    def _open_viewer(self, item):
        index = self.grid.row(item)
        if index == len(self.pages):
            self._start_scan("glass")       # النقرة المزدوجة على + تمسح صفحة
        elif 0 <= index < len(self.pages):
            PageViewerDialog(self, self.pages, index).exec_()

    def _page_context_menu(self, pos):
        item = self.grid.itemAt(pos)
        if item is None:
            return
        index = self.grid.row(item)
        if index >= len(self.pages):
            return
        if not self.pages[index]["saved"] and not item.isSelected():
            for i in range(self.grid.count()):
                self.grid.item(i).setSelected(i == index)
        menu = QMenu(self)
        saved = bool(self.pages[index]["saved"])
        actions = [
            ("تدوير يمين", lambda: self._rotate(90)),
            ("تدوير يسار", lambda: self._rotate(270)),
            ("تدوير 180", lambda: self._rotate(180)),
            ("حذف", self._delete),
            ("إعادة مسح", self._rescan),
            ("مسح إدراجًا بعدها", lambda: self._insert_scan_after(index)),
        ]
        for text, fn in actions:
            action = menu.addAction(text)
            action.setEnabled(not saved)
            action.triggered.connect(fn)
        menu.exec_(self.grid.viewport().mapToGlobal(pos))

    def _insert_scan_after(self, index):
        for i in range(self.grid.count()):
            self.grid.item(i).setSelected(i == index)
        self.chk_after.setChecked(True)
        self._start_scan("glass")

    def _set_preview_open(self, open_preview):
        self._preview_open = bool(open_preview)
        self.b_preview.setChecked(self._preview_open)
        self.preview_widget.setVisible(self._preview_open)
        if self._preview_open:
            self._splitter.setSizes([760, 440])
            self._on_sel()
        else:
            self._splitter.setSizes([1200, 0])

    def _update_thumb_tip(self, index):
        index = max(0, min(len(self.THUMB_STEPS) - 1, int(index)))
        name = self.THUMB_STEPS[index][1]
        self.thumb_slider.setToolTip(
            f"حجم المصغّرات: {name} ({index + 1}/3) — أو Ctrl + عجلة الفأرة")

    def _set_thumb_size(self, index):
        index = max(0, min(len(self.THUMB_STEPS) - 1, int(index)))
        width = self.THUMB_STEPS[index][0]
        self.thumb_w = width
        self.thumb_h = int(width * self.TH / self.TW)
        self._update_thumb_tip(index)
        self._icons.clear()
        self.grid.setIconSize(QSize(self.thumb_w, self.thumb_h))
        self.grid.setGridSize(QSize(self.thumb_w + 26, self.thumb_h + 30))
        self._grid_margin = None            # المقاس تغيّر: أعِد حساب التوسيط
        self._rebuild(self._sel_uids())
        self._center_grid()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._center_grid)

    def eventFilter(self, obj, event):
        if obj is self.grid.viewport() and event.type() == QEvent.Resize:
            QTimer.singleShot(0, self._sync_grid_layout)
        if (obj is self.grid.viewport() and event.type() == QEvent.Wheel
                and event.modifiers() & Qt.ControlModifier):
            step = 1 if event.angleDelta().y() > 0 else -1
            self.thumb_slider.setValue(self.thumb_slider.value() + step)
            return True
        return super().eventFilter(obj, event)

    def _sync_grid_layout(self):
        """مزامنة واحدة بعد أي تغيّر في المقاس: الشريط، الأماكن الشاغرة، التوسيط."""
        if not hasattr(self, "grid"):
            return
        self._update_scroll_policy()
        if self.grid.count() != len(self.pages) + self._placeholder_count():
            self._rebuild(self._sel_uids())
        self._center_grid()

    def _rotate(self, deg):
        sel = [p for p in self._sel_pages() if not p["saved"]]
        if not sel:
            return
        keep = self._sel_uids()
        self._push()
        for p in sel:
            p["rot"] = (p["rot"] + deg) % 360
        self._rebuild(keep)

    def _delete(self):
        sel = {p["uid"] for p in self._sel_pages() if not p["saved"]}
        if not sel:
            return
        self._push()
        self.pages = [p for p in self.pages if p["uid"] not in sel]
        self._rebuild([])

    def _shift(self, d):
        idx = self._sel_indices()
        if not idx or any(self.pages[i]["saved"] for i in idx):
            return
        keep = self._sel_uids()
        self._push()
        order = idx if d < 0 else idx[::-1]
        for i in order:
            j = i + d
            if 0 <= j < len(self.pages) and j not in idx:
                self.pages[i], self.pages[j] = self.pages[j], self.pages[i]
                idx = [j if x == i else x for x in idx]
        self._rebuild(keep)

    def _on_moved(self, *_):
        """سحب وإفلات: المصدر الحقيقي للترتيب هو الشبكة بعد الإفلات."""
        order = [self.grid.item(i).data(Qt.UserRole) for i in range(self.grid.count())
                 if self.grid.item(i).data(Qt.UserRole)]
        by = {p["uid"]: p for p in self.pages}
        if set(order) != set(by) or order == [p["uid"] for p in self.pages]:
            return
        self._push()
        self.pages = [by[u] for u in order]
        self._rebuild(self._sel_uids())

    # ── الشبكة والمعاينة ─────────────────────────────────────────────────────
    def _base(self, path):
        if path not in self._thumbs:
            self._thumbs[path] = QImage(path).scaled(self.TW * 3, self.TH * 3, Qt.KeepAspectRatio,
                                                     Qt.SmoothTransformation)
        return self._thumbs[path]

    GROUP_COLORS = ["#EEEDFE", "#E6F4EA", "#FFF1CC", "#FCE8E9",
                    "#E3F2FD", "#F3E8FD", "#E0F2F1", "#FFF3E0"]

    def _icon(self, p, group=0):
        key = (p["uid"], p["rot"], p["saved"], p.get("split_after"), group,
               self.thumb_w, self.thumb_h, bool(p.get("blank")), p.get("warning", ""))
        if key in self._icons:
            return self._icons[key]
        img = self._base(p["path"])
        if p["rot"]:
            img = img.transformed(QTransform().rotate(p["rot"]), Qt.SmoothTransformation)
        img = img.scaled(self.thumb_w, self.thumb_h, Qt.KeepAspectRatio,
                         Qt.SmoothTransformation)
        pm = QPixmap(self.thumb_w, self.thumb_h)
        pm.fill(QColor("#FFFFFF"))
        qp = QPainter(pm)
        qp.drawImage((self.thumb_w - img.width()) // 2,
                     (self.thumb_h - img.height()) // 2, img)
        if p["saved"]:
            qp.fillRect(0, 0, self.thumb_w, self.thumb_h, QColor(255, 255, 255, 150))
            r = QRect(0, self.thumb_h // 2 - 13, self.thumb_w, 26)
            qp.fillRect(r, QColor("#0F6E56"))
            qp.setPen(QColor("#FFFFFF"))
            qp.drawText(r, Qt.AlignCenter, f"✓ {p['saved']}")
        if p.get("blank"):
            r = QRect(0, self.thumb_h - 20, self.thumb_w, 20)
            qp.fillRect(r, QColor(245, 199, 106, 235))
            qp.setPen(QColor("#4A3000"))
            qp.drawText(r, Qt.AlignCenter, "فارغة")
        qp.setPen(QColor("#D3D1C7"))
        qp.drawRect(0, 0, self.thumb_w - 1, self.thumb_h - 1)
        if p.get("warning"):
            qp.fillRect(0, 0, self.thumb_w, 3, QColor("#B45309"))
            qp.fillRect(0, self.thumb_h - 3, self.thumb_w, 3, QColor("#B45309"))
            qp.fillRect(0, 0, 3, self.thumb_h, QColor("#B45309"))
            qp.fillRect(self.thumb_w - 3, 0, 3, self.thumb_h, QColor("#B45309"))
            badge = QRect(self.thumb_w - 24, 5, 18, 18)
            qp.setPen(Qt.NoPen)
            qp.setBrush(QColor("#B45309"))
            qp.drawEllipse(badge)
            qp.setPen(QColor("#FFFFFF"))
            f = QFont(self.grid.font())
            f.setBold(True)
            f.setPointSize(max(9, f.pointSize()))
            qp.setFont(f)
            qp.drawText(badge, Qt.AlignCenter, "!")
        qp.end()
        self._icons[key] = pm
        return pm

    @staticmethod
    def _page_tooltip(p):
        tips = []
        if p.get("warning"):
            tips.append("⚠ " + p["warning"])
        if p.get("blank"):
            tips.append("صفحة فارغة (بيضاء)")
        return "\n".join(tips)

    def _grid_metrics(self):
        """أعمدة/صفوف مستقرة لا تتغيّر عند ظهور شريط التمرير أو اختفائه.

        يُحجز عرض شريط التمرير مرّتين دائمًا (مرة لأنه قد يظهر، ومرة لأن Qt
        يلتفّ إذا كان العرض مساويًا تمامًا لمجموع الأعمدة) حتى لا يؤدّي
        ظهور الشريط واختفاؤه إلى تغيير عدد الأعمدة ثم عدد أماكن + ثم عودته.
        """
        g = self.grid
        cell_w = max(1, g.gridSize().width())
        cell_h = max(1, g.gridSize().height())
        frame = g.frameWidth()
        sb_w = g.verticalScrollBar().sizeHint().width()
        inner_w = max(0, g.width() - 2 * frame)
        inner_h = max(0, g.height() - 2 * frame)
        cols = max(1, (inner_w - 2 * sb_w - 1) // cell_w) if inner_w else 1
        rows = max(1, (inner_h - 1) // cell_h) if inner_h else 1
        return cell_w, cell_h, cols, rows

    def _update_scroll_policy(self):
        """إظهار/إخفاء شريط التمرير مسبقًا حتى لا يظهر ويختفي بالتناوب.

        القرار يعتمد على الأماكن المحسوبة من مقاس الشبكة فقط، وليس على
        وجود الشريط نفسه، لذلك لا توجد حلقة ارتداد بين الاثنين.
        """
        _, _, cols, rows = self._grid_metrics()
        total = len(self.pages) + self._placeholder_count()
        need = total > cols * rows
        policy = Qt.ScrollBarAlwaysOn if need else Qt.ScrollBarAlwaysOff
        if self.grid.verticalScrollBarPolicy() != policy:
            self.grid.setVerticalScrollBarPolicy(policy)

    def _center_grid(self):
        """توسيط صفوف المصغّرات أفقيًا داخل الشبكة بدل الالتصاق بجهة البداية."""
        g = self.grid
        cell_w, _, cols, _ = self._grid_metrics()
        inner = g.width() - 2 * g.frameWidth()
        if inner <= 0:
            return
        block = cols * cell_w
        scroll = g.verticalScrollBar()
        policy = g.verticalScrollBarPolicy()
        if policy == Qt.ScrollBarAlwaysOn:
            scroll_w = scroll.sizeHint().width()
        elif policy == Qt.ScrollBarAlwaysOff:
            scroll_w = 0
        else:
            scroll_w = scroll.sizeHint().width() if scroll.isVisible() else 0
        leftover = inner - block
        # توسيط بصري للكتلة بين الحافة اليمنى وشريط التمرير الأيسر، مع ترك
        # بكسل واحد على الأقل حتى لا يلفّ Qt العمود الأخير إلى سطر جديد.
        margin = max(0, (leftover - scroll_w) // 2)
        margin = min(margin, max(0, leftover - scroll_w - 1))
        if margin == self._grid_margin:
            return
        self._grid_margin = margin
        g.setViewportMargins(0, 0, margin, 0)

    def _make_page_item(self, i, p):
        label_font = QFont(self.grid.font())
        label_font.setPointSize(9)
        it = QListWidgetItem(QIcon(self._icon(p)), self._label(i, p))
        it.setData(Qt.UserRole, p["uid"])
        it.setFont(label_font)
        it.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)  # توسيط الرقم تحت المصغّرة
        tip = self._page_tooltip(p)
        if tip:
            it.setToolTip(tip)
        if p["saved"]:
            it.setFlags(Qt.ItemIsEnabled)           # لا تحديد ولا سحب للمحفوظ
        return it

    def _refresh_page_item(self, i):
        if not (0 <= i < len(self.pages)):
            return
        it = self.grid.item(i)
        p = self.pages[i]
        if it is None or it.data(Qt.UserRole) != p["uid"]:
            return
        it.setIcon(QIcon(self._icon(p)))
        it.setText(self._label(i, p))
        it.setToolTip(self._page_tooltip(p))

    def _label(self, i, p):
        return f"{i + 1}" + (f"  ✓ {p['saved']}" if p["saved"] else "")

    def _empty_icon(self, next_slot=False):
        pm = QPixmap(self.thumb_w, self.thumb_h)
        pm.fill(QColor("#FBFAF7"))
        qp = QPainter(pm)
        qp.setRenderHint(QPainter.Antialiasing)
        pen = qp.pen()
        pen.setColor(QColor("#534AB7" if next_slot else "#D3D1C7"))
        pen.setWidth(2 if next_slot else 1)
        pen.setStyle(Qt.DashLine)
        qp.setPen(pen)
        qp.drawRoundedRect(2, 2, self.thumb_w - 4, self.thumb_h - 4, 6, 6)
        if next_slot:
            pen.setStyle(Qt.SolidLine)
            pen.setWidth(4)
            qp.setPen(pen)
            cx, cy, r = self.thumb_w // 2, self.thumb_h // 2, 18
            qp.drawLine(cx - r, cy, cx + r, cy)
            qp.drawLine(cx, cy - r, cx, cy + r)
        qp.end()
        return pm

    def _placeholder_count(self):
        _, _, cols, rows = self._grid_metrics()
        capacity = cols * rows
        if len(self.pages) < capacity:
            # مجموع الصفحات والأماكن الشاغرة ثابت بقدر المساحة الظاهرة
            return capacity - len(self.pages)
        # بعد امتلاء المساحة الظاهرة: أكمل الصف الحالي فقط لمكان +
        return (cols - (len(self.pages) % cols)) % cols or cols

    def _refresh_placeholders(self):
        """يضبط عدد أماكن + في نهاية الشبكة فقط (دون لمس مصغّرات الصفحات)."""
        desired = self._placeholder_count()
        current = 0
        i = self.grid.count() - 1
        while i >= 0 and self.grid.item(i).data(Qt.UserRole) is None:
            current += 1
            i -= 1
        label_font = QFont(self.grid.font())
        label_font.setPointSize(9)
        while current > desired:                       # إزالة الفائض من النهاية
            self.grid.takeItem(self.grid.count() - 1)
            current -= 1
        while current < desired:                       # إضافة الناقص فقط
            it = QListWidgetItem(QIcon(self._empty_icon(current == 0)), "")
            it.setData(Qt.UserRole, None)
            it.setFont(label_font)
            it.setFlags(Qt.ItemIsEnabled)               # مكان شاغر: لا تحديد ولا سحب
            self.grid.addItem(it)
            current += 1
        self._update_scroll_policy()

    def _insert_page_item(self, at, keep=(), replace=False):
        """إدراج صفحة واحدة في الشبكة دون إعادة بناء كل المصغّرات."""
        self.grid.blockSignals(True)
        try:
            if replace and at < self.grid.count():
                self.grid.takeItem(at)
            it = self._make_page_item(at, self.pages[at])
            self.grid.insertItem(at, it)
            self._relabel()
            self._refresh_placeholders()
            keep = set(keep)
            for i in range(len(self.pages)):
                item = self.grid.item(i)
                if item is not None:
                    item.setSelected(item.data(Qt.UserRole) in keep)
        finally:
            self.grid.blockSignals(False)
        self._update_counter()
        self._on_sel()

    def _rebuild(self, select=()):
        self.grid.blockSignals(True)
        self.grid.clear()
        for i, p in enumerate(self.pages):
            it = self._make_page_item(i, p)
            self.grid.addItem(it)
            if p["uid"] in select:
                it.setSelected(True)
        self._refresh_placeholders()
        self.grid.blockSignals(False)
        self._update_counter()
        self._on_sel()

    def _relabel(self):
        for i, p in enumerate(self.pages):
            self.grid.item(i).setText(self._label(i, p))

    def _update_counter(self):
        total = len(self.pages)
        saved = sum(1 for p in self.pages if p["saved"])
        unsaved = total - saved
        if total and unsaved == 0:
            badge = ('<span style="background:#C8E6C9;color:#1B5E20;'
                     f'padding:2px 8px;">غير موزعة 0</span>')
        elif unsaved:
            badge = ('<span style="background:#FFF1CC;color:#7A4D00;'
                     f'padding:2px 8px;">غير موزعة {unsaved}</span>')
        else:
            badge = "غير موزعة 0"
        self.lbl_count.setText(
            f"محفوظ {saved} من {total} صفحة · {badge}"
            f" · مراسلات محفوظة {len(self.saves)}")
        self.b_undo_save.setVisible(bool(self.saves))
        self.b_undo_save.setEnabled(bool(self.saves))

    def _on_sel(self):
        sel = self._sel_pages()
        self._show(sel[-1] if sel else None)

    def _show(self, p):
        if not p:
            self._pix = self._pix_path = None
            self.lbl_prev.setPixmap(QPixmap())
            self.lbl_prev.setText("معاينة الصفحة المحددة")
            self.lbl_prev.adjustSize()
            return
        if self._pix_path != p["path"]:
            self._pix, self._pix_path = QPixmap(p["path"]), p["path"]
        self._cur_rot = p["rot"]
        self._render()

    def _render(self):
        if not self._pix:
            return
        pm = self._pix.transformed(QTransform().rotate(self._cur_rot), Qt.SmoothTransformation) \
            if self._cur_rot else self._pix
        viewport = self.scroll.viewport().size()
        if self.zoom is None:                    # ملاءمة: الصفحة كاملة دون تمرير
            self.scroll.setWidgetResizable(True)
            self.lbl_prev.setPixmap(pm.scaled(
                max(50, viewport.width() - 6), max(50, viewport.height() - 6),
                Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.scroll.setWidgetResizable(False)
            w = max(120, int((viewport.width() - 6) * self.zoom))
            self.lbl_prev.setPixmap(pm.scaledToWidth(w, Qt.SmoothTransformation))
            self.lbl_prev.adjustSize()

    def _zoom_step(self, factor):
        current = 1.0 if self.zoom is None else self.zoom
        self._set_zoom(current * factor)

    def _set_zoom(self, z):
        self.zoom = None if z is None else min(5.0, max(0.3, z))
        self._render()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "grid") and self.grid.count() != len(self.pages) + self._placeholder_count():
            self._rebuild(self._sel_uids())
        if getattr(self, "_pix", None) and getattr(self, "_preview_open", False):
            self._render()

    # ── الحفظ كمراسلة ────────────────────────────────────────────────────────
    def _save_selected(self):
        sel = [p for p in self._sel_pages() if not p["saved"]]
        if not sel:
            QMessageBox.information(self, "حفظ", "حدّد الصفحات أولًا (Ctrl أو Shift لتحديد عدة صفحات).")
            return
        spec = [(p["path"], p["rot"], p["dpi"]) for p in sel]
        target = self.append_mail or self.replace_mail

        if target:
            mid = target["id"]
            m = get_mail(mid)
            if not m:
                QMessageBox.warning(self, "تعذّر الحفظ", "المراسلة المطلوبة غير موجودة.")
                return
            path = full_path(m["rel_path"])
            old_pages = m["pages"]
            backup_path = ""
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                if self.append_mail:
                    if not os.path.exists(path):
                        raise FileNotFoundError("ملف المراسلة مفقود، فلا يمكن إضافة صفحات إليه.")
                    append_pages_to_pdf(path, spec)
                    new_pages = old_pages + len(sel)
                    action = "append"
                else:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    if os.path.exists(path):
                        backup_path = os.path.join(
                            self.workdir, f"replaced_{mid}_{uuid.uuid4().hex}.pdf")
                        shutil.copy2(path, backup_path)
                    tmp_path = os.path.join(
                        os.path.dirname(path), f".rescan_{uuid.uuid4().hex}.pdf")
                    try:
                        make_pdf_writer(spec, m["received_date"])(
                            tmp_path, m["seq"], m["year"])
                        os.replace(tmp_path, path)
                    finally:
                        if os.path.exists(tmp_path):
                            os.remove(tmp_path)
                    new_pages = len(sel)
                    action = "replace"
                try:
                    with db() as c:
                        c.execute("UPDATE mail SET pages=? WHERE id=?",
                                  (new_pages, mid))
                except Exception:
                    if action == "append":
                        truncate_pdf(path, old_pages)
                    elif backup_path and os.path.exists(backup_path):
                        shutil.copy2(backup_path, path)
                    raise
            except Exception as e:
                QApplication.restoreOverrideCursor()
                QMessageBox.critical(self, "تعذّر الحفظ", f"لم تُحفظ الصفحات:\n{e}")
                return
            QApplication.restoreOverrideCursor()
            tag = f"{m['seq']}/{m['year']}"
            for p in sel:
                p["saved"] = tag
                p["split_after"] = False
            self.saves.append((action, mid, [p["uid"] for p in sel],
                               old_pages, backup_path))
            self.undo_stack.clear()
            self._rebuild([])
            self.lbl_prog.setText(
                f"تمت إضافة الصفحات إلى المراسلة {tag}" if action == "append"
                else f"تمت إعادة مسح المراسلة {tag}")
            self.mail_saved.emit(mid)
            return

        preview = None
        if sel:
            img = self._base(sel[0]["path"])
            if sel[0]["rot"]:
                img = img.transformed(QTransform().rotate(sel[0]["rot"]),
                                      Qt.SmoothTransformation)
            preview = QPixmap.fromImage(img)
        d = MailDialog(self, scan_pages=len(sel), prefill=self.prefill,
                       thumbs=[self._icon(p) for p in sel],
                       ocr_source=sel[0]["path"] if sel else None,
                       preview=preview)
        if d.exec_() != QDialog.Accepted:
            return
        order = d.thumb_order()
        if len(order) == len(sel) and set(order) == set(range(len(sel))):
            sel = [sel[i] for i in order]
            spec = [(p["path"], p["rot"], p["dpi"]) for p in sel]
        v = d.values()
        writer = make_pdf_writer(spec, v["received_date"])
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            mid = create_mail(v, len(sel), writer=writer)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "تعذّر الحفظ", f"لم تُحفظ المراسلة:\n{e}")
            return
        QApplication.restoreOverrideCursor()
        m = get_mail(mid)
        tag = f"{m['seq']}/{m['year']}"
        for p in sel:
            p["saved"] = tag
            p["split_after"] = False
        self.saves.append(("new", mid, [p["uid"] for p in sel], 0, ""))
        self.undo_stack.clear()      # لا يلغي Ctrl+Z صفحات محفوظة من الشبكة
        self.prefill = dict(sender_id=v["sender_id"], sender_ids=v.get("sender_ids"),
                                received_date=v["received_date"], dept_id=v["dept_id"])
        self._rebuild([])
        for i, p in enumerate(self.pages):
            if not p["saved"]:
                self.grid.item(i).setSelected(True)
                self.grid.scrollToItem(self.grid.item(i))
                break
        self.lbl_prog.setText(f"تم حفظ المراسلة {tag}")
        self.mail_saved.emit(mid)

    def _undo_last_save(self):
        if not self.saves:
            return
        action, mid, uids, old_pages, backup_path = self.saves[-1]
        m = get_mail(mid)
        if not m:
            return
        messages = {
            "new": (f"سيُحذف ملف وسجل المراسلة {m['seq']}/{m['year']} وتعود صفحاتها إلى الشبكة.\n"
                    "رقمها لن يُعاد استخدامه. هل تتابع؟"),
            "append": "ستُحذف الصفحات المضافة من نهاية PDF وتعود إلى الشبكة. هل تتابع؟",
            "replace": "سيُستعاد ملف PDF السابق وتعود الصفحات الجديدة إلى الشبكة. هل تتابع؟",
        }
        if QMessageBox.question(
                self, "تراجع عن الحفظ", messages[action],
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        path = full_path(m["rel_path"])
        try:
            if action == "new":
                if os.path.exists(path):
                    os.remove(path)
                with db() as c:
                    c.execute("DELETE FROM mail WHERE id=?", (mid,))
            elif action == "append":
                truncate_pdf(path, old_pages)
                with db() as c:
                    c.execute("UPDATE mail SET pages=? WHERE id=?", (old_pages, mid))
            else:
                if backup_path and os.path.exists(backup_path):
                    shutil.copy2(backup_path, path)
                elif os.path.exists(path):
                    os.remove(path)
                with db() as c:
                    c.execute("UPDATE mail SET pages=? WHERE id=?", (old_pages, mid))
        except Exception as e:
            QMessageBox.warning(self, "تعذّر التراجع", str(e))
            return
        self.saves.pop()
        self.undo_stack.clear()
        for p in self.pages:
            if p["uid"] in uids:
                p["saved"] = None
        self._rebuild(uids)
        self.mail_saved.emit(0 if action == "new" else mid)

    # ── الإغلاق الآمن ────────────────────────────────────────────────────────
    def _can_close(self):
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "المسح جارٍ", "انتظر انتهاء المسح ثم أغلق النافذة.")
            return False
        n = sum(1 for p in self.pages if not p["saved"])
        if n and QMessageBox.question(
                self, "صفحات غير محفوظة",
                f"توجد {n} صفحة غير محفوظة وستضيع عند الإغلاق.\nهل تريد الإغلاق؟",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return False
        shutil.rmtree(self.workdir, ignore_errors=True)
        return True

    def reject(self):
        if self._can_close():
            super().reject()

    def closeEvent(self, e):
        if self._can_close():
            e.accept()
        else:
            e.ignore()

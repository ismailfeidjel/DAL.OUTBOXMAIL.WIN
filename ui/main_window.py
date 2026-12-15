"""
النافذة الرئيسية للبرنامج.
"""

import base64
import csv
import json
import os
import shutil
import tempfile
from datetime import date, datetime, timedelta

from PyQt5.QtCore import QEvent, QSize, QThread, QTimer, Qt, pyqtSignal
from PyQt5.QtGui import (
    QBrush, QColor, QFont, QIcon, QImage, QKeySequence, QPainter, QPixmap
)
from PyQt5.QtWidgets import (
    QAbstractItemView, QAbstractSpinBox, QApplication, QButtonGroup, QComboBox,
    QDialog,
    QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPushButton,
    QPlainTextEdit, QScrollArea, QShortcut, QSizePolicy, QStackedWidget, QTabBar,
    QTabWidget, QTableWidget, QTableWidgetItem, QTextEdit, QToolButton,
    QVBoxLayout, QWidget
)

from deps import FITZ_OK, PIL_OK, Image, fitz
import paths
from assets import LOGO_B64
from config import (
    APP_NAME, CATEGORIES, IMP_COLORS, INTERNAL_PDF_READER, MISSING_COL,
    MONTHS_AR, NEED_BG, PLURAL,
    REPLY, REPLY_COLORS
)
from database import db, get_setting, set_setting
from paths import archive_disk_info, format_bytes, full_path, open_path, unique_rel
from pdf_tools import IMPORT_EXTENSIONS, import_file_info, make_import_writer
from repository import (
    create_mail, current_year_counts, due_reply_reminders, get_mail,
    pending_ocr, purge_expired_trash, query_mails, restore_mail,
    set_ocr_result, trash_mail, update_mail
)
from ocr import ocr_available, ocr_file
from security import check_password, set_password
from ui.dialogs import DailyWelcomeDialog, MailDialog
from ui.icons import make_app_icon, make_nav_icon
from ui.pages import DeptsPage, SendersPage, SettingsPage, StatsPage, TrashPage
from ui.pdf_reader import PdfReaderDialog, print_pdf_file
from ui.scan_dialog import ScanDialog
from ui.styles import STYLE
from ui.widgets import (
    ExcelFilterHeader, HeaderFilterPopup, SearchHighlightDelegate, sel_id,
    show_toast
)


class _OcrQueueWorker(QThread):
    """يعالج المراسلات بلا نص OCR في الخلفية ويخزن النص للبحث."""
    finished_count = pyqtSignal(int)

    def run(self):
        done = 0
        for row in pending_ocr():
            if getattr(self, "_stop", False):
                break
            path = full_path(row["rel_path"])
            if not os.path.exists(path):
                set_ocr_result(row["id"], "", "missing")
                continue
            try:
                set_ocr_result(row["id"], ocr_file(path), "done")
                done += 1
            except Exception:
                set_ocr_result(row["id"], "", "failed")
        self.finished_count.emit(done)


class MainWindow(QMainWindow):
    COLS = ["الرقم", "تاريخ الإصدار", "مرجع المراسلة", "المرسل إليه",
            "الموضوع", "تاريخ المرجع", "الرد", "الملاحظة"]
    SENDER_COL = 3
    REPLY_COL = 6
    NOTE_COL = 7
    COLUMN_WIDTHS = [56, 108, 112, 178, 350, 108, 178, 260]
    # نقطة صغيرة بجانب الموضوع للاستعجال والسرية فقط (العادي بلا علامة)
    IMPORTANCE_DOTS = {"مستعجل": "#D64545", "سري": "#2C2C2A"}

    def __init__(self, last_backup=""):
        super().__init__()
        self.cat = None
        self.child_sender_id = None
        self.sender_filter_ids = set()
        self.reply_filter_statuses = set()
        self.current_id = None
        self.unlock_until = None
        self._building = False
        self._building_child = False
        self._deleted_stack = []
        self._pending_note = None      # (mail_id, text) يحفظ عند الانتقال لصف آخر
        self._year_filter_ready = False
        self._fitting_columns = False
        self._side_panel_open = True
        self._importance_icons = {}
        self._separator_rows = set()
        self._highlight_delegate = SearchHighlightDelegate(self)
        self._toast = None
        self._disk_info = None
        self._restoring_columns = False
        self._pdf_readers = set()
        self.setAcceptDrops(not paths.READ_ONLY)
        self.setWindowTitle(f"البريد الصادر — {APP_NAME}")
        self.setWindowIcon(make_app_icon())
        self.setMinimumSize(1050, 650)
        screen = QApplication.primaryScreen()
        if screen:
            available = screen.availableGeometry()
            width = min(1560, int(available.width() * 0.94))
            height = min(950, int(available.height() * 0.92))
            self.resize(width, height)
            self.move(available.x() + (available.width() - width) // 2,
                      available.y() + (available.height() - height) // 2)
        else:
            self.resize(1380, 780)
        self.setStyleSheet(STYLE)
        self._build_ui()
        self.senders_page.changed.connect(self._after_lookup_change)
        self.depts_page.changed.connect(self._after_lookup_change)
        self.trash_page.changed.connect(self._after_lookup_change)
        if not paths.READ_ONLY:
            purge_expired_trash()
        self.status = self.statusBar()
        self._set_backup_msg(last_backup)
        self._reload_filters()
        self._rebuild_tabs()
        self._load_table()
        self._refresh_disk_warning()
        if QApplication.platformName() != "offscreen":
            QTimer.singleShot(350, self._show_daily_welcome)
            QTimer.singleShot(900, self._offer_migration_first_run)

    def _open_migration(self):
        """معالج ترحيل برنامج البريد الصادر القديم (إضافة، بنفس أسلوب النوافذ)."""
        if paths.READ_ONLY:
            QMessageBox.information(
                self, "اطلاع فقط",
                "الترحيل غير متاح في وضع الاطلاع فقط؛ نفّذه من الجهاز الرئيسي.")
            return
        from ui.migration_dialog import MigrationDialog
        dialog = MigrationDialog(self)
        dialog.migrated.connect(lambda: self._refresh_all(None))
        dialog.exec_()

    def _offer_migration_first_run(self):
        """عرض الترحيل مرة واحدة عند أول تشغيل وقاعدة البيانات فارغة."""
        if paths.READ_ONLY or get_setting("migration_offered"):
            return
        try:
            with db() as c:
                count = c.execute("SELECT COUNT(*) AS n FROM mail").fetchone()["n"]
        except Exception:
            return
        if count:
            return
        set_setting("migration_offered", "1")
        if QMessageBox.question(
                self, "ترحيل من البرنامج القديم",
                "قاعدة البيانات فارغة. هل لديك بيانات في برنامج البريد الصادر "
                "القديم (outgoing_mail.db وملفاته) تريد ترحيلها إلى هنا؟\n\n"
                "الترحيل يعرض معاينة أولًا وينسخ فقط، ولا يمسّ القديم.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes) == QMessageBox.Yes:
            self._open_migration()

    def _export_csv(self):
        """تصدير المراسلات المعروضة حاليًا (حسب السنة والفلاتر والبحث)."""
        rows = getattr(self, "_current_rows", [])
        year = self.cmb_year.currentData() if hasattr(self, "cmb_year") else ""
        default_name = f"البريد_الصادر_{year or 'الكل'}.csv"
        path, _filter = QFileDialog.getSaveFileName(
            self, "تصدير CSV", default_name, "CSV (*.csv)")
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        headers = ["الرقم", "السنة", "تاريخ الإصدار", "المرسل إليه", "التصنيف",
                   "الموضوع", "نوع المراسلة", "المصلحة المعنية", "الأهمية",
                   "حالة الإرسال", "طريقة الإرسال", "تاريخ الإرسال",
                   "عدد المرفقات", "مرجع المراسلة", "تاريخ المرجع",
                   "حالة الرد", "آخر أجل للرد", "رقم الرد", "تاريخ الرد",
                   "عدد الصفحات", "تاريخ المسح", "الملاحظة", "مسار الملف"]
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(headers)
                for m in rows:
                    def _v(key, default=""):
                        try:
                            value = m[key]
                        except (IndexError, KeyError):
                            return default
                        return default if value is None else value
                    writer.writerow([
                        m["seq"], m["year"], m["received_date"], m["sender"],
                        m["cat"], m["subject"], _v("doc_type", "رسالة"),
                        m["dept"] or "", m["importance"],
                        _v("dispatch_status", "لم تُرسل بعد"),
                        _v("dispatch_method"), _v("dispatch_date"),
                        int(_v("attachments_count", 0) or 0),
                        m["ref_no"], m["ref_date"], REPLY[m["reply_status"]],
                        m["due_date"], m["reply_no"], m["reply_date"],
                        m["pages"], m["scan_date"], m["notes"], m["rel_path"]])
        except OSError as exc:
            QMessageBox.warning(self, "تعذّر التصدير", str(exc))
            return
        self.show_toast(f"تم تصدير {len(rows)} مراسلة إلى CSV.")

    def _show_daily_welcome(self):
        """نافذة ترحيب وتذكير تظهر عند أول فتح للبرنامج في اليوم فقط."""
        today = date.today().isoformat()
        if get_setting("last_daily_welcome_date") == today:
            return False
        set_setting("last_daily_welcome_date", today)
        dialog = DailyWelcomeDialog(self, due_reply_reminders(days=7))
        dialog.open_requested.connect(self._open_reminder_mail)
        dialog.exec_()
        return True

    def _open_reminder_mail(self, mail_id):
        """يُظهر المراسلة المختارة من التذكير ثم يفتح ملفها."""
        m = get_mail(mail_id)
        if not m:
            return
        self.cat = None
        self.child_sender_id = None
        self.sender_filter_ids = set()
        self.reply_filter_statuses = set()
        self._nav_current = "cat:"
        if "cat:" in self.nav_buttons:
            self.nav_buttons["cat:"].setChecked(True)
        self.stack.setCurrentIndex(0)
        self._set_side_panel_open(self._side_panel_open)
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._highlight_delegate.set_query("")
        self._reload_filters()
        self.cmb_year.blockSignals(True)
        self.cmb_year.setCurrentIndex(max(0, self.cmb_year.findData(m["year"])))
        self.cmb_year.blockSignals(False)
        self.cmb_month.blockSignals(True)
        self.cmb_month.setCurrentIndex(0)
        self.cmb_month.blockSignals(False)
        self._rebuild_child_tabs()
        self._update_header_filter_state()
        self._refresh_all(mail_id)
        self.current_id = mail_id
        self._open_pdf()

    # ── بناء الواجهة ─────────────────────────────────────────────────────────
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        bar = QFrame()
        bar.setObjectName("bar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(20, 12, 20, 12)
        col = QVBoxLayout()
        t = QLabel("البريد الصادر")
        t.setObjectName("title")
        s = QLabel("أرشفة ومسح المراسلات")
        s.setObjectName("sub")
        col.addWidget(t)
        col.addWidget(s)
        self.lbl_logo = QLabel()
        logo_pix = QPixmap()
        logo_pix.loadFromData(base64.b64decode(LOGO_B64))
        self.lbl_logo.setPixmap(logo_pix.scaledToHeight(
            52, Qt.SmoothTransformation))
        self.lbl_logo.setToolTip("بوسعادة")
        h.addWidget(self.lbl_logo)
        h.addLayout(col, 1)
        self.b_side_panel = QPushButton()
        self.b_side_panel.setIcon(make_nav_icon("panel"))
        self.b_side_panel.setIconSize(QSize(22, 22))
        self.b_side_panel.setObjectName("iconBtn")
        self.b_side_panel.setFixedSize(32, 32)
        self.b_side_panel.setCheckable(True)
        self.b_side_panel.setChecked(True)
        self.b_side_panel.setToolTip("إغلاق اللوحة الجانبية")
        self.b_side_panel.clicked.connect(
            lambda checked: self._set_side_panel_open(checked))
        h.addWidget(self.b_side_panel)
        self.search = QLineEdit()
        self.search.setPlaceholderText("بحث برقم الصادر أو الموضوع أو المرسل إليه")
        self.search.setFixedWidth(300)
        self.search.textChanged.connect(self._search_changed)
        h.addWidget(self.search)
        b_export = self.b_export = QPushButton("تصدير CSV")
        b_export.setIcon(make_nav_icon("save"))
        b_export.setIconSize(QSize(20, 20))
        b_export.setToolTip("تصدير المراسلات المعروضة حاليًا إلى ملف CSV يفتح في Excel")
        b_export.clicked.connect(self._export_csv)
        h.addWidget(b_export)
        b_import = self.b_import = QPushButton("استيراد PDF/صور")
        b_import.setIcon(make_nav_icon("folder"))
        b_import.setIconSize(QSize(20, 20))
        b_import.setToolTip(
            "استيراد ملف جاهز، أو اسحبه وأفلته، أو الصقه بـ Ctrl+V")
        b_import.clicked.connect(self._choose_import_files)
        h.addWidget(b_import)
        b_scan = self.b_scan = QPushButton("مسح جديد")
        b_scan.setIcon(make_nav_icon("scan"))
        b_scan.setIconSize(QSize(20, 20))
        b_scan.setObjectName("primary")
        b_scan.clicked.connect(self._scan_placeholder)
        h.addWidget(b_scan)
        root.addWidget(bar)

        # جسم البرنامج: المحتوى الرئيسي واللوحة الجانبية الممتدة حتى الحافة
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        root.addLayout(body, 1)
        main_col_widget = QWidget()
        main_col = QVBoxLayout(main_col_widget)
        main_col.setContentsMargins(0, 0, 0, 0)
        main_col.setSpacing(0)
        body.addWidget(main_col_widget, 1)
        self._body_layout = body

        # تنقل رئيسي: تصنيفات بأيقونة رسالة، وصفحات بأيقونة وتحتها نص
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons = {}
        tb = QFrame()
        tb.setObjectName("bar")
        tl = QHBoxLayout(tb)
        tl.setContentsMargins(8, 4, 8, 4)
        tl.setSpacing(2)

        def nav_button(data, text, icon_kind, page=False, color=None):
            b = QToolButton()
            b.setObjectName("navPage" if page else "navCategory")
            b.setText(text)
            b.setToolTip(text)
            b.setIcon(make_nav_icon(icon_kind, color))
            b.setIconSize(QSize(21, 21) if page else QSize(14, 14))
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon if page
                                 else Qt.ToolButtonTextBesideIcon)
            # لا تسمح للشريط بضغط أسماء التصنيفات وحذف آخرها بـ(...)
            b.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            if page:
                b.setFixedWidth(68)
            b.setCheckable(True)
            b.clicked.connect(lambda _checked=False, d=data: self._on_nav(d))
            self.nav_group.addButton(b)
            self.nav_buttons[data] = b
            tl.addWidget(b)
            return b

        nav_button("cat:", "الكل", "mail")
        cat_colors = ["#534AB7", "#0891B2", "#15803D", "#2563EB",
                      "#D97706", "#0F766E", "#64748B"]
        for cat, color in zip(CATEGORIES, cat_colors):
            nav_button(f"cat:{cat}", cat, "mail", color=color)
        tl.addStretch()
        nav_button("page:1", "إدارة المرسل إليهم", "senders", page=True)
        # النص أطول من «إدارة الجهات» في الوارد، فيُوسَّع هذا الزر وحده حتى لا يُقصّ
        self.nav_buttons["page:1"].setFixedWidth(96)
        nav_button("page:2", "إدارة المصالح", "depts", page=True)
        nav_button("page:3", "الإحصائيات", "stats", page=True)
        nav_button("page:4", "الإعدادات", "settings", page=True)
        nav_button("page:5", "المحذوفات", "delete", page=True)
        if paths.READ_ONLY:
            self.b_import.hide()
            self.b_scan.hide()
            for key in ("page:1", "page:2", "page:4", "page:5"):
                self.nav_buttons[key].hide()
            self.setWindowTitle(self.windowTitle() + " — اطلاع فقط")
        self._nav_current = "cat:"
        main_col.addWidget(tb)

        # تبويبات فرعية: جهات الصنف المحدد
        self.child_tabbar = QTabBar()
        self.child_tabbar.setObjectName("childTabs")
        self.child_tabbar.setExpanding(False)
        self.child_tabbar.setDrawBase(False)
        self.child_tabbar.setUsesScrollButtons(True)
        self.child_tabbar.currentChanged.connect(self._on_child_tab)
        self.child_bar = QFrame()
        self.child_bar.setObjectName("childbar")
        cl = QHBoxLayout(self.child_bar)
        cl.setContentsMargins(16, 2, 16, 2)
        cl.addWidget(self.child_tabbar)
        cl.addStretch()
        self.child_bar.hide()
        main_col.addWidget(self.child_bar)

        self.stack = QStackedWidget()
        main_col.addWidget(self.stack, 1)

        # الصفحة 0: المراسلات
        page = QWidget()
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 12, 20, 12)
        pl.setSpacing(8)
        fl = QHBoxLayout()
        fl.setContentsMargins(12, 0, 0, 0)
        self.cmb_year, self.cmb_month = QComboBox(), QComboBox()
        self.cmb_year.setFixedWidth(105)
        self.cmb_month.setFixedWidth(115)
        for lbl, w in [("السنة", self.cmb_year), ("الشهر", self.cmb_month)]:
            fl.addWidget(QLabel(lbl + ":"))
            fl.addWidget(w)
        self.b_columns = QPushButton("الأعمدة")
        self.b_columns.setToolTip("إظهار الأعمدة وإخفاؤها؛ اسحب رأس العمود لتغيير ترتيبه")
        self.b_columns.clicked.connect(
            lambda: self._open_columns_menu(
                self.b_columns.mapToGlobal(self.b_columns.rect().bottomLeft())))
        fl.addWidget(self.b_columns)
        fl.addStretch()
        self.lbl_info = QLabel()
        self.lbl_info.setObjectName("sub")
        fl.addWidget(self.lbl_info)
        pl.addLayout(fl)
        self.lbl_disk_warning = QLabel()
        self.lbl_disk_warning.setObjectName("diskWarning")
        self.lbl_disk_warning.setWordWrap(True)
        self.lbl_disk_warning.hide()
        pl.addWidget(self.lbl_disk_warning)
        self.cmb_month.addItem("الكل", None)
        for i, m in enumerate(MONTHS_AR):
            self.cmb_month.addItem(m, i + 1)
        for w in (self.cmb_year, self.cmb_month):
            w.currentIndexChanged.connect(self._load_table)

        self.table = QTableWidget()
        self.table.setObjectName("mailGrid")
        self.table.setLayoutDirection(Qt.RightToLeft)
        self.table.setColumnCount(len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        # تحرير الملاحظة مباشرة من الجدول
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked
                                   | QAbstractItemView.EditKeyPressed
                                   | QAbstractItemView.SelectedClicked)
        self.table.setWordWrap(True)
        self.table.setAlternatingRowColors(True)      # صفوف مخططة لسهولة التتبع
        self.table.setIconSize(QSize(12, 12))
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setSortingEnabled(False)   # ترتيب يدوي للتواريخ فقط
        self.table.setAcceptDrops(True)
        self.table.viewport().setAcceptDrops(True)
        self.table.setDragDropMode(QAbstractItemView.NoDragDrop)
        for column in (self.SENDER_COL, 4, self.NOTE_COL):
            self.table.setItemDelegateForColumn(column, self._highlight_delegate)
        self.table.viewport().installEventFilter(self)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setMinimumSectionSize(38)
        self.table.verticalHeader().setMaximumSectionSize(150)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        hh = ExcelFilterHeader(self.table)
        hh.filter_columns = {self.SENDER_COL, self.REPLY_COL}
        hh.centered_columns = {0, self.SENDER_COL, self.REPLY_COL}
        hh.sortable_columns = {1, 5}
        hh.filter_clicked.connect(self._open_header_filter)
        hh.clear_sort_requested.connect(self._clear_sort)
        hh.clear_filter_requested.connect(self._clear_column_filter)
        hh.columns_menu_requested.connect(self._open_columns_menu)
        hh.sectionClicked.connect(self._header_section_clicked)
        hh.sectionResized.connect(self._column_resized)
        hh.sectionMoved.connect(self._column_moved)
        self.table.setHorizontalHeader(hh)
        hh.setSectionResizeMode(QHeaderView.Interactive)  # المستخدم يعدل العرض
        hh.setSectionsMovable(True)       # سحب رأس العمود لتغيير ترتيبه
        hh.setSortIndicatorShown(True)
        hh.setSortIndicator(-1, Qt.DescendingOrder)
        self._fitting_columns = True
        try:
            for c, w in enumerate(self.COLUMN_WIDTHS):
                self.table.setColumnWidth(c, w)
        finally:
            self._fitting_columns = False
        self._restore_column_preferences()
        self._fit_grid_columns()
        self.table.itemSelectionChanged.connect(self._on_select)
        self.table.itemChanged.connect(self._note_item_changed)
        self.table.currentCellChanged.connect(self._current_cell_changed)
        self.table.doubleClicked.connect(
            lambda index: None if index.column() == self.NOTE_COL else self._open_pdf())
        QShortcut(QKeySequence.Delete, self.table, activated=self._delete_current,
                  context=Qt.WidgetShortcut)
        # رسالة تظهر وسط الشبكة عندما لا توجد نتائج
        self.lbl_empty = QLabel(
            "لا توجد مراسلات مطابقة\nجرّب تغيير السنة أو الشهر أو كلمة البحث",
            self.table.viewport())
        self.lbl_empty.setObjectName("gridEmpty")
        self.lbl_empty.setAlignment(Qt.AlignCenter)
        self.lbl_empty.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.lbl_empty.hide()
        self.lbl_drop_hint = QLabel(
            "أفلت PDF أو الصور هنا\nلإنشاء مراسلة دون مسح", self.table.viewport())
        self.lbl_drop_hint.setObjectName("dropHint")
        self.lbl_drop_hint.setAlignment(Qt.AlignCenter)
        self.lbl_drop_hint.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.lbl_drop_hint.hide()
        pl.addWidget(self.table, 1)
        self.stack.addWidget(page)

        # لوحة جانبية ممتدة من الشريط العلوي حتى حافة البرنامج السفلية واليسرى
        panel = QFrame()
        panel.setObjectName("sidePanel")
        panel.setLayoutDirection(Qt.RightToLeft)
        panel.setFixedWidth(340)
        self.side_panel = panel
        dl = QVBoxLayout(panel)
        dl.setContentsMargins(12, 12, 12, 12)
        dl.setSpacing(8)

        # شارتا الاستعجال وحالة الرد والأيقونات في صف واحد
        title_row = QHBoxLayout()
        title_row.setSpacing(6)
        self.d_importance = QLabel("—")
        self.d_importance.setAlignment(Qt.AlignCenter)
        self.d_importance.setWordWrap(True)
        self.d_importance.setFixedHeight(28)
        self.d_importance.setMinimumWidth(68)
        self.d_importance.setMaximumWidth(78)
        self.d_importance.setToolTip("درجة الاستعجال")
        title_row.addWidget(self.d_importance)
        self.d_reply_status = QLabel("—")
        self.d_reply_status.setAlignment(Qt.AlignCenter)
        self.d_reply_status.setWordWrap(True)
        self.d_reply_status.setFixedHeight(28)
        self.d_reply_status.setMinimumWidth(82)
        self.d_reply_status.setMaximumWidth(104)
        self.d_reply_status.setToolTip("حالة الرد")
        title_row.addWidget(self.d_reply_status)
        title_row.addStretch()
        self.b_open = QPushButton()
        self.b_open.setIcon(make_nav_icon("open"))
        self.b_open.setIconSize(QSize(20, 20))
        self.b_open.setObjectName("iconBtn")
        self.b_open.setToolTip("فتح PDF")
        self.b_open.clicked.connect(self._open_pdf)
        self.b_edit = QPushButton()
        self.b_edit.setIcon(make_nav_icon("edit"))
        self.b_edit.setIconSize(QSize(20, 20))
        self.b_edit.setObjectName("iconBtn")
        self.b_edit.setToolTip("تعديل")
        self.b_edit.clicked.connect(self._edit_current)
        self.b_del = QPushButton()
        self.b_del.setIcon(make_nav_icon("delete"))
        self.b_del.setIconSize(QSize(20, 20))
        self.b_del.setObjectName("iconDanger")
        self.b_del.setToolTip("حذف")
        self.b_del.clicked.connect(self._delete_current)
        if paths.READ_ONLY:
            self.b_edit.hide()
            self.b_del.hide()
        for b in (self.b_open, self.b_edit, self.b_del):
            b.setFixedSize(28, 28)
            title_row.addWidget(b)
        b_close_panel = QPushButton()
        b_close_panel.setIcon(make_nav_icon("close"))
        b_close_panel.setIconSize(QSize(20, 20))
        b_close_panel.setObjectName("iconBtn")
        b_close_panel.setFixedSize(28, 28)
        b_close_panel.setToolTip("إغلاق اللوحة الجانبية")
        b_close_panel.clicked.connect(lambda: self._set_side_panel_open(False))
        title_row.addWidget(b_close_panel)
        dl.addLayout(title_row)

        self.side_tabs = QTabWidget()
        self.side_tabs.setObjectName("sideTabs")
        self.side_tabs.setLayoutDirection(Qt.RightToLeft)

        # تبويب المعلومات المفصلة
        details_scroll = QScrollArea()
        details_scroll.setWidgetResizable(True)
        details_widget = QWidget()
        details_widget.setLayoutDirection(Qt.RightToLeft)
        details_layout = QVBoxLayout(details_widget)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.setSpacing(0)
        details_print_row = QHBoxLayout()
        details_print_row.setContentsMargins(10, 8, 10, 0)
        details_print_row.addStretch()
        self.b_print_details = self._make_quick_print_button()
        details_print_row.addWidget(self.b_print_details)
        details_layout.addLayout(details_print_row)
        form_widget = QWidget()
        form = QFormLayout(form_widget)
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignTop)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        form.setContentsMargins(10, 8, 10, 8)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(5)
        self.dv = {}
        detail_fields = [("sender", "المرسل إليه"), ("dept", "المصلحة المعنية"),
                         ("received", "تاريخ الإصدار"), ("subject", "الموضوع"),
                         ("doctype", "نوع المراسلة"), ("dispatch", "حالة الإرسال"),
                         ("attachments", "عدد المرفقات"),
                         ("refno", "مرجع المراسلة"), ("refdate", "تاريخ المرجع"),
                         ("reply", "حالة الرد"),
                         ("due", "آخر أجل للرد"), ("rinfo", "بيانات الرد"),
                         ("notes", "الملاحظة"),
                         ("scan", "تاريخ المسح"), ("path", "مسار الملف")]
        for index, (key, lbl) in enumerate(detail_fields):
            if index:
                sep = QFrame()
                sep.setFrameShape(QFrame.HLine)
                sep.setFrameShadow(QFrame.Plain)
                sep.setFixedHeight(1)
                sep.setStyleSheet("color:#ECEAE3;background:#ECEAE3;border:none;")
                form.addRow(sep)
            v = QLabel("—")
            v.setWordWrap(True)
            v.setLayoutDirection(Qt.RightToLeft)
            v.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            if key == "path":
                v.setLayoutDirection(Qt.LeftToRight)
                v.setTextFormat(Qt.RichText)
                v.setStyleSheet("font-size:11px;color:#534AB7;")
                v.setAlignment(Qt.AlignAbsolute | Qt.AlignLeft | Qt.AlignTop)
            k = QLabel(lbl)
            k.setObjectName("key")
            k.setWordWrap(True)
            k.setLayoutDirection(Qt.RightToLeft)
            k.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            form.addRow(k, v)
            self.dv[key] = v
        details_layout.addWidget(form_widget)
        details_scroll.setWidget(details_widget)
        self.side_tabs.addTab(details_scroll, "التفاصيل")

        # تبويب المعاينة: عدد الصفحات كنص فقط أسفل الصورة
        preview_widget = QWidget()
        pv = QVBoxLayout(preview_widget)
        pv.setContentsMargins(8, 8, 8, 8)
        self.d_preview = QLabel("معاينة الصفحة الأولى")
        self.d_preview.setObjectName("preview")
        self.d_preview.setAlignment(Qt.AlignCenter)
        self.d_preview.setMinimumHeight(340)
        pv.addWidget(self.d_preview, 1)
        self.lbl_pages_text = QLabel("عدد الصفحات: —")
        self.lbl_pages_text.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        preview_bottom = QHBoxLayout()
        preview_bottom.setContentsMargins(0, 0, 0, 0)
        preview_bottom.addWidget(self.lbl_pages_text)
        preview_bottom.addStretch()
        self.b_print_preview = self._make_quick_print_button()
        preview_bottom.addWidget(self.b_print_preview)
        pv.addLayout(preview_bottom)
        self.side_tabs.addTab(preview_widget, "المعاينة")

        dl.addWidget(self.side_tabs, 1)
        self._body_layout.addWidget(panel)

        self.senders_page, self.depts_page, self.stats_page = SendersPage(), DeptsPage(), StatsPage()
        self.settings_page = SettingsPage()
        self.trash_page = TrashPage()
        self.settings_page.password_requested.connect(self._change_password)
        self.settings_page.migration_requested.connect(self._open_migration)
        for p in (self.senders_page, self.depts_page, self.stats_page,
                  self.settings_page, self.trash_page):
            w = QWidget()
            wl = QVBoxLayout(w)
            if p is self.settings_page:
                wl.setContentsMargins(18, 14, 18, 14)
            else:
                wl.setContentsMargins(20, 12, 20, 12)
            wl.addWidget(p)
            self.stack.addWidget(w)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search.setFocus)
        QShortcut(QKeySequence("F5"), self, activated=self._scan_placeholder)
        QShortcut(QKeySequence("Ctrl+Z"), self.table, activated=self._undo_delete,
                  context=Qt.WidgetShortcut)
        QApplication.instance().installEventFilter(self)
        self._set_detail(None)

    def _set_side_panel_open(self, open_panel):
        self._side_panel_open = bool(open_panel)
        if hasattr(self, "b_side_panel"):
            self.b_side_panel.setChecked(self._side_panel_open)
            self.b_side_panel.setToolTip(
                "إغلاق اللوحة الجانبية" if self._side_panel_open
                else "فتح اللوحة الجانبية")
        if hasattr(self, "side_panel"):
            on_mail_page = not str(getattr(self, "_nav_current", "cat:")).startswith("page:")
            self.side_panel.setVisible(self._side_panel_open and on_mail_page)

    # ── إشعارات واستيراد ملفات جاهزة ─────────────────────────────────────────
    def show_toast(self, text, duration=3400):
        show_toast(self, text, duration)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        toast = getattr(self, "_toast", None)
        if toast is not None:
            toast.reposition()
        self._position_empty()

    def _search_changed(self, text):
        self._highlight_delegate.set_query(text)
        self._load_table()
        if hasattr(self, "table"):
            self.table.viewport().update()

    @staticmethod
    def _supported_import_files(file_paths):
        return [path for path in file_paths
                if os.path.isfile(path)
                and os.path.splitext(path)[1].lower() in IMPORT_EXTENSIONS]

    def _dropped_files(self, event):
        mime = event.mimeData()
        if not mime.hasUrls():
            return []
        return [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]

    def _set_drop_hint(self, visible):
        if not hasattr(self, "lbl_drop_hint"):
            return
        self._position_empty()
        self.lbl_drop_hint.setVisible(visible)
        if visible:
            self.lbl_drop_hint.raise_()

    def dragEnterEvent(self, event):
        if paths.READ_ONLY:
            event.ignore(); return
        if self._supported_import_files(self._dropped_files(event)):
            event.acceptProposedAction()
            self._set_drop_hint(True)
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self._supported_import_files(self._dropped_files(event)):
            event.acceptProposedAction()
            self._set_drop_hint(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._set_drop_hint(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        if paths.READ_ONLY:
            event.ignore(); return
        files = self._dropped_files(event)
        self._set_drop_hint(False)
        if self._supported_import_files(files):
            event.acceptProposedAction()
            self._import_files(files)
        else:
            event.ignore()

    def _choose_import_files(self):
        files, _filter = QFileDialog.getOpenFileNames(
            self, "استيراد PDF أو صور", "",
            "PDF وصور (*.pdf *.jpg *.jpeg *.png *.bmp *.tif *.tiff *.webp *.gif)")
        if files:
            self._import_files(files)

    def _clipboard_import_files(self):
        """ملفات PDF/صور من الحافظة، مع مجلد مؤقت إن كانت البيانات صورة أو PDF خامًا."""
        mime = QApplication.clipboard().mimeData()
        if mime is None:
            return [], None
        if mime.hasUrls():
            files = [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]
            supported = self._supported_import_files(files)
            if supported:
                return supported, None
        temp_dir = None
        try:
            if mime.hasImage():
                image = mime.imageData()
                if isinstance(image, QPixmap):
                    image = image.toImage()
                if isinstance(image, QImage) and not image.isNull():
                    temp_dir = tempfile.mkdtemp(prefix="outmail_clipboard_")
                    path = os.path.join(temp_dir, "صورة من الحافظة.png")
                    if image.save(path, "PNG"):
                        return [path], temp_dir
            for fmt in ("application/pdf", "application/x-pdf"):
                if mime.hasFormat(fmt):
                    data = bytes(mime.data(fmt))
                    if data.startswith(b"%PDF"):
                        temp_dir = tempfile.mkdtemp(prefix="outmail_clipboard_")
                        path = os.path.join(temp_dir, "مراسلة من الحافظة.pdf")
                        with open(path, "wb") as f:
                            f.write(data)
                        return [path], temp_dir
            if mime.hasText():
                paths = []
                for line in mime.text().splitlines():
                    path = line.strip().strip('"').strip("'")
                    if path:
                        paths.append(path)
                supported = self._supported_import_files(paths)
                if supported:
                    return supported, None
        except Exception:
            if temp_dir:
                shutil.rmtree(temp_dir, ignore_errors=True)
            raise
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)
        return [], None

    def _paste_from_clipboard(self):
        if paths.READ_ONLY:
            return True
        try:
            files, temp_dir = self._clipboard_import_files()
        except Exception as exc:
            QMessageBox.warning(self, "تعذّر اللصق", str(exc))
            return True
        if not files:
            self.show_toast("لا توجد صورة أو ملف PDF في الحافظة.")
            return True
        try:
            self._import_files(files)
        finally:
            if temp_dir:
                shutil.rmtree(temp_dir, ignore_errors=True)
        return True

    def _import_files(self, file_paths):
        supported = self._supported_import_files(file_paths)
        unsupported = len(file_paths) - len(supported)
        if not supported:
            QMessageBox.warning(
                self, "استيراد ملف",
                "الصيغة غير مدعومة. استعمل PDF أو صورة JPG/PNG/TIFF/WebP.")
            return
        # كل PDF مراسلة مستقلة، والصور المحددة معًا صفحات مراسلة واحدة.
        groups, image_group = [], None
        for path in supported:
            if path.lower().endswith(".pdf"):
                groups.append([path])
            elif image_group is None:
                image_group = [path]
                groups.append(image_group)
            else:
                image_group.append(path)
        imported, skipped, last_id = 0, 0, None
        for group in groups:
            try:
                mail_id = self._import_group(group)
            except Exception as exc:
                QMessageBox.warning(self, "تعذّر الاستيراد", str(exc))
                skipped += 1
                continue
            if mail_id:
                imported += 1
                last_id = mail_id
            else:
                skipped += 1
        if imported:
            self._refresh_all(last_id)
            message = f"تم استيراد {imported} مراسلة بنجاح."
            if skipped:
                message += f" وتخطي {skipped}."
            if unsupported:
                message += f" وتجاهل {unsupported} ملف غير مدعوم."
            self.show_toast(message, 4200)
        elif unsupported:
            self.show_toast(f"تم تجاهل {unsupported} ملف غير مدعوم.")

    def _import_group(self, group):
        infos = [import_file_info(path) for path in group]
        pages = sum(info["pages"] for info in infos)
        dialog = MailDialog(self, scan_pages=pages,
                            thumbs=self._import_thumbs(group),
                            ocr_source=group[0])
        dialog.setWindowTitle("استيراد مراسلة")
        subject = os.path.splitext(os.path.basename(group[0]))[0]
        dialog.ed_subject.setText(subject.replace("_", " ").replace("-", " ").strip())
        if dialog.exec_() != QDialog.Accepted:
            return None
        values = dialog.values()
        writer = make_import_writer(group, values["received_date"])
        return create_mail(values, pages, writer=writer)

    def _import_thumbs(self, group, limit=12):
        thumbs = []
        for path in group:
            if len(thumbs) >= limit:
                break
            try:
                if path.lower().endswith(".pdf"):
                    if not FITZ_OK:
                        continue
                    doc = fitz.open(path)
                    try:
                        for page_index in range(min(doc.page_count, limit - len(thumbs))):
                            page = doc.load_page(page_index)
                            zoom = 180 / max(1, page.rect.width)
                            pix = page.get_pixmap(
                                matrix=fitz.Matrix(zoom, zoom), alpha=False)
                            thumbs.append(QPixmap.fromImage(
                                QImage.fromData(pix.tobytes("png"))))
                    finally:
                        doc.close()
                elif PIL_OK and Image is not None:
                    with Image.open(path) as opened:
                        for frame_index in range(
                                min(int(getattr(opened, "n_frames", 1) or 1),
                                    limit - len(thumbs))):
                            opened.seek(frame_index)
                            frame = opened.copy().convert("RGB")
                            frame.thumbnail((180, 240))
                            image = QImage(frame.tobytes(), frame.width,
                                           frame.height, frame.width * 3,
                                           QImage.Format_RGB888).copy()
                            thumbs.append(QPixmap.fromImage(image))
                            frame.close()
                else:
                    pixmap = QPixmap(path)
                    if not pixmap.isNull():
                        thumbs.append(pixmap)
            except Exception:
                continue
        return thumbs

    def _refresh_disk_warning(self):
        if not hasattr(self, "lbl_disk_warning"):
            return
        try:
            info = archive_disk_info()
        except Exception:
            self.lbl_disk_warning.hide()
            return
        self._disk_info = info
        if info["level"] == "ok":
            self.lbl_disk_warning.hide()
            return
        self.lbl_disk_warning.setObjectName(
            "diskCritical" if info["level"] == "critical" else "diskWarning")
        self.lbl_disk_warning.setText(
            "⚠ مساحة قرص الأرشيف منخفضة: "
            f"المتبقي {format_bytes(info['free_bytes'])} من "
            f"{format_bytes(info['total_bytes'])} | "
            f"حجم الأرشيف {format_bytes(info['archive_bytes'])}")
        self.lbl_disk_warning.style().unpolish(self.lbl_disk_warning)
        self.lbl_disk_warning.style().polish(self.lbl_disk_warning)
        self.lbl_disk_warning.show()

    # ── أعمدة الجدول: إظهار وإخفاء وترتيب محفوظ ─────────────────────────────
    def _visible_columns(self):
        header = self.table.horizontalHeader()
        return [column for column in range(len(self.COLS))
                if not header.isSectionHidden(column)]

    def _save_column_preferences(self):
        if getattr(self, "_restoring_columns", False) or not hasattr(self, "table"):
            return
        header = self.table.horizontalHeader()
        data = {
            "order": [header.logicalIndex(index) for index in range(len(self.COLS))],
            "hidden": [column for column in range(len(self.COLS))
                       if header.isSectionHidden(column)],
            "widths": [self.table.columnWidth(column)
                       for column in range(len(self.COLS))],
        }
        try:
            set_setting("mail_grid_columns_v1", json.dumps(data))
        except Exception:
            pass

    def _restore_column_preferences(self):
        try:
            data = json.loads(get_setting("mail_grid_columns_v1", "") or "{}")
        except (TypeError, ValueError):
            return
        if not isinstance(data, dict):
            return
        header = self.table.horizontalHeader()
        self._restoring_columns = True
        try:
            widths = data.get("widths")
            if isinstance(widths, list) and len(widths) == len(self.COLS):
                self._fitting_columns = True
                try:
                    for column, width in enumerate(widths):
                        if isinstance(width, (int, float)) and width >= 40:
                            self.table.setColumnWidth(column, int(width))
                finally:
                    self._fitting_columns = False
            order = data.get("order")
            if isinstance(order, list) and sorted(order) == list(range(len(self.COLS))):
                for target_visual, logical in enumerate(order):
                    current_visual = header.visualIndex(logical)
                    if current_visual != target_visual:
                        header.moveSection(current_visual, target_visual)
            hidden = data.get("hidden")
            if isinstance(hidden, list):
                hidden = {column for column in hidden
                          if isinstance(column, int) and 0 <= column < len(self.COLS)}
                if len(hidden) < len(self.COLS):
                    for column in range(len(self.COLS)):
                        header.setSectionHidden(column, column in hidden)
        finally:
            self._restoring_columns = False

    def _column_moved(self, *_args):
        self._save_column_preferences()

    def _open_columns_menu(self, pos):
        header = self.table.horizontalHeader()
        menu = QMenu(self)
        menu.setLayoutDirection(Qt.RightToLeft)
        for column, title in enumerate(self.COLS):
            action = menu.addAction(title)
            action.setCheckable(True)
            action.setChecked(not header.isSectionHidden(column))
            action.triggered.connect(
                lambda checked=False, col=column:
                self._set_column_visible(col, checked))
        menu.addSeparator()
        reset = menu.addAction("استعادة الأعمدة الافتراضية")
        reset.triggered.connect(self._reset_columns)
        menu.exec_(pos)

    def _set_column_visible(self, column, visible):
        header = self.table.horizontalHeader()
        if not visible and len(self._visible_columns()) <= 1:
            self.show_toast("يجب إبقاء عمود واحد ظاهرًا على الأقل.")
            return
        header.setSectionHidden(column, not visible)
        self._save_column_preferences()
        self._fit_grid_columns()

    def _reset_columns(self):
        header = self.table.horizontalHeader()
        self._restoring_columns = True
        try:
            for target_visual, logical in enumerate(range(len(self.COLS))):
                current_visual = header.visualIndex(logical)
                if current_visual != target_visual:
                    header.moveSection(current_visual, target_visual)
                header.setSectionHidden(logical, False)
            self._fitting_columns = True
            try:
                for column, width in enumerate(self.COLUMN_WIDTHS):
                    self.table.setColumnWidth(column, width)
            finally:
                self._fitting_columns = False
        finally:
            self._restoring_columns = False
        self._save_column_preferences()
        self._fit_grid_columns()
        self.show_toast("تمت استعادة الأعمدة الافتراضية.")

    # ── التبويبات والمرشحات ──────────────────────────────────────────────────
    def _rebuild_tabs(self):
        cur = getattr(self, "_nav_current", "cat:")
        total, by_cat, _by_sender = current_year_counts()
        # العدادات: مراسلات السنة الحالية
        self.nav_buttons["cat:"].setText(f"الكل ({total})")
        for cat in CATEGORIES:
            self.nav_buttons[f"cat:{cat}"].setText(f"{cat} ({by_cat.get(cat, 0)})")
        if cur not in self.nav_buttons:
            cur = "cat:"
            self._nav_current = cur
            self.cat = None
            self.stack.setCurrentIndex(0)
        self.nav_buttons[cur].setChecked(True)
        self.cat = None if cur == "cat:" or not str(cur).startswith("cat:") else str(cur)[4:]
        if str(cur).startswith("page:"):
            self.child_bar.hide()
            self._set_side_panel_open(self._side_panel_open)
        else:
            self._set_side_panel_open(self._side_panel_open)
            self._rebuild_child_tabs()

    def _rebuild_child_tabs(self):
        """تبويبات فرعية لجهات الصنف الحالي، بعدّادات السنة الحالية."""
        self._building_child = True
        while self.child_tabbar.count():
            self.child_tabbar.removeTab(0)
        if not self.cat:
            self.child_sender_id = None
            self.child_bar.hide()
            self._building_child = False
            return
        _total, by_cat, by_sender = current_year_counts()
        with db() as c:
            senders = c.execute(
                "SELECT id,name,active FROM senders WHERE category=? "
                "ORDER BY active DESC, name", (self.cat,)).fetchall()
        i = self.child_tabbar.addTab(f"كل {PLURAL[self.cat]} ({by_cat.get(self.cat, 0)})")
        self.child_tabbar.setTabData(i, None)
        for s in senders:
            i = self.child_tabbar.addTab(f"{s['name']} ({by_sender.get(s['id'], 0)})")
            self.child_tabbar.setTabData(i, s["id"])
        # مزامنة التبويب الفرعي مع تصفية المرسل إليه على رأس العمود
        if len(self.sender_filter_ids) == 1:
            selected = next(iter(self.sender_filter_ids))
            found = [i for i in range(self.child_tabbar.count())
                     if self.child_tabbar.tabData(i) == selected]
            self.child_tabbar.setCurrentIndex(found[0] if found else 0)
            self.child_sender_id = selected if found else None
            if not found:
                self.sender_filter_ids = set()
        elif not self.sender_filter_ids:
            self.child_tabbar.setCurrentIndex(0)
            self.child_sender_id = None
        else:
            self.child_tabbar.setCurrentIndex(-1)
            self.child_sender_id = None
        self.child_bar.show()
        self._building_child = False

    def _on_nav(self, d):
        self._nav_current = d
        if d.startswith("cat:"):
            new_cat = d[4:] or None
            if new_cat != self.cat:
                self.sender_filter_ids = set()
                self.child_sender_id = None
            self.cat = new_cat
            self.stack.setCurrentIndex(0)
            self._set_side_panel_open(self._side_panel_open)
            self._rebuild_child_tabs()
            self._update_header_filter_state()
            self._load_table()
        else:
            self.child_bar.hide()
            self._set_side_panel_open(self._side_panel_open)
            idx = int(d[5:])
            self.stack.setCurrentIndex(idx)
            {1: self.senders_page, 2: self.depts_page, 3: self.stats_page,
             4: self.settings_page, 5: self.trash_page}[idx].refresh()

    def _on_child_tab(self, i):
        if i < 0 or self._building_child:
            return
        self.child_sender_id = self.child_tabbar.tabData(i)
        self.sender_filter_ids = ({self.child_sender_id}
                                  if self.child_sender_id else set())
        self._update_header_filter_state()
        self._load_table()

    def _reload_filters(self):
        with db() as c:
            years = [r["year"] for r in c.execute(
                "SELECT DISTINCT year FROM mail "
                "WHERE deleted_at IS NULL OR deleted_at='' ORDER BY year DESC")]
            sender_ids = {r["id"] for r in c.execute("SELECT id FROM senders")}
        self.sender_filter_ids &= sender_ids
        self.reply_filter_statuses &= set(REPLY)
        current_year = date.today().year
        if current_year not in years:
            years = sorted([*years, current_year], reverse=True)
        self.cmb_year.blockSignals(True)
        cy = self.cmb_year.currentData()
        self.cmb_year.clear()
        self.cmb_year.addItem("الكل", None)
        for y in years:
            self.cmb_year.addItem(str(y), y)
        if not self._year_filter_ready:
            cy = current_year          # السنة الحالية تلقائيًا عند بدء البرنامج
            self._year_filter_ready = True
        self.cmb_year.setCurrentIndex(max(0, self.cmb_year.findData(cy)))
        self.cmb_year.blockSignals(False)

    def _after_lookup_change(self):
        self._reload_filters()
        self._rebuild_tabs()
        self._load_table()

    def _set_backup_msg(self, last):
        message = (f"آخر نسخة احتياطية: {last.replace('T', ' ') if last else 'لا توجد'}"
                   f"   |   المجلد: {paths.ROOT}")
        if paths.BACKUP_WARNING:
            message += f"   |   {paths.BACKUP_WARNING}"
        self.status.showMessage(message)

    def _update_header_filter_state(self):
        header = self.table.horizontalHeader()
        active = set()
        if self.sender_filter_ids:
            active.add(self.SENDER_COL)
        if self.reply_filter_statuses:
            active.add(self.REPLY_COL)
        header.active_filters = active
        header.viewport().update()

    def _clear_sort(self):
        self.table.horizontalHeader().setSortIndicator(-1, Qt.DescendingOrder)
        self._load_table()

    def _clear_column_filter(self, column):
        if column == self.SENDER_COL:
            self.sender_filter_ids = set()
            self.child_sender_id = None
            self._rebuild_child_tabs()
        elif column == self.REPLY_COL:
            self.reply_filter_statuses = set()
        else:
            return
        self._update_header_filter_state()
        self._load_table()

    def _header_section_clicked(self, logical_index):
        # الترتيب للتواريخ فقط: تاريخ الإصدار وتاريخ المراسلة
        if logical_index not in (1, 5):
            return
        header = self.table.horizontalHeader()
        if header.sortIndicatorSection() == logical_index:
            order = (Qt.AscendingOrder
                     if header.sortIndicatorOrder() == Qt.DescendingOrder
                     else Qt.DescendingOrder)
        else:
            order = Qt.DescendingOrder
        header.setSortIndicator(logical_index, order)
        self._load_table()

    def _open_header_filter(self, column):
        header = self.table.horizontalHeader()
        if column == self.SENDER_COL:
            _total, _by_cat, by_sender = current_year_counts()
            with db() as c:
                usage = ("LEFT JOIN mail m ON m.sender_id=s.id "
                         "AND (m.deleted_at IS NULL OR m.deleted_at='') ")
                if self.cat:
                    rows = c.execute(
                        "SELECT s.id,s.name,COUNT(m.id) AS usage_count FROM senders s "
                        + usage +
                        "WHERE s.category=? GROUP BY s.id,s.name "
                        "ORDER BY usage_count DESC,s.name COLLATE NOCASE",
                        (self.cat,)).fetchall()
                else:
                    rows = c.execute(
                        "SELECT s.id,s.name,COUNT(m.id) AS usage_count FROM senders s "
                        + usage +
                        "GROUP BY s.id,s.name "
                        "ORDER BY usage_count DESC,s.name COLLATE NOCASE").fetchall()
            options = [(r["id"], f"{r['name']} ({by_sender.get(r['id'], 0)})")
                       for r in rows]
            selected = self.sender_filter_ids or {value for value, _ in options}
            title = "تصفية المرسل إليه"
        elif column == self.REPLY_COL:
            options = [(key, label) for key, label in REPLY.items()]
            selected = self.reply_filter_statuses or {value for value, _ in options}
            title = "تصفية الرد"
        else:
            return
        if not options:
            QMessageBox.information(self, title, "لا توجد قيم للتصفية.")
            return
        popup = HeaderFilterPopup(self, title, options, selected)
        rect = header._button_rect(column)
        pos = header.mapToGlobal(rect.bottomLeft())
        popup.move(pos)
        if popup.exec_() != QDialog.Accepted:
            return
        values = popup.selected_values()
        if len(values) == len(options):
            values = set()       # تحديد الكل = بلا تصفية، مثل Excel
        if column == self.SENDER_COL:
            self.sender_filter_ids = values
            self._rebuild_child_tabs()
        else:
            self.reply_filter_statuses = values
        self._update_header_filter_state()
        self._load_table()

    # ── الجدول ───────────────────────────────────────────────────────────────
    def eventFilter(self, watched, event):
        if (event.type() == QEvent.KeyPress and event.key() == Qt.Key_V
                and event.modifiers() & Qt.ControlModifier
                and not event.modifiers() & (Qt.ShiftModifier | Qt.AltModifier
                                             | Qt.MetaModifier)
                and not event.isAutoRepeat()
                and QApplication.activeModalWidget() is None
                and self.isActiveWindow()):
            focus = QApplication.focusWidget()
            editable = isinstance(
                focus, (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox))
            if isinstance(focus, QComboBox) and focus.isEditable():
                editable = True
            if not editable and not paths.READ_ONLY:
                self._paste_from_clipboard()
                return True
        if hasattr(self, "table") and watched is self.table.viewport():
            if event.type() == QEvent.Resize:
                self._fit_grid_columns()
                self._position_empty()
            elif event.type() in (QEvent.DragEnter, QEvent.DragMove):
                if not paths.READ_ONLY and self._supported_import_files(self._dropped_files(event)):
                    event.acceptProposedAction()
                    self._set_drop_hint(True)
                    return True
                event.ignore()
                return True
            elif event.type() == QEvent.DragLeave:
                self._set_drop_hint(False)
                return True
            elif event.type() == QEvent.Drop:
                files = self._dropped_files(event)
                self._set_drop_hint(False)
                if not paths.READ_ONLY and self._supported_import_files(files):
                    event.acceptProposedAction()
                    self._import_files(files)
                    return True
                event.ignore()
                return True
        return super().eventFilter(watched, event)

    def _position_empty(self):
        if not hasattr(self, "lbl_empty") or not hasattr(self, "table"):
            return
        vp = self.table.viewport()
        self.lbl_empty.setGeometry(0, 0, vp.width(), vp.height())
        if hasattr(self, "lbl_drop_hint"):
            self.lbl_drop_hint.setGeometry(
                24, 24, max(0, vp.width() - 48), max(0, vp.height() - 48))

    def _absorb_column(self, exclude=None):
        visible = [column for column in self._visible_columns()
                   if column != exclude]
        if not visible:
            return None
        for preferred in (4, self.NOTE_COL):
            if preferred in visible:
                return preferred
        return max(visible, key=self.table.columnWidth)

    def _column_resized(self, index, old, new):
        if self._fitting_columns:
            return
        # عند سحب عمود يدويًا: يأخذ عمود الموضوع (أو الملاحظة) الفرق
        # حتى يبقى مجموع الأعمدة الظاهرة مساويًا لعرض الأب دائمًا.
        absorb = self._absorb_column(exclude=index)
        if absorb is not None:
            target = self.table.columnWidth(absorb) - (new - old)
            self._fitting_columns = True
            try:
                if target >= 60:
                    self.table.setColumnWidth(absorb, target)
                else:                   # لا توجد مساحة كافية: أعِد العمود كما كان
                    self.table.setColumnWidth(index, old)
            finally:
                self._fitting_columns = False
        self.table.resizeRowsToContents()
        self._save_column_preferences()

    def _fit_grid_columns(self):
        """توزيع عرض الأعمدة الظاهرة ليملأ كامل عرض الجدول مع الحفاظ على نسبها."""
        if not hasattr(self, "table"):
            return
        available = self.table.viewport().width()
        if available <= 0:
            return
        visible = self._visible_columns() or list(range(len(self.COLS)))
        widths = {column: self.table.columnWidth(column) for column in visible}
        total = sum(widths.values())
        if total <= 0:
            widths = {column: self.COLUMN_WIDTHS[column] for column in visible}
            total = sum(widths.values())
        scaled = {column: max(48, available * width // total)
                  for column, width in widths.items()}
        absorb = self._absorb_column()
        if absorb is not None:
            scaled[absorb] += available - sum(scaled.values())
            if scaled[absorb] < 80:
                scaled[absorb] = 80
        self._fitting_columns = True
        try:
            for column, width in scaled.items():
                if self.table.columnWidth(column) != width:
                    self.table.setColumnWidth(column, width)
        finally:
            self._fitting_columns = False
        self.table.resizeRowsToContents()
        for row in getattr(self, "_separator_rows", set()):
            if row < self.table.rowCount():
                self.table.setRowHeight(row, 30)

    def _importance_icon(self, importance):
        """نقطة صغيرة ملوّنة أمام الموضوع للمراسلات المستعجلة أو السرية."""
        color = self.IMPORTANCE_DOTS.get(importance)
        if not color:
            return None
        if importance not in self._importance_icons:
            pm = QPixmap(12, 12)
            pm.fill(Qt.transparent)
            qp = QPainter(pm)
            qp.setRenderHint(QPainter.Antialiasing)
            qp.setPen(Qt.NoPen)
            qp.setBrush(QColor(color))
            qp.drawEllipse(2, 2, 8, 8)
            if importance == "سري":
                qp.setBrush(QColor("#FFFFFF"))
                qp.drawEllipse(5, 5, 2, 2)
            qp.end()
            self._importance_icons[importance] = QIcon(pm)
        return self._importance_icons[importance]

    @staticmethod
    def _time_separator_label(received_date):
        try:
            received = date.fromisoformat(str(received_date)[:10])
        except (TypeError, ValueError):
            return "أقدم"
        delta = (date.today() - received).days
        if delta < 0:
            return "تواريخ قادمة"
        if delta == 0:
            return "اليوم"
        if delta == 1:
            return "أمس"
        if delta <= 7:
            return "الأسبوع الماضي"
        if delta <= 31:
            return "الشهر الماضي"
        return "أقدم"

    def _load_table(self, *_):
        self._save_pending_note()
        rows = query_mails(
            cat=self.cat, year=self.cmb_year.currentData(),
            month=self.cmb_month.currentData(),
            text=self.search.text().strip(),
            reply_statuses=self.reply_filter_statuses,
            sender_ids=self.sender_filter_ids)
        self._current_rows = rows
        t = self.table
        hh = t.horizontalHeader()
        sec, order = hh.sortIndicatorSection(), hh.sortIndicatorOrder()
        if sec in (1, 5):
            key = "received_date" if sec == 1 else "ref_date"
            rows = sorted(rows, key=lambda m: m[key] or "",
                          reverse=(order == Qt.DescendingOrder))
        # فواصل زمنية عند الترتيب الافتراضي أو حسب تاريخ الإصدار فقط.
        display_rows = []
        if sec in (-1, 1):
            current_label = None
            for mail in rows:
                label = self._time_separator_label(mail["received_date"])
                if label != current_label:
                    display_rows.append(("separator", label))
                    current_label = label
                display_rows.append(("mail", mail))
        else:
            display_rows = [("mail", mail) for mail in rows]
        t.setSortingEnabled(False)
        t.blockSignals(True)
        t.clearSpans()
        t.setRowCount(len(display_rows))
        self._separator_rows = set()
        n_need = 0
        for r, (kind, m) in enumerate(display_rows):
            if kind == "separator":
                item = QTableWidgetItem(m)
                item.setFlags(Qt.ItemIsEnabled)
                item.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
                item.setBackground(QBrush(QColor("#EEEDFE")))
                item.setForeground(QBrush(QColor("#3C3489")))
                font = QFont(item.font())
                font.setBold(True)
                font.setPointSize(max(9, font.pointSize() - 1))
                item.setFont(font)
                item.setData(Qt.UserRole, None)
                item.setData(Qt.UserRole + 1, "separator")
                t.setItem(r, 0, item)
                t.setSpan(r, 0, 1, len(self.COLS))
                t.setRowHeight(r, 30)
                self._separator_rows.add(r)
                continue
            need = m["reply_status"] == "need"
            n_need += need
            missing = not os.path.exists(full_path(m["rel_path"]))

            def cell(text, center=False, number=False, colors=None, tooltip=""):
                it = QTableWidgetItem()
                if number:
                    it.setData(Qt.DisplayRole, int(text))
                else:
                    it.setText(str(text))
                # كل كتابة الجدول من اليمين لليسار دائمًا
                # AlignLeft = جهة البداية = اليمين في RTL
                it.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
                if tooltip:
                    it.setToolTip(tooltip)
                if colors:
                    it.setBackground(QBrush(QColor(colors[0])))
                    it.setForeground(QBrush(QColor(colors[1])))
                elif need:
                    it.setBackground(QBrush(QColor(NEED_BG)))
                return it

            rtxt = "—" if m["reply_status"] == "none" else REPLY[m["reply_status"]]
            if m["reply_status"] == "need" and m["due_date"]:
                rtxt += f" (\u200e{m['due_date']}\u200e)"
            if m["reply_status"] == "done" and m["reply_no"]:
                rtxt += f" {m['reply_no']}"
            missing_tip = ("⚠ ملف PDF مفقود — تحقق من مجلد الأرشيف"
                           if missing else "")
            cells = [
                cell(f"⚠ {m['seq']}" if missing else m["seq"], True,
                     not missing, colors=MISSING_COL if missing else None,
                     tooltip=missing_tip),
                cell(m["received_date"], True),
                cell(m["ref_no"] or "—", True),
                cell(m["sender"], tooltip=m["sender"]),
                cell(m["subject"], tooltip=m["subject"]),
                cell(m["ref_date"] or "—", True),
                cell(rtxt, True),   # عمود الرد يأخذ لون السطر نفسه
                cell(m["notes"] or "", tooltip=m["notes"] or ""),
            ]
            # رقم الصادر: بارز دائمًا، وأحمر عند فقدان الملف
            seq_font = QFont(cells[0].font())
            seq_font.setBold(True)
            cells[0].setFont(seq_font)
            if not missing:
                cells[0].setForeground(QBrush(QColor("#3C3489")))
            for c in (0, self.SENDER_COL, self.REPLY_COL):
                cells[c].setTextAlignment(Qt.AlignCenter)
            # التواريخ بلون هادئ حتى يبقى التركيز على الموضوع
            for c in (1, 5):
                cells[c].setForeground(QBrush(QColor("#5F5E5A")))
            # نقطة استعجال/سرية قبل الموضوع
            icon = self._importance_icon(m["importance"])
            if icon is not None:
                cells[4].setIcon(icon)
                cells[4].setToolTip(
                    f"{m['subject']}\nدرجة الاستعجال: {m['importance']}")
            for c, it in enumerate(cells):
                if c == self.NOTE_COL and not paths.READ_ONLY:
                    it.setFlags(it.flags() | Qt.ItemIsEditable)
                    it.setToolTip("انقر مرتين لتحرير الملاحظة")
                else:
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                t.setItem(r, c, it)
            t.item(r, 0).setData(Qt.UserRole, m["id"])
        t.blockSignals(False)
        hh.setSortIndicator(sec, order)
        self._fit_grid_columns()      # wrap داخل العرض المتاح وطول الصف حسب المحتوى
        self.lbl_info.setText(f"{len(rows)} مراسلة، منها {n_need} تتطلب رد")
        self.lbl_empty.setVisible(not rows)
        if not rows:
            self._position_empty()
            self.lbl_empty.raise_()
        self.current_id = None
        for r in range(t.rowCount()):
            if t.item(r, 0).data(Qt.UserRole) == getattr(self, "_keep_id", None):
                t.setCurrentCell(r, 0)
                self._on_select()           # قد لا تنطلق الإشارة إن لم يتغير موضع الخلية
                break
        else:
            self._set_detail(None)

    def _note_item_changed(self, item):
        if item.column() != self.NOTE_COL or item.row() in self._separator_rows:
            return
        id_item = self.table.item(item.row(), 0)
        if not id_item:
            return
        # لا يحفظ فورًا؛ ينتظر الانتقال إلى صف آخر
        self._pending_note = (id_item.data(Qt.UserRole), item.text().strip())
        self.table.resizeRowToContents(item.row())

    def _current_cell_changed(self, row, _col, previous_row, _previous_col):
        if previous_row >= 0 and row != previous_row:
            self._save_pending_note()

    def _save_pending_note(self):
        if paths.READ_ONLY:
            self._pending_note = None
            return
        if not getattr(self, "_pending_note", None):
            return
        mail_id, text = self._pending_note
        self._pending_note = None
        with db() as c:
            c.execute("UPDATE mail SET notes=? WHERE id=?", (text, mail_id))
        if getattr(self, "current_id", None) == mail_id and hasattr(self, "dv"):
            self.dv["notes"].setText(text or "—")
        self.show_toast("تم حفظ الملاحظة", 2200)

    def _on_select(self):
        mid = sel_id(self.table)
        self.current_id = mid
        self._keep_id = mid
        self._set_detail(get_mail(mid) if mid else None)

    def _update_preview(self, m):
        self.d_preview.setPixmap(QPixmap())
        if not m:
            self.d_preview.setText("معاينة الصفحة الأولى")
            return
        if m["importance"] == "سري":
            self.d_preview.setText("معاينة مخفية\nمراسلة سرية")
            return
        path = full_path(m["rel_path"])
        if not os.path.exists(path):
            self.d_preview.setText("ملف مفقود")
            return
        if not FITZ_OK:
            self.d_preview.setText("ثبّت PyMuPDF لعرض المعاينة")
            return
        try:
            doc = fitz.open(path)
            try:
                page = doc.load_page(0)
                zoom = 300 / max(1, page.rect.width)
                pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                image = QImage.fromData(pix.tobytes("png"))
            finally:
                doc.close()
            self.d_preview.setText("")
            self.d_preview.setPixmap(QPixmap.fromImage(image).scaled(
                310, 430, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        except Exception:
            self.d_preview.setText("تعذّر عرض المعاينة")

    def _set_detail(self, m):
        has = m is not None
        for b in (self.b_open, self.b_edit, self.b_del,
                  self.b_print_details, self.b_print_preview):
            b.setEnabled(has)
        self._update_preview(m)
        if not has:
            for v in self.dv.values():
                v.setText("—")
            for badge in (self.d_importance, self.d_reply_status):
                badge.setText("—")
                badge.setStyleSheet(
                    "background:#F1EFE8;color:#5F5E5A;border-radius:6px;"
                    "font-weight:bold;font-size:12px;")
            self.lbl_pages_text.setText("عدد الصفحات: —")
            return
        rinfo = " / ".join(x for x in (m["reply_no"], m["reply_date"]) if x) or "—"
        path_parts = m["rel_path"].replace("/", "\\").split("\\")
        escaped = [part.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                   .replace("-", "-<wbr>") for part in path_parts]
        path_text = '<div dir="ltr" align="left">' + "\\<wbr>".join(escaped) + "</div>"
        def _mv(key, default=""):
            try:
                value = m[key]
            except (IndexError, KeyError):
                return default
            return default if value is None else value
        dispatch_text = _mv("dispatch_status", "لم تُرسل بعد") or "لم تُرسل بعد"
        dispatch_extra = " / ".join(
            x for x in (_mv("dispatch_method"), _mv("dispatch_date")) if x)
        if dispatch_extra:
            dispatch_text += f" ({dispatch_extra})"
        vals = dict(
            sender=f"{m['sender']} ({m['cat']})", dept=m["dept"] or "—",
            received=m["received_date"], subject=m["subject"],
            doctype=_mv("doc_type", "رسالة") or "رسالة",
            dispatch=dispatch_text,
            attachments=str(int(_mv("attachments_count", 0) or 0)),
            refno=m["ref_no"] or "—", refdate=m["ref_date"] or "—",
            reply=REPLY[m["reply_status"]],
            due=m["due_date"] or "—", rinfo=rinfo,
            notes=m["notes"] or "—", scan=m["scan_date"], path=path_text)
        for k, v in vals.items():
            self.dv[k].setText(v)
        bg, fg = IMP_COLORS[m["importance"]]
        self.d_importance.setText(m["importance"])
        self.d_importance.setStyleSheet(
            f"background:{bg};color:{fg};border-radius:6px;font-weight:bold;"
            "font-size:12px;padding:0 6px;")
        rbg, rfg = REPLY_COLORS[m["reply_status"]]
        self.d_reply_status.setText(REPLY[m["reply_status"]])
        self.d_reply_status.setStyleSheet(
            f"background:{rbg};color:{rfg};border-radius:6px;font-weight:bold;"
            "font-size:12px;padding:0 6px;")
        self.lbl_pages_text.setText(f"عدد الصفحات: {m['pages']}")

    # ── الإجراءات ────────────────────────────────────────────────────────────
    def _scan_placeholder(self):
        """يفتح نافذة المسح."""
        if paths.READ_ONLY:
            return
        if not PIL_OK:
            QMessageBox.warning(self, "Pillow غير مثبت", "شغّل في الطرفية:\npip install Pillow")
            return
        d = ScanDialog(self)
        self._scan_saved_count = 0
        d.mail_saved.connect(self._scan_saved)
        d.exec_()
        self._refresh_all(self.current_id)
        if self._scan_saved_count:
            self.show_toast(
                f"تم حفظ {self._scan_saved_count} مراسلة من المسح.")

    def _scan_saved(self, mail_id):
        self._scan_saved_count = getattr(self, "_scan_saved_count", 0) + 1
        self._refresh_all(mail_id or self.current_id)

    def closeEvent(self, event):
        worker = getattr(self, "_ocr_worker", None)
        if worker is not None and worker.isRunning():
            worker._stop = True
            worker.wait(5000)
        super().closeEvent(event)

    def _start_ocr_queue(self):
        # لا OCR خلفي أثناء اختبار الدخان/المحاكاة حتى لا يبقى خيط يعمل عند الخروج.
        if paths.READ_ONLY or os.environ.get("OUT_DAL_SIMULATE") == "1":
            return
        worker = getattr(self, "_ocr_worker", None)
        if worker is not None and worker.isRunning():
            return
        if not ocr_available():
            return
        self._ocr_worker = _OcrQueueWorker(self)
        self._ocr_worker.start()

    def _refresh_all(self, keep=None):
        self._start_ocr_queue()
        self._keep_id = keep
        self._reload_filters()
        self._rebuild_tabs()
        self._load_table()
        self._refresh_disk_warning()

    def _rescan_current_file(self, mail_id):
        """يعيد مسح ملف مراسلة موجودة من نافذة التعديل ويستبدل PDF عند الحفظ."""
        m = get_mail(mail_id)
        if not m:
            return False
        if m["importance"] == "سري" and not self._require_unlock():
            return False
        if not PIL_OK:
            QMessageBox.warning(self, "Pillow غير مثبت", "شغّل في الطرفية:\npip install Pillow")
            return False
        saved = []
        d = ScanDialog(self, replace_mail=m)
        d.mail_saved.connect(saved.append)
        d.exec_()
        if saved:
            self._refresh_all(mail_id)
            self.show_toast("تمت إعادة مسح الملف.")
            return True
        return False

    def _edit_current(self):
        if not self.current_id:
            return
        mail_id = self.current_id
        d = MailDialog(
            self, get_mail(mail_id),
            on_rescan=lambda: self._rescan_current_file(mail_id))
        if d.exec_() != QDialog.Accepted:
            if getattr(d, "rescanned", False):
                self._refresh_all(mail_id)
            return
        try:
            update_mail(mail_id, d.values())
        except PermissionError:
            QMessageBox.warning(self, "الملف مفتوح",
                                "تعذّر نقل أو إعادة تسمية الملف لأنه مفتوح في برنامج آخر.\n"
                                "أغلقه ثم أعد المحاولة. لم يتغير شيء.")
            return
        except Exception as e:
            QMessageBox.critical(self, "خطأ", f"تعذّر التعديل:\n{e}")
            return
        self._refresh_all(mail_id)
        self.show_toast("تم حفظ التعديلات.")

    def _delete_current(self):
        if paths.READ_ONLY:
            return
        if self.table.state() == QAbstractItemView.EditingState:
            return
        if not self.current_id:
            return
        m = get_mail(self.current_id)
        if not m:
            return
        if QMessageBox.question(
                self, "تأكيد الحذف",
                f"نقل المراسلة {m['seq']}/{m['year']} إلى سلة المحذوفات؟\n"
                "يمكن استعادتها خلال 30 يومًا، أو التراجع فورًا بـ Ctrl+Z من الجدول.\n"
                "لن يُعاد استخدام رقمها.", QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            trash_mail(m["id"])
        except Exception as e:
            QMessageBox.warning(self, "تعذّر الحذف", str(e))
            return
        self._deleted_stack.append(m["id"])
        self._refresh_all(None)
        self.trash_page.refresh()
        self.show_toast(
            "نُقلت إلى سلة المحذوفات. اضغط Ctrl+Z داخل الجدول للتراجع.", 6000)

    def _undo_delete(self):
        if paths.READ_ONLY:
            return
        while self._deleted_stack:
            mail_id = self._deleted_stack[-1]
            try:
                restored = restore_mail(mail_id)
            except Exception as e:
                QMessageBox.warning(self, "تعذّر التراجع", str(e))
                return
            self._deleted_stack.pop()
            if restored and not restored["deleted_at"]:
                self._refresh_all(mail_id)
                self.trash_page.refresh()
                self.show_toast("تم التراجع عن الحذف.")
                return

    def _make_quick_print_button(self):
        button = QPushButton()
        button.setIcon(make_nav_icon("print"))
        button.setIconSize(QSize(20, 20))
        button.setObjectName("iconBtn")
        button.setFixedSize(28, 28)
        button.setToolTip("طباعة سريعة")
        button.setEnabled(False)
        button.clicked.connect(self._quick_print)
        return button

    def _quick_print(self):
        if not self.current_id:
            return
        m = get_mail(self.current_id)
        if not m:
            return
        if m["importance"] == "سري" and not self._require_unlock():
            return
        path = full_path(m["rel_path"])
        if not os.path.exists(path):
            QMessageBox.warning(self, "ملف مفقود",
                                "لم يُعثر على ملف المراسلة على القرص.")
            return
        if not FITZ_OK:
            QMessageBox.warning(self, "تعذّرت الطباعة",
                                "ثبّت PyMuPDF لتفعيل الطباعة السريعة.")
            return
        try:
            print_pdf_file(self, path, f"{m['seq']}/{m['year']} — {m['subject']}")
        except Exception as e:
            QMessageBox.warning(self, "تعذّرت الطباعة", str(e))

    def _open_pdf(self, *_):
        if not self.current_id:
            return
        m = get_mail(self.current_id)
        if m["importance"] == "سري" and not self._require_unlock():
            return
        path = full_path(m["rel_path"])
        if not os.path.exists(path):
            box = QMessageBox(self)
            box.setWindowTitle("ملف مفقود")
            box.setText("لم يُعثر على الملف على القرص.\nيمكنك إعادة ربطه بملف PDF موجود أو إعادة مسحه.")
            b_link = box.addButton("اختيار ملف", QMessageBox.AcceptRole)
            b_rescan = box.addButton("إعادة مسح", QMessageBox.ActionRole)
            box.addButton("إغلاق", QMessageBox.RejectRole)
            box.exec_()
            if box.clickedButton() == b_link:
                src, _f = QFileDialog.getOpenFileName(self, "اختر ملف PDF", "", "PDF (*.pdf)")
                if src:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    shutil.copy2(src, path)
                    self._refresh_all(m["id"])
            elif box.clickedButton() == b_rescan:
                d = ScanDialog(self, replace_mail=m)
                d.mail_saved.connect(lambda mid: self._refresh_all(mid or m["id"]))
                d.exec_()
                self._refresh_all(m["id"])
            return
        if not INTERNAL_PDF_READER or not FITZ_OK:
            try:
                open_path(path)
            except Exception as e:
                QMessageBox.warning(self, "تعذّر الفتح", str(e))
            return
        try:
            reader = PdfReaderDialog(
                self, path, f"{m['seq']}/{m['year']} — {m['subject']}")
        except Exception as e:
            QMessageBox.warning(self, "تعذّر فتح الملف", str(e))
            return
        self._pdf_readers.add(reader)
        reader.destroyed.connect(
            lambda _obj=None, r=reader: self._pdf_readers.discard(r))
        reader.show()
        reader.raise_()
        reader.activateWindow()

    # ── كلمة السر ────────────────────────────────────────────────────────────
    def _ask_pw(self, title, label):
        pw, ok = QInputDialog.getText(self, title, label, QLineEdit.Password)
        return pw if ok else None

    def _set_new_password(self):
        a = self._ask_pw("كلمة السر", "كلمة السر الجديدة:")
        if not a:
            return False
        if a != self._ask_pw("كلمة السر", "أعد كتابتها للتأكيد:"):
            QMessageBox.warning(self, "كلمة السر", "الكلمتان غير متطابقتين.")
            return False
        set_password(a)
        return True

    def _change_password(self):
        if get_setting("pw_hash"):
            old = self._ask_pw("كلمة السر", "كلمة السر الحالية:")
            if old is None:
                return
            if not check_password(old):
                QMessageBox.warning(self, "كلمة السر", "كلمة السر غير صحيحة.")
                return
        if self._set_new_password():
            self.show_toast("تم حفظ كلمة السر.")

    def _require_unlock(self):
        now = datetime.now()
        if self.unlock_until and now < self.unlock_until:
            self.unlock_until = now + timedelta(minutes=10)
            return True
        if not get_setting("pw_hash"):
            QMessageBox.information(self, "بريد سري", "لم تُحدَّد كلمة سر بعد. حدّدها الآن.")
            if not self._set_new_password():
                return False
        else:
            pw = self._ask_pw("بريد سري", "أدخل كلمة السر:")
            if pw is None:
                return False
            if not check_password(pw):
                QMessageBox.warning(self, "بريد سري", "كلمة السر غير صحيحة.")
                return False
        self.unlock_until = now + timedelta(minutes=10)
        return True

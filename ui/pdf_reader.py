"""
قارئ PDF احترافي داخل البرنامج، قريب في تجربته من DevExpress PDF Viewer:
شريط أدوات، مصغّرات، فهرس، بحث نصي، عرض متصل/صفحة/صفحتين، تكبير،
تصدير صور، خصائص مستند، طباعة ومعاينة طباعة.
"""

import os
import re

from PyQt5.QtCore import QEvent, QPoint, QRectF, QSize, Qt, QTimer
from PyQt5.QtGui import (
    QBrush, QColor, QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap,
    QTransform
)
from PyQt5.QtPrintSupport import QPrintDialog, QPrintPreviewDialog, QPrinter
from PyQt5.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QComboBox, QDialog,
    QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QScrollArea, QShortcut, QSlider,
    QSpinBox, QSplitter, QTabWidget, QToolButton, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget
)

from deps import fitz
from paths import format_bytes, open_path
from ui.icons import make_nav_icon


class PdfReaderDialog(QDialog):
    """قارئ PDF داخلي احترافي بدل فتح المراسلة في المتصفح."""

    VIEW_MODES = ("continuous", "single", "two_page")

    def __init__(self, parent, path, title=""):
        super().__init__(parent)
        self.path = path
        self.doc = fitz.open(path)
        self.page_index = 0
        self.rotation = 0
        self.view_mode = "continuous"
        self.zoom_mode = "fit_width"      # fit_page / fit_width / custom
        self.zoom = 1.0
        self.search_results = []          # [(page_index, fitz.Rect, snippet)]
        self.search_index = -1
        self.page_labels = {}             # page_index -> QLabel
        self._drag_pos = None
        self._fullscreen = False

        self.setWindowTitle(title or os.path.basename(path))
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        screen = QApplication.primaryScreen()
        if screen:
            available = screen.availableGeometry()
            self.resize(min(1400, int(available.width() * 0.96)),
                        min(950, int(available.height() * 0.95)))
        else:
            self.resize(1280, 860)
        self.setStyleSheet("""
            QDialog { background:#ECEAE3; }
            QFrame#ribbon { background:#FFFFFF; border:1px solid #D8D5CC;
                            border-radius:8px; }
            QFrame#ribbon QLabel#group { color:#77736A; font-size:11px; }
            QScrollArea#viewer { background:#77736A; border:none; }
            QWidget#canvas { background:#77736A; }
            QLabel.page { background:white; border:1px solid #55524C; }
            QTabWidget::pane { border:1px solid #D8D5CC; background:white; }
            QToolButton { font-size:11px; padding:2px 3px;
                          border:1px solid #E0DDD3; border-radius:6px;
                          background:#F7F6F3; }
            QToolButton:hover { background:#EFECE5; border-color:#CFC9BA; }
            QFrame#ribbon QSlider { border:1px solid #E0DDD3;
                                    border-radius:6px; background:#F7F6F3;
                                    padding:0 8px; }
            QToolButton:checked { background:#E7E4F7; border-color:#B9B3E6; }
            QFrame#ribbon QSpinBox, QFrame#ribbon QComboBox,
            QFrame#ribbon QLineEdit { border:1px solid #D8D5CC;
                                      border-radius:6px; padding:2px 6px;
                                      background:white; }
            QTabBar::tab { padding:6px 9px; font-size:11px; }
        """)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(7)
        lay.addWidget(self._build_ribbon())

        self.splitter = QSplitter(Qt.Horizontal)
        self.sidebar = self._build_sidebar()
        self.splitter.addWidget(self.sidebar)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("viewer")
        self.scroll.setWidgetResizable(False)
        self.scroll.setAlignment(Qt.AlignCenter)
        self.scroll.viewport().installEventFilter(self)
        self.scroll.verticalScrollBar().valueChanged.connect(
            lambda _v: QTimer.singleShot(0, self._render_visible_pages))
        self.scroll.horizontalScrollBar().valueChanged.connect(
            lambda _v: QTimer.singleShot(0, self._render_visible_pages))
        self.splitter.addWidget(self.scroll)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([285, 1095])
        lay.addWidget(self.splitter, 1)

        self.status = QLabel()
        self.status.setObjectName("sub")
        lay.addWidget(self.status)

        self._build_thumbnails()
        self._build_bookmarks()
        self._build_shortcuts()
        QTimer.singleShot(0, self._rebuild_canvas)

    # ── بناء الواجهة ─────────────────────────────────────────────────────────
    def _tool(self, text, fn, icon=None, checkable=False, tooltip=""):
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tooltip or text)
        b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon if icon
                             else Qt.ToolButtonTextOnly)
        if icon:
            b.setIcon(make_nav_icon(icon))
            b.setIconSize(QSize(24, 24))
        b.setCheckable(checkable)
        b.setFixedSize(68, 58)      # كل الأزرار بحجم زر الطباعة نفسه
        b.clicked.connect(fn)
        return b

    def _group(self, title, widgets):
        frame = QFrame()
        box = QVBoxLayout(frame)
        box.setContentsMargins(4, 2, 4, 2)
        box.setSpacing(1)
        row = QHBoxLayout()
        row.setSpacing(2)
        for w in widgets:
            row.addWidget(w)
        box.addLayout(row)
        label = QLabel(title)
        label.setObjectName("group")
        label.setAlignment(Qt.AlignCenter)
        box.addWidget(label)
        return frame

    def _separator(self):
        line = QFrame()
        line.setFrameShape(QFrame.VLine)
        line.setStyleSheet("color:#D8D5CC;")
        return line

    def _build_ribbon(self):
        ribbon = QFrame()
        ribbon.setObjectName("ribbon")
        bar = QHBoxLayout(ribbon)
        bar.setContentsMargins(6, 4, 6, 4)
        bar.setSpacing(4)

        self.b_sidebar = self._tool(
            "اللوحة", self._toggle_sidebar, "panel", checkable=True,
            tooltip="إظهار أو إخفاء المصغّرات والفهرس والبحث")
        self.b_sidebar.setChecked(True)
        bar.addWidget(self._group("الملف", [
            self._tool("طباعة", self._print, "print", tooltip="طباعة Ctrl+P"),
            self._tool("معاينة", self._print_preview, "eye",
                       tooltip="معاينة الطباعة"),
            self._tool("تصدير", self._export_current_page, "save",
                       tooltip="تصدير الصفحة الحالية PNG أو JPG"),
            self._tool("خصائص", self._show_properties, "search",
                       tooltip="خصائص المستند"),
            self._tool("خارجيًا", self._open_external, "open",
                       tooltip="فتح في القارئ الافتراضي"),
        ]))
        bar.addWidget(self._separator())

        self.view_buttons = {}
        view_group = QButtonGroup(self)
        view_group.setExclusive(True)
        view_tools = []
        for mode, text in (("continuous", "متصل"), ("single", "صفحة"),
                           ("two_page", "صفحتان")):
            b = self._tool(text, lambda _c=False, m=mode: self._set_view_mode(m),
                           "panel", checkable=True)
            b.setChecked(mode == self.view_mode)
            view_group.addButton(b)
            self.view_buttons[mode] = b
            view_tools.append(b)
        view_tools.append(self.b_sidebar)
        view_tools.append(self._tool("ملء", self._toggle_fullscreen,
                                     "eye", tooltip="ملء الشاشة F11"))
        bar.addWidget(self._group("العرض", view_tools))
        bar.addWidget(self._separator())

        self.b_first = self._tool("الأولى", lambda: self._go_to(0))
        self.b_prev = self._tool("السابق", lambda: self._move(-1))
        self.sp_page = QSpinBox()
        self.sp_page.setRange(1, max(1, len(self.doc)))
        self.sp_page.setFixedSize(68, 58)
        self.sp_page.valueChanged.connect(
            lambda value: self._go_to(value - 1, from_spin=True))
        self.lbl_count = QLabel(f"من {len(self.doc)}")
        self.lbl_count.setFixedSize(68, 58)
        self.lbl_count.setAlignment(Qt.AlignCenter)
        self.b_next = self._tool("التالي", lambda: self._move(1))
        self.b_last = self._tool(
            "الأخيرة", lambda: self._go_to(len(self.doc) - 1))
        nav_row = QWidget()
        nav_lay = QHBoxLayout(nav_row)
        nav_lay.setContentsMargins(0, 0, 0, 0)
        nav_lay.setSpacing(2)
        for w in (self.b_first, self.b_prev, self.sp_page, self.lbl_count,
                  self.b_next, self.b_last):
            nav_lay.addWidget(w)
        bar.addWidget(self._group("التنقل", [nav_row]))
        bar.addWidget(self._separator())

        self.cmb_zoom = QComboBox()
        self.cmb_zoom.setEditable(True)
        self.cmb_zoom.addItems(
            ["ملاءمة العرض", "ملاءمة الصفحة", "50%", "75%", "100%",
             "125%", "150%", "200%", "300%", "400%"])
        self.cmb_zoom.setFixedSize(112, 58)
        self.cmb_zoom.activated.connect(self._zoom_combo_changed)
        self.slider_zoom = QSlider(Qt.Horizontal)
        self.slider_zoom.setRange(25, 400)
        self.slider_zoom.setValue(100)
        self.slider_zoom.setFixedSize(88, 58)
        self.slider_zoom.valueChanged.connect(self._zoom_slider_changed)
        zoom_row = QWidget()
        zoom_lay = QHBoxLayout(zoom_row)
        zoom_lay.setContentsMargins(0, 0, 0, 0)
        zoom_lay.setSpacing(3)
        zoom_lay.addWidget(self._tool("−", lambda: self._zoom_step(0.8)))
        zoom_lay.addWidget(self.slider_zoom)
        zoom_lay.addWidget(self._tool("+", lambda: self._zoom_step(1.25)))
        zoom_lay.addWidget(self.cmb_zoom)
        zoom_lay.addWidget(self._tool("تدوير", self._rotate, "rotate",
                                      tooltip="تدوير عرض الصفحات"))
        bar.addWidget(self._group("التكبير", [zoom_row]))
        bar.addWidget(self._separator())

        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("بحث في نص PDF")
        self.ed_search.setFixedSize(158, 58)
        self.ed_search.returnPressed.connect(self._search)
        search_row = QWidget()
        search_lay = QHBoxLayout(search_row)
        search_lay.setContentsMargins(0, 0, 0, 0)
        search_lay.setSpacing(3)
        search_lay.addWidget(self.ed_search)
        search_lay.addWidget(self._tool("بحث", self._search, "search",
                                        tooltip="بحث Ctrl+F"))
        search_lay.addWidget(self._tool("السابق", lambda: self._search_move(-1)))
        search_lay.addWidget(self._tool("التالي", lambda: self._search_move(1)))
        search_lay.addWidget(self._tool("نسخ", self._copy_page_text,
                                        tooltip="نسخ نص الصفحة الحالية"))
        bar.addWidget(self._group("البحث والأدوات", [search_row]))
        bar.addStretch()
        bar.addWidget(self._tool("إغلاق", self.close, "close"))
        return ribbon

    def _build_sidebar(self):
        tabs = QTabWidget()
        tabs.setMinimumWidth(255)
        tabs.setMaximumWidth(365)

        self.thumbs = QListWidget()
        self.thumbs.setViewMode(QListView.IconMode)
        self.thumbs.setFlow(QListView.TopToBottom)
        self.thumbs.setWrapping(False)
        self.thumbs.setMovement(QListView.Static)
        self.thumbs.setDragDropMode(QAbstractItemView.NoDragDrop)
        self.thumbs.setIconSize(QSize(150, 198))
        self.thumbs.setGridSize(QSize(190, 238))
        self.thumbs.setSpacing(5)
        self.thumbs.currentRowChanged.connect(self._thumb_changed)
        tabs.addTab(self.thumbs, "الصفحات")

        self.bookmarks = QTreeWidget()
        self.bookmarks.setHeaderHidden(True)
        self.bookmarks.itemClicked.connect(self._bookmark_clicked)
        tabs.addTab(self.bookmarks, "الفهرس")

        search_page = QWidget()
        search_lay = QVBoxLayout(search_page)
        self.lbl_search = QLabel("لم يتم البحث بعد.")
        self.lbl_search.setWordWrap(True)
        self.search_list = QListWidget()
        self.search_list.setWordWrap(True)
        self.search_list.itemClicked.connect(self._search_result_clicked)
        search_lay.addWidget(self.lbl_search)
        search_lay.addWidget(self.search_list, 1)
        tabs.addTab(search_page, "نتائج البحث")
        self.sidebar_tabs = tabs
        return tabs

    def _build_shortcuts(self):
        shortcuts = [
            ("Ctrl+P", self._print),
            ("Ctrl+F", self._focus_search),
            ("F11", self._toggle_fullscreen),
            ("Ctrl+0", self._fit_page),
            ("Ctrl+1", lambda: self._set_zoom(1.0)),
            ("Ctrl++", lambda: self._zoom_step(1.25)),
            ("Ctrl+-", lambda: self._zoom_step(0.8)),
            ("Home", lambda: self._go_to(0)),
            ("End", lambda: self._go_to(len(self.doc) - 1)),
        ]
        for key, fn in shortcuts:
            QShortcut(QKeySequence(key), self, activated=fn)
        QShortcut(QKeySequence(Qt.Key_PageDown), self,
                  activated=lambda: self._move(1))
        QShortcut(QKeySequence(Qt.Key_PageUp), self,
                  activated=lambda: self._move(-1))
        QShortcut(QKeySequence(Qt.Key_Left), self,
                  activated=lambda: self._move(1))
        QShortcut(QKeySequence(Qt.Key_Right), self,
                  activated=lambda: self._move(-1))

    # ── المصغّرات والفهرس ────────────────────────────────────────────────────
    def _page_pixmap(self, index, zoom, rotation=None, highlights=True):
        page = self.doc.load_page(index)
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        image = QImage.fromData(pix.tobytes("png"))
        pixmap = QPixmap.fromImage(image)
        if highlights and self.search_results:
            painter = QPainter(pixmap)
            painter.setPen(QPen(QColor("#D97706"), max(1, int(2 * zoom))))
            painter.setBrush(QBrush(QColor(255, 213, 79, 105)))
            for result_index, (page_index, rect, _snippet) in enumerate(
                    self.search_results):
                if page_index != index:
                    continue
                if result_index == self.search_index:
                    painter.setBrush(QBrush(QColor(255, 138, 0, 145)))
                else:
                    painter.setBrush(QBrush(QColor(255, 213, 79, 105)))
                painter.drawRect(QRectF(
                    rect.x0 * zoom, rect.y0 * zoom,
                    rect.width * zoom, rect.height * zoom))
            painter.end()
        rot = self.rotation if rotation is None else rotation
        if rot:
            pixmap = pixmap.transformed(
                QTransform().rotate(rot), Qt.SmoothTransformation)
        return pixmap

    def _build_thumbnails(self):
        for i in range(len(self.doc)):
            page = self.doc.load_page(i)
            zoom = 150 / max(1, page.rect.width)
            item = QListWidgetItem(
                QIcon(self._page_pixmap(i, zoom, rotation=0,
                                        highlights=False)), str(i + 1))
            item.setTextAlignment(Qt.AlignCenter)
            self.thumbs.addItem(item)
        if len(self.doc):
            self.thumbs.setCurrentRow(0)

    def _build_bookmarks(self):
        toc = []
        try:
            toc = self.doc.get_toc(simple=True)
        except Exception:
            toc = []
        if not toc:
            item = QTreeWidgetItem(["لا يوجد فهرس في هذا الملف"])
            item.setDisabled(True)
            self.bookmarks.addTopLevelItem(item)
            return
        stack = []
        for level, title, page_no in toc:
            item = QTreeWidgetItem([title or "بدون عنوان"])
            item.setData(0, Qt.UserRole, max(0, page_no - 1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            if stack:
                stack[-1][1].addChild(item)
            else:
                self.bookmarks.addTopLevelItem(item)
            stack.append((level, item))
        self.bookmarks.expandAll()

    def _thumb_changed(self, row):
        if row >= 0 and row != self.page_index:
            self._go_to(row)

    def _bookmark_clicked(self, item, _column):
        page = item.data(0, Qt.UserRole)
        if page is not None:
            self._go_to(int(page))

    # ── العرض والتكبير ───────────────────────────────────────────────────────
    def _toggle_sidebar(self, checked=True):
        self.sidebar.setVisible(bool(checked))

    def _toggle_fullscreen(self):
        self._fullscreen = not self._fullscreen
        if self._fullscreen:
            self.showFullScreen()
        else:
            self.showNormal()

    def _set_view_mode(self, mode):
        if mode not in self.VIEW_MODES:
            return
        self.view_mode = mode
        self.view_buttons[mode].setChecked(True)
        self._rebuild_canvas(scroll_to_current=True)

    def _page_size(self, index, zoom):
        page = self.doc.load_page(index)
        width, height = page.rect.width * zoom, page.rect.height * zoom
        if self.rotation in (90, 270):
            width, height = height, width
        return QSize(max(1, int(width)), max(1, int(height)))

    def _current_zoom(self):
        if not len(self.doc):
            return 1.0
        page = self.doc.load_page(self.page_index)
        width, height = page.rect.width, page.rect.height
        if self.rotation in (90, 270):
            width, height = height, width
        viewport = self.scroll.viewport().size()
        sidebar_width = self.sidebar.width() if self.sidebar.isVisible() else 0
        available_width = max(200, viewport.width() - 36)
        if self.view_mode == "two_page":
            available_width = max(200, (viewport.width() - 52) / 2)
        if self.zoom_mode == "fit_page":
            return max(0.1, min(available_width / max(1, width),
                                (viewport.height() - 36) / max(1, height)))
        if self.zoom_mode == "fit_width":
            return max(0.1, available_width / max(1, width))
        return self.zoom

    def _make_page_label(self, index, zoom):
        label = QLabel(f"صفحة {index + 1}")
        label.setObjectName("page")
        label.setProperty("class", "page")
        label.setAlignment(Qt.AlignCenter)
        label.setFixedSize(self._page_size(index, zoom))
        label.setStyleSheet(
            "background:white;border:1px solid #55524C;color:#77736A;")
        label.installEventFilter(self)
        self.page_labels[index] = label
        return label

    def _rebuild_canvas(self, scroll_to_current=False):
        if not len(self.doc):
            label = QLabel("ملف PDF بلا صفحات")
            self.scroll.setWidget(label)
            self.status.setText("ملف PDF بلا صفحات")
            return
        zoom = self._current_zoom()
        self.page_labels = {}
        canvas = QWidget()
        canvas.setObjectName("canvas")
        layout = QVBoxLayout(canvas)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(18)
        layout.setAlignment(Qt.AlignHCenter | Qt.AlignTop)

        if self.view_mode == "single":
            indexes = [self.page_index]
            layout.addWidget(self._make_page_label(self.page_index, zoom),
                             alignment=Qt.AlignHCenter)
        elif self.view_mode == "two_page":
            indexes = list(range(len(self.doc)))
            for start in range(0, len(indexes), 2):
                row = QHBoxLayout()
                row.setSpacing(16)
                row.setAlignment(Qt.AlignHCenter)
                for index in indexes[start:start + 2]:
                    row.addWidget(self._make_page_label(index, zoom))
                layout.addLayout(row)
        else:
            indexes = list(range(len(self.doc)))
            for index in indexes:
                layout.addWidget(self._make_page_label(index, zoom),
                                 alignment=Qt.AlignHCenter)
        layout.addStretch()
        self.canvas = canvas
        self.scroll.setWidget(canvas)
        self._sync_controls(zoom)
        QTimer.singleShot(0, self._render_visible_pages)
        if scroll_to_current and self.view_mode != "single":
            QTimer.singleShot(30, lambda: self._scroll_to_page(self.page_index))

    def _render_visible_pages(self):
        if not hasattr(self, "canvas"):
            return
        zoom = self._current_zoom()
        viewport_rect = self.scroll.viewport().rect()
        for index, label in self.page_labels.items():
            if label.property("rendered_zoom") == zoom and label.pixmap():
                continue
            top_left = label.mapTo(self.scroll.viewport(), QPoint(0, 0))
            rect = label.rect().translated(top_left)
            if rect.intersects(viewport_rect.adjusted(0, -500, 0, 500)):
                label.setPixmap(self._page_pixmap(index, zoom))
                label.setProperty("rendered_zoom", zoom)
        self._update_current_from_scroll()

    def _update_current_from_scroll(self):
        if self.view_mode == "single" or not self.page_labels:
            return
        viewport_center = self.scroll.viewport().height() // 2
        best, best_distance = self.page_index, None
        for index, label in self.page_labels.items():
            center = label.mapTo(self.scroll.viewport(),
                                 QPoint(0, label.height() // 2)).y()
            distance = abs(center - viewport_center)
            if best_distance is None or distance < best_distance:
                best, best_distance = index, distance
        if best != self.page_index:
            self.page_index = best
            self._sync_controls(self._current_zoom())

    def _sync_controls(self, zoom=None):
        zoom = self._current_zoom() if zoom is None else zoom
        self.sp_page.blockSignals(True)
        self.sp_page.setValue(self.page_index + 1)
        self.sp_page.blockSignals(False)
        self.thumbs.blockSignals(True)
        self.thumbs.setCurrentRow(self.page_index)
        self.thumbs.blockSignals(False)
        self.b_first.setEnabled(self.page_index > 0)
        self.b_prev.setEnabled(self.page_index > 0)
        self.b_next.setEnabled(self.page_index < len(self.doc) - 1)
        self.b_last.setEnabled(self.page_index < len(self.doc) - 1)
        percent = round(zoom * 100)
        self.slider_zoom.blockSignals(True)
        self.slider_zoom.setValue(min(400, max(25, percent)))
        self.slider_zoom.blockSignals(False)
        self.cmb_zoom.blockSignals(True)
        if self.zoom_mode == "fit_page":
            self.cmb_zoom.setCurrentText("ملاءمة الصفحة")
        elif self.zoom_mode == "fit_width":
            self.cmb_zoom.setCurrentText("ملاءمة العرض")
        else:
            self.cmb_zoom.setCurrentText(f"{percent}%")
        self.cmb_zoom.blockSignals(False)
        mode_text = {"continuous": "عرض متصل", "single": "صفحة واحدة",
                     "two_page": "صفحتان"}[self.view_mode]
        self.status.setText(
            f"صفحة {self.page_index + 1} من {len(self.doc)}  •  "
            f"{mode_text}  •  التكبير {percent}%  •  {os.path.basename(self.path)}")

    def _scroll_to_page(self, index):
        label = self.page_labels.get(index)
        if label:
            self.scroll.ensureWidgetVisible(label, 20, 20)
            QTimer.singleShot(0, self._render_visible_pages)

    def _go_to(self, index, from_spin=False):
        if not len(self.doc):
            return
        self.page_index = min(len(self.doc) - 1, max(0, index))
        if self.view_mode == "single":
            self._rebuild_canvas()
        else:
            self._sync_controls()
            self._scroll_to_page(self.page_index)

    def _move(self, step):
        self._go_to(self.page_index + step)

    def _fit_page(self):
        self.zoom_mode = "fit_page"
        self._rebuild_canvas(scroll_to_current=True)

    def _fit_width(self):
        self.zoom_mode = "fit_width"
        self._rebuild_canvas(scroll_to_current=True)

    def _set_zoom(self, zoom):
        self.zoom_mode = "custom"
        self.zoom = min(4.0, max(0.25, zoom))
        self._rebuild_canvas(scroll_to_current=True)

    def _zoom_step(self, factor):
        self._set_zoom(self._current_zoom() * factor)

    def _zoom_slider_changed(self, value):
        self._set_zoom(value / 100)

    def _zoom_combo_changed(self, _index):
        text = self.cmb_zoom.currentText().strip()
        if text == "ملاءمة الصفحة":
            self._fit_page()
        elif text == "ملاءمة العرض":
            self._fit_width()
        else:
            match = re.search(r"(\d+(?:\.\d+)?)", text)
            if match:
                self._set_zoom(float(match.group(1)) / 100)

    def _rotate(self):
        self.rotation = (self.rotation + 90) % 360
        self._rebuild_canvas(scroll_to_current=True)

    # ── البحث النصي ──────────────────────────────────────────────────────────
    def _focus_search(self):
        self.sidebar.setVisible(True)
        self.b_sidebar.setChecked(True)
        self.ed_search.setFocus()
        self.ed_search.selectAll()

    def _search(self):
        query = self.ed_search.text().strip()
        self.search_results = []
        self.search_index = -1
        self.search_list.clear()
        if not query:
            self.lbl_search.setText("أدخل كلمة للبحث.")
            self._rebuild_canvas(scroll_to_current=True)
            return
        for page_index in range(len(self.doc)):
            page = self.doc.load_page(page_index)
            for rect in page.search_for(query):
                clip = fitz.Rect(
                    max(page.rect.x0, rect.x0 - 90), max(page.rect.y0, rect.y0 - 18),
                    min(page.rect.x1, rect.x1 + 90), min(page.rect.y1, rect.y1 + 18))
                snippet = " ".join(page.get_text("text", clip=clip).split())
                self.search_results.append((page_index, rect, snippet))
                item = QListWidgetItem(
                    f"صفحة {page_index + 1}: {snippet or query}")
                item.setData(Qt.UserRole, len(self.search_results) - 1)
                self.search_list.addItem(item)
        self.sidebar.setVisible(True)
        self.b_sidebar.setChecked(True)
        self.sidebar_tabs.setCurrentIndex(2)
        if self.search_results:
            self.lbl_search.setText(
                f"وجدت {len(self.search_results)} نتيجة عن «{query}».")
            self._search_move(1)
        else:
            self.lbl_search.setText(
                f"لا توجد نتائج عن «{query}». قد تكون الصفحات صورًا ممسوحة بلا نص.")
            self._rebuild_canvas(scroll_to_current=True)

    def _search_move(self, step):
        if not self.search_results:
            return
        self.search_index = (self.search_index + step) % len(self.search_results)
        self.search_list.setCurrentRow(self.search_index)
        page_index = self.search_results[self.search_index][0]
        self.page_index = page_index
        self._rebuild_canvas(scroll_to_current=True)
        self.lbl_search.setText(
            f"النتيجة {self.search_index + 1} من {len(self.search_results)}")

    def _search_result_clicked(self, item):
        index = item.data(Qt.UserRole)
        if index is None:
            return
        self.search_index = int(index) - 1
        self._search_move(1)

    def _copy_page_text(self):
        text = self.doc.load_page(self.page_index).get_text("text").strip()
        if not text:
            QMessageBox.information(
                self, "نسخ", "لا يوجد نص قابل للنسخ في هذه الصفحة.")
            return
        QApplication.clipboard().setText(text)
        self.status.setText(f"تم نسخ نص الصفحة {self.page_index + 1}.")

    # ── التصدير والخصائص ────────────────────────────────────────────────────
    def _export_current_page(self):
        default = os.path.splitext(os.path.basename(self.path))[0]
        filename, selected = QFileDialog.getSaveFileName(
            self, "تصدير الصفحة الحالية",
            f"{default}-page-{self.page_index + 1}.png",
            "PNG (*.png);;JPEG (*.jpg *.jpeg)")
        if not filename:
            return
        pixmap = self._page_pixmap(self.page_index, 300 / 72,
                                   highlights=False)
        fmt = "JPG" if filename.lower().endswith((".jpg", ".jpeg")) else "PNG"
        if not pixmap.save(filename, fmt):
            QMessageBox.warning(self, "تعذّر التصدير",
                                "تعذّر حفظ صورة الصفحة.")
            return
        self.status.setText(f"تم تصدير الصفحة إلى: {filename}")

    def _show_properties(self):
        metadata = self.doc.metadata or {}
        try:
            size = format_bytes(os.path.getsize(self.path))
        except OSError:
            size = "—"
        lines = [
            f"الملف: {os.path.basename(self.path)}",
            f"المسار: {self.path}",
            f"عدد الصفحات: {len(self.doc)}",
            f"الحجم: {size}",
            f"العنوان: {metadata.get('title') or '—'}",
            f"المؤلف: {metadata.get('author') or '—'}",
            f"الموضوع: {metadata.get('subject') or '—'}",
            f"الكلمات المفتاحية: {metadata.get('keywords') or '—'}",
            f"المنشئ: {metadata.get('creator') or '—'}",
            f"المنتج: {metadata.get('producer') or '—'}",
        ]
        QMessageBox.information(self, "خصائص المستند", "\n".join(lines))

    def _open_external(self):
        try:
            open_path(self.path)
        except Exception as e:
            QMessageBox.warning(self, "تعذّر الفتح", str(e))

    # ── أحداث الفأرة والنافذة ────────────────────────────────────────────────
    def eventFilter(self, watched, event):
        if event.type() == QEvent.Wheel and event.modifiers() & Qt.ControlModifier:
            self._zoom_step(1.15 if event.angleDelta().y() > 0 else 0.87)
            return True
        if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPos()
            QApplication.setOverrideCursor(Qt.ClosedHandCursor)
        elif event.type() == QEvent.MouseMove and self._drag_pos is not None:
            delta = event.globalPos() - self._drag_pos
            self._drag_pos = event.globalPos()
            self.scroll.horizontalScrollBar().setValue(
                self.scroll.horizontalScrollBar().value() - delta.x())
            self.scroll.verticalScrollBar().setValue(
                self.scroll.verticalScrollBar().value() - delta.y())
            return True
        elif event.type() == QEvent.MouseButtonRelease:
            self._drag_pos = None
            QApplication.restoreOverrideCursor()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.zoom_mode in ("fit_page", "fit_width"):
            QTimer.singleShot(80, lambda: self._rebuild_canvas(
                scroll_to_current=True))

    # ── الطباعة ──────────────────────────────────────────────────────────────
    def _new_printer(self):
        printer = QPrinter(QPrinter.HighResolution)
        printer.setDocName(os.path.basename(self.path))
        printer.setFromTo(1, len(self.doc))
        return printer

    def _print(self):
        printer = self._new_printer()
        dialog = QPrintDialog(printer, self)
        dialog.setWindowTitle("طباعة المراسلة")
        if dialog.exec_() != QDialog.Accepted:
            return
        self._print_to_printer(printer)

    def _print_preview(self):
        printer = self._new_printer()
        dialog = QPrintPreviewDialog(printer, self)
        dialog.setWindowTitle("معاينة الطباعة")
        dialog.paintRequested.connect(self._print_to_printer)
        dialog.exec_()

    def _print_to_printer(self, printer):
        """يطبع الصفحات المختارة مع ملاءمتها لورقة الطابعة."""
        if not len(self.doc):
            return
        first = printer.fromPage() or 1
        last = printer.toPage() or len(self.doc)
        first = min(len(self.doc), max(1, first))
        last = min(len(self.doc), max(first, last))
        painter = QPainter()
        if not painter.begin(printer):
            QMessageBox.warning(self, "تعذّرت الطباعة",
                                "لم تستجب الطابعة لبدء الطباعة.")
            return
        try:
            painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
            for index in range(first - 1, last):
                if index > first - 1:
                    printer.newPage()
                page_rect = printer.pageRect(QPrinter.DevicePixel)
                dpi = min(300, max(150, printer.resolution()))
                pixmap = self._page_pixmap(index, dpi / 72, highlights=False)
                target = QRectF(page_rect)
                scaled = pixmap.size()
                scaled.scale(target.size().toSize(), Qt.KeepAspectRatio)
                x = target.x() + (target.width() - scaled.width()) / 2
                y = target.y() + (target.height() - scaled.height()) / 2
                painter.drawPixmap(
                    QRectF(x, y, scaled.width(), scaled.height()),
                    pixmap, QRectF(pixmap.rect()))
        finally:
            painter.end()

    def closeEvent(self, event):
        QApplication.restoreOverrideCursor()
        try:
            self.doc.close()
        except Exception:
            pass
        super().closeEvent(event)

def print_pdf_file(parent, path, title=""):
    """طباعة سريعة لملف PDF دون فتح القارئ."""
    doc = fitz.open(path)
    try:
        printer = QPrinter(QPrinter.HighResolution)
        printer.setDocName(title or os.path.basename(path))
        printer.setFromTo(1, len(doc))
        dialog = QPrintDialog(printer, parent)
        dialog.setWindowTitle("طباعة سريعة")
        if dialog.exec_() != QDialog.Accepted:
            return False
        first = min(len(doc), max(1, printer.fromPage() or 1))
        last = min(len(doc), max(first, printer.toPage() or len(doc)))
        painter = QPainter()
        if not painter.begin(printer):
            QMessageBox.warning(parent, "تعذّرت الطباعة",
                                "لم تستجب الطابعة لبدء الطباعة.")
            return False
        try:
            painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
            dpi = min(300, max(150, printer.resolution()))
            for index in range(first - 1, last):
                if index > first - 1:
                    printer.newPage()
                page = doc.load_page(index)
                pix = page.get_pixmap(
                    matrix=fitz.Matrix(dpi / 72, dpi / 72), alpha=False)
                pixmap = QPixmap.fromImage(QImage.fromData(pix.tobytes("png")))
                target = QRectF(printer.pageRect(QPrinter.DevicePixel))
                scaled = pixmap.size()
                scaled.scale(target.size().toSize(), Qt.KeepAspectRatio)
                x = target.x() + (target.width() - scaled.width()) / 2
                y = target.y() + (target.height() - scaled.height()) / 2
                painter.drawPixmap(
                    QRectF(x, y, scaled.width(), scaled.height()),
                    pixmap, QRectF(pixmap.rect()))
        finally:
            painter.end()
        return True
    finally:
        doc.close()

"""
عناصر واجهة مشتركة: حقول التاريخ، جداول، رأس الجدول بفلاتر Excel.
"""

import html
from datetime import date

from PyQt5.QtCore import QDate, QLocale, QPoint, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPolygon, QTextDocument, QTextOption
from PyQt5.QtWidgets import (
    QAbstractItemView, QCheckBox, QDateEdit, QDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMenu, QPushButton, QStyle, QStyledItemDelegate, QStyleOptionHeader,
    QStyleOptionViewItem, QTableWidget, QTableWidgetItem, QToolButton,
    QVBoxLayout, QWidget
)

from repository import normalize_arabic, normalize_arabic_with_map


def opt_date(value=""):
    """حقل تاريخ اختياري: الحد الأدنى يعني (فارغ)."""
    d = QDateEdit()
    d.setCalendarPopup(True)
    d.setDisplayFormat("yyyy-MM-dd")
    d.setLocale(QLocale(QLocale.English))
    d.setMinimumDate(QDate(2000, 1, 1))
    d.setSpecialValueText("—")
    d.setDate(QDate.fromString(value, "yyyy-MM-dd") if value else d.minimumDate())
    return d


def opt_val(d):
    return "" if d.date() == d.minimumDate() else d.date().toString("yyyy-MM-dd")


def with_clear(d):
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    b = QToolButton()
    b.setText("مسح")
    b.clicked.connect(lambda: d.setDate(d.minimumDate()))
    h.addWidget(d, 1)
    h.addWidget(b)
    return w


class Toast(QLabel):
    """إشعار نجاح خفيف يظهر أسفل النافذة ويختفي وحده."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("toast")
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignCenter)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def show_message(self, text, duration=3400):
        self.setText(text)
        self.adjustSize()
        width = min(max(280, self.sizeHint().width()), max(280, self.parent().width() - 48))
        self.setFixedWidth(width)
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()
        self._timer.start(duration)

    def _place(self):
        parent = self.parentWidget()
        if parent is None:
            return
        x = max(12, (parent.width() - self.width()) // 2)
        y = max(12, parent.height() - self.height() - 54)
        self.move(x, y)

    def reposition(self):
        if self.isVisible():
            self._place()


def show_toast(widget, text, duration=3400):
    """يعرض Toast على النافذة الرئيسية التي ينتمي إليها العنصر."""
    window = widget.window() if widget is not None else None
    if window is None:
        return
    toast = getattr(window, "_toast", None)
    if toast is None or toast.parentWidget() is not window:
        toast = Toast(window)
        window._toast = toast
    toast.show_message(text, duration)


def search_highlight_ranges(text, query):
    """مواضع كلمات البحث في النص الأصلي بعد التطبيع العربي."""
    text = str(text or "")
    terms = normalize_arabic(query).split()
    if not text or not terms:
        return []
    normalized, positions = normalize_arabic_with_map(text)
    ranges = []
    for term in terms:
        start = 0
        while True:
            found = normalized.find(term, start)
            if found < 0:
                break
            end = found + len(term)
            original_start = positions[found]
            original_end = positions[end - 1] + 1
            # ضمّ التشكيل أو التطويل الملتصق بنهاية الكلمة إلى التمييز.
            while original_end < len(text) and text[original_end] in "ًٌٍَُِّْٰـ":
                original_end += 1
            ranges.append((original_start, original_end))
            start = found + max(1, len(term))
    ranges.sort()
    merged = []
    for start, end in ranges:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


class SearchHighlightDelegate(QStyledItemDelegate):
    """تمييز كلمات البحث داخل المرسل إليه والموضوع والملاحظة."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.query = ""

    def set_query(self, query):
        self.query = str(query or "").strip()

    def _document(self, text, option, width):
        ranges = search_highlight_ranges(text, self.query)
        if not ranges:
            return None
        parts, pos = [], 0
        for start, end in ranges:
            parts.append(html.escape(text[pos:start]))
            parts.append(
                '<span style="background-color:#FFE58A;color:#1C1C1A;">'
                + html.escape(text[start:end]) + "</span>")
            pos = end
        parts.append(html.escape(text[pos:]))
        body = "".join(parts).replace("\n", "<br>")
        doc = QTextDocument()
        doc.setDefaultFont(option.font)
        text_option = QTextOption(Qt.AlignRight | Qt.AlignVCenter)
        text_option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        text_option.setTextDirection(Qt.RightToLeft)
        doc.setDefaultTextOption(text_option)
        doc.setHtml(f'<div dir="rtl" align="right">{body}</div>')
        doc.setTextWidth(max(30, width))
        return doc

    def paint(self, painter, option, index):
        text = str(index.data(Qt.DisplayRole) or "")
        if not self.query or not search_highlight_ranges(text, self.query):
            super().paint(painter, option, index)
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        icon = opt.icon
        opt.text = ""
        opt.icon = type(icon)()
        widget = opt.widget
        style = widget.style() if widget else None
        if style:
            style.drawControl(QStyle.CE_ItemViewItem, opt, painter, widget)
        rect = QRect(option.rect)
        rect.adjust(10, 5, -10, -5)
        if not icon.isNull():
            icon_rect = QRect(rect.right() - 14, rect.center().y() - 6, 12, 12)
            icon.paint(painter, icon_rect, Qt.AlignCenter)
            rect.adjust(0, 0, -18, 0)
        doc = self._document(text, option, rect.width())
        if doc is None:
            return
        painter.save()
        painter.setClipRect(option.rect)
        y = rect.y() + max(0, (rect.height() - doc.size().height()) / 2)
        painter.translate(rect.x(), y)
        doc.drawContents(painter, QRectF(0, 0, rect.width(), rect.height()))
        painter.restore()

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        text = str(index.data(Qt.DisplayRole) or "")
        if not self.query or option.rect.width() <= 30:
            return size
        width = option.rect.width() - 20
        if not index.data(Qt.DecorationRole) is None:
            width -= 18
        doc = self._document(text, option, width)
        if doc is not None:
            size.setHeight(max(size.height(), int(doc.size().height()) + 12))
        return size


class RefNoEdit(QLineEdit):
    """رقم مراسلة بصيغة رقم/سنة: المؤشر في الجزء الأول والسنة الحالية جاهزة وقابلة للتعديل."""

    def __init__(self, value="", parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LeftToRight)
        self.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.setPlaceholderText(f"11/{date.today().year}")
        self.set_ref(value)

    def set_ref(self, value):
        value = (value or "").strip()
        if not value:
            text = f"/{date.today().year}"
        elif "/" in value:
            text = value
        else:
            text = f"{value}/{date.today().year}"
        self.setText(text)
        self.setCursorPosition(0)

    def value(self):
        text = self.text().strip()
        number, sep, year = text.partition("/")
        if not number.strip():
            return ""
        return f"{number.strip()}/{year.strip()}" if sep and year.strip() else number.strip()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        if self.text().startswith("/"):
            self.setCursorPosition(0)

    def keyPressEvent(self, event):
        text = self.text()
        pos = self.cursorPosition()
        slash = text.find("/")
        if event.text() == "/":
            if slash >= 0:
                self.setCursorPosition(slash + 1)
            return
        if event.key() == Qt.Key_Backspace and slash >= 0 and pos == slash + 1:
            self.setCursorPosition(slash)
            return
        if event.key() == Qt.Key_Delete and slash >= 0 and pos == slash:
            return
        if event.text() and not event.text().isdigit() \
                and event.key() not in (Qt.Key_Backspace, Qt.Key_Delete,
                                        Qt.Key_Left, Qt.Key_Right, Qt.Key_Home,
                                        Qt.Key_End, Qt.Key_Tab, Qt.Key_Backtab):
            return
        super().keyPressEvent(event)


def make_table(headers):
    t = QTableWidget()
    t.setLayoutDirection(Qt.RightToLeft)
    t.setWordWrap(True)
    t.setColumnCount(len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.verticalHeader().setVisible(False)
    t.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    t.horizontalHeader().setStretchLastSection(True)
    return t


def item(text, center=False):
    it = QTableWidgetItem(str(text))
    it.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)  # يمين في RTL
    return it


def sel_id(table):
    rows = table.selectionModel().selectedRows()
    r = rows[0].row() if rows else table.currentRow()
    return table.item(r, 0).data(Qt.UserRole) if r >= 0 and table.item(r, 0) else None


class ExcelFilterHeader(QHeaderView):
    """رأس جدول بزر تصفية صغير، والترتيب للتواريخ فقط، وقائمة سياق للحذف."""
    filter_clicked = pyqtSignal(int)
    clear_sort_requested = pyqtSignal()
    clear_filter_requested = pyqtSignal(int)
    columns_menu_requested = pyqtSignal(QPoint)

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.filter_columns = set()
        self.active_filters = set()
        self.sortable_columns = set()
        self.centered_columns = set()
        self.setSectionsClickable(True)
        self.setHighlightSections(False)
        # AlignLeft تعني جهة البداية، وهي اليمين في الواجهة العربية RTL
        self.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.setMinimumHeight(52)

    def _button_rect(self, logical_index):
        x = self.sectionViewportPosition(logical_index)
        return QRect(x + 5, (self.height() - 18) // 2, 18, 18)

    def paintSection(self, painter, rect, logical_index):
        # خلفية القسم ثم عنوان ملتف wrap حتى لا يزيد العرض الإجمالي
        option = QStyleOptionHeader()
        self.initStyleOption(option)
        option.rect = rect
        option.section = logical_index
        option.text = ""
        self.style().drawControl(QStyle.CE_HeaderSection, option, painter, self)
        label = self.model().headerData(logical_index, Qt.Horizontal) or ""
        text_rect = QRect(rect)
        text_rect.adjust(28 if logical_index in self.filter_columns else 6, 3, -8, -3)
        painter.save()
        painter.setClipping(False)
        painter.setPen(QColor("#5F5E5A"))
        painter.setFont(self.font())
        alignment = (Qt.AlignCenter if logical_index in self.centered_columns
                     else Qt.AlignLeft | Qt.AlignVCenter)
        painter.drawText(text_rect, alignment | Qt.TextWordWrap, str(label))
        if self.sortIndicatorSection() == logical_index:
            cx = rect.x() + rect.width() - 7
            cy = rect.center().y()
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#534AB7"))
            if self.sortIndicatorOrder() == Qt.AscendingOrder:
                points = [QPoint(cx - 3, cy + 2), QPoint(cx + 3, cy + 2), QPoint(cx, cy - 3)]
            else:
                points = [QPoint(cx - 3, cy - 2), QPoint(cx + 3, cy - 2), QPoint(cx, cy + 3)]
            painter.drawPolygon(QPolygon(points))
        painter.restore()
        if logical_index not in self.filter_columns:
            return
        button = QRect(rect.x() + 5, rect.y() + (rect.height() - 18) // 2, 18, 18)
        active = logical_index in self.active_filters
        painter.save()
        painter.setClipping(False)   # رسم القسم الأساسي قد يترك منطقة قص فارغة
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QColor("#534AB7" if active else "#C8C6BC"))
        painter.setBrush(QColor("#534AB7" if active else "#FFFFFF"))
        painter.drawRoundedRect(button, 4, 4)
        # سهم صغير مرسوم بدقة بدل حرف كبير
        cx, cy = button.center().x(), button.center().y()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#FFFFFF" if active else "#534AB7"))
        painter.drawPolygon(QPolygon([
            QPoint(cx - 3, cy - 2), QPoint(cx + 4, cy - 2), QPoint(cx, cy + 3)]))
        painter.restore()

    def mousePressEvent(self, event):
        logical_index = self.logicalIndexAt(event.pos())
        if (logical_index in self.filter_columns
                and self._button_rect(logical_index).contains(event.pos())):
            self.filter_clicked.emit(logical_index)
            event.accept()
            return
        super().mousePressEvent(event)

    def contextMenuEvent(self, event):
        logical_index = self.logicalIndexAt(event.pos())
        if logical_index < 0:
            return
        menu = QMenu(self)
        menu.setLayoutDirection(Qt.RightToLeft)
        act_sort = menu.addAction("حذف الترتيب")
        act_sort.setEnabled(self.sortIndicatorSection() >= 0)
        act_sort.triggered.connect(self.clear_sort_requested.emit)
        act_filter = menu.addAction("حذف الفلتر")
        act_filter.setEnabled(logical_index in self.active_filters)
        act_filter.triggered.connect(
            lambda _checked=False, col=logical_index:
            self.clear_filter_requested.emit(col))
        menu.addSeparator()
        act_columns = menu.addAction("إظهار / إخفاء الأعمدة")
        act_columns.triggered.connect(
            lambda _checked=False, pos=event.globalPos():
            self.columns_menu_requested.emit(pos))
        menu.exec_(event.globalPos())


class HeaderFilterPopup(QDialog):
    """قائمة تصفية متعددة الاختيار مثل Excel، بحث وتحديد الكل وعدّاد اختيار."""

    def __init__(self, parent, title, options, selected):
        super().__init__(parent, Qt.Popup)
        self.setObjectName("filterPopup")
        self.setWindowTitle(title)
        self.setLayoutDirection(Qt.RightToLeft)
        self.setMinimumWidth(320)
        self.options = options
        self._syncing = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        head = QHBoxLayout()
        lbl_title = QLabel(title)
        lbl_title.setObjectName("filterTitle")
        head.addWidget(lbl_title, 1)
        self.lbl_count = QLabel()
        self.lbl_count.setObjectName("filterCount")
        head.addWidget(self.lbl_count)
        lay.addLayout(head)

        self.search = QLineEdit()
        self.search.setPlaceholderText("بحث في القيم...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter_items)
        self.search.returnPressed.connect(self._apply)
        lay.addWidget(self.search)

        self.chk_all = QCheckBox("(تحديد الكل)")
        self.chk_all.setTristate(True)
        self.chk_all.stateChanged.connect(self._all_changed)
        lay.addWidget(self.chk_all)

        self.list = QListWidget()
        self.list.setObjectName("filterList")
        self.list.setMaximumHeight(300)
        self.list.setAlternatingRowColors(False)
        for value, label in options:
            it = QListWidgetItem(label)
            it.setData(Qt.UserRole, value)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if value in selected else Qt.Unchecked)
            it.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            self.list.addItem(it)
        self.list.itemChanged.connect(self._sync_state)
        self.list.itemDoubleClicked.connect(self._toggle_item)
        lay.addWidget(self.list)

        self.lbl_error = QLabel("")
        self.lbl_error.setStyleSheet("color:#A32D2D;")
        self.lbl_error.hide()
        lay.addWidget(self.lbl_error)

        row = QHBoxLayout()
        b_clear = QPushButton("مسح التصفية")
        b_clear.setObjectName("filterClear")
        b_clear.clicked.connect(self._clear_filter)
        row.addWidget(b_clear)
        row.addStretch()
        b_cancel = QPushButton("إلغاء")
        b_cancel.clicked.connect(self.reject)
        row.addWidget(b_cancel)
        b_apply = QPushButton("تطبيق")
        b_apply.setObjectName("primary")
        b_apply.setDefault(True)
        b_apply.clicked.connect(self._apply)
        row.addWidget(b_apply)
        lay.addLayout(row)

        self._sync_state()
        self.search.setFocus()

    def _visible_items(self):
        return [self.list.item(i) for i in range(self.list.count())
                if not self.list.item(i).isHidden()]

    def _filter_items(self, text):
        text = text.strip().casefold()
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(bool(text) and text not in it.text().casefold())
        self._sync_state()

    def _all_changed(self, state):
        if self._syncing:
            return
        if state == Qt.PartiallyChecked:
            return
        self._syncing = True
        for it in self._visible_items():
            it.setCheckState(Qt.Checked if state == Qt.Checked else Qt.Unchecked)
        self._syncing = False
        self._sync_state()

    def _toggle_item(self, item):
        item.setCheckState(Qt.Unchecked if item.checkState() == Qt.Checked
                           else Qt.Checked)

    def _clear_filter(self):
        self._syncing = True
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(Qt.Checked)
        self._syncing = False
        self.accept()       # تحديد كل القيم يعني بلا تصفية

    def _sync_state(self, *_):
        if self._syncing:
            return
        visible = self._visible_items()
        checked_visible = sum(it.checkState() == Qt.Checked for it in visible)
        self._syncing = True
        if visible and checked_visible == len(visible):
            self.chk_all.setCheckState(Qt.Checked)
        elif checked_visible == 0:
            self.chk_all.setCheckState(Qt.Unchecked)
        else:
            self.chk_all.setCheckState(Qt.PartiallyChecked)
        self._syncing = False
        self.lbl_count.setText(f"{len(self.selected_values())} من {len(self.options)} محددة")
        self.lbl_error.hide()

    def selected_values(self):
        return {self.list.item(i).data(Qt.UserRole)
                for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.Checked}

    def _apply(self):
        if not self.selected_values():
            self.lbl_error.setText("اختر قيمة واحدة على الأقل، أو اضغط «مسح التصفية».")
            self.lbl_error.show()
            return
        self.accept()

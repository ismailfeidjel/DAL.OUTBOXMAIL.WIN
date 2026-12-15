"""
صفحات الإدارة: المرسل إليهم، المصالح، الإحصائيات، الإعدادات.
"""

import os
import sqlite3
from datetime import date, datetime, timedelta
from math import ceil

from PyQt5.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QBrush, QColor, QPainter, QPixmap
from PyQt5.QtWidgets import (
    QAbstractButton, QButtonGroup, QComboBox, QDialog, QFileDialog, QFrame,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QProgressBar,
    QPushButton, QScrollArea, QVBoxLayout, QWidget
)

import paths
from config import APP_NAME, MONTHS_AR, SCAN_DEFAULTS, SEED_SAMPLE, SIMULATE_SCANNER
from database import db, get_setting
from importer import import_senders, read_sender_import_file
from paths import archive_disk_info, format_bytes, open_path, safe_name
from repository import (
    TRASH_DAYS, add_dept, add_sender, list_trash, permanently_delete_mail,
    purge_expired_trash, rename_sender_folder, restore_mail
)
from ui.dialogs import DeptDialog, SenderDialog
from ui.icons import make_nav_icon
from ui.widgets import item, make_table, sel_id, show_toast


class SendersPage(QWidget):
    changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        bar = QHBoxLayout()
        for text, fn, name in [("إضافة مرسل إليه", self.add, "primary"), ("تعديل", self.edit, ""),
                               ("استيراد Excel/CSV", self.import_file, ""),
                               ("إيقاف / تفعيل", self.toggle, ""), ("حذف", self.delete, "danger")]:
            b = QPushButton(text)
            if name:
                b.setObjectName(name)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch()
        lay.addLayout(bar)
        self.t = make_table(["الاسم", "التصنيف", "الهاتف", "العنوان", "المراسلات", "الحالة"])
        self.t.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.t.doubleClicked.connect(self.edit)
        lay.addWidget(self.t)

    def refresh(self):
        with db() as c:
            has_mr = c.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name='mail_recipients'").fetchone()
            count_sql = (
                "(SELECT COUNT(*) FROM mail_recipients mr JOIN mail m "
                "ON m.id=mr.mail_id WHERE mr.sender_id=s.id "
                "AND (m.deleted_at IS NULL OR m.deleted_at=''))" if has_mr else
                "(SELECT COUNT(*) FROM mail WHERE sender_id=s.id "
                "AND (deleted_at IS NULL OR deleted_at=''))")
            rows = c.execute(
                f"SELECT s.*, {count_sql} AS n FROM senders s "
                "ORDER BY s.category, s.name").fetchall()
        self.t.setRowCount(len(rows))
        for r, s in enumerate(rows):
            cells = [item(s["name"]), item(s["category"], True), item(s["phone"]),
                     item(s["address"]), item(s["n"], True),
                     item("فعّالة" if s["active"] else "موقوفة", True)]
            for c, it in enumerate(cells):
                self.t.setItem(r, c, it)
            self.t.item(r, 0).setData(Qt.UserRole, s["id"])
            self.t.item(r, 0).setData(Qt.UserRole + 1, s["n"])
            if not s["active"]:
                for c in range(6):
                    self.t.item(r, c).setForeground(QBrush(QColor("#A8A7A0")))

    def _row(self, sid):
        with db() as c:
            return c.execute("SELECT * FROM senders WHERE id=?", (sid,)).fetchone()

    def add(self):
        d = SenderDialog(self)
        if d.exec_() == QDialog.Accepted:
            add_sender(d.values())
            self.refresh()
            self.changed.emit()
            show_toast(self, "تمت إضافة المرسل إليه.")

    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "استيراد جهات", "", "Excel/CSV (*.xlsx *.xlsm *.csv)")
        if not path:
            return
        try:
            rows = read_sender_import_file(path)
        except Exception as e:
            QMessageBox.warning(self, "تعذّر الاستيراد", str(e))
            return
        if QMessageBox.question(
                self, "تأكيد الاستيراد",
                f"تم العثور على {len(rows)} مرسل إليه في الملف.\n"
                "ستُتخطى الأسماء المكررة. هل تتابع؟",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
            return
        summary = import_senders(rows)
        self.refresh()
        self.changed.emit()
        message = (f"تمت إضافة {summary['added']} مرسل إليه، وتخطي {summary['skipped']} مكررة.")
        if summary["similar"]:
            message += f"\nتنبيه: {summary['similar']} اسم مشابه جدًا لاسم موجود."
        if summary["errors"]:
            message += "\n\nأخطاء:\n" + "\n".join(summary["errors"][:8])
        if summary["similar"] or summary["errors"]:
            QMessageBox.information(self, "نتيجة الاستيراد", message)
        else:
            show_toast(self, message)

    def edit(self):
        sid = sel_id(self.t)
        if sid is None:
            return
        old = self._row(sid)
        d = SenderDialog(self, old)
        if d.exec_() != QDialog.Accepted:
            return
        v = d.values()
        if v["name"] != old["name"] and QMessageBox.question(
                self, "تأكيد", "سيُعاد تسمية مجلد المرسل إليه وتحديث مسارات ملفاته. هل تتابع؟",
                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        err = rename_sender_folder(sid, old["name"], v["name"]) if v["name"] != old["name"] else None
        if err:
            QMessageBox.warning(self, "تعذّر التعديل", err)
            return
        with db() as c:
            c.execute("UPDATE senders SET name=?,category=?,address=?,phone=?,notes=? WHERE id=?",
                      (v["name"], v["category"], v["address"], v["phone"], v["notes"], sid))
        self.refresh()
        self.changed.emit()
        show_toast(self, "تم حفظ تعديلات المرسل إليه.")

    def toggle(self):
        sid = sel_id(self.t)
        if sid is not None:
            with db() as c:
                c.execute("UPDATE senders SET active=1-active WHERE id=?", (sid,))
            self.refresh()
            self.changed.emit()
            show_toast(self, "تم تحديث حالة المرسل إليه.")

    def delete(self):
        sid = sel_id(self.t)
        if sid is None:
            return
        with db() as c:
            linked = c.execute("SELECT COUNT(*) AS n FROM mail WHERE sender_id=?",
                               (sid,)).fetchone()["n"]
            if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                         "AND name='mail_recipients'").fetchone():
                linked = max(linked, c.execute(
                    "SELECT COUNT(*) AS n FROM mail_recipients WHERE sender_id=?",
                    (sid,)).fetchone()["n"])
        if linked > 0:
            QMessageBox.information(self, "لا يمكن الحذف",
                                    "هذا المرسل إليه مرتبط بمراسلات، ولا تُحذف.\nيمكنك إيقافها بزر «إيقاف / تفعيل».")
            return
        if QMessageBox.question(self, "تأكيد الحذف", "هل تريد حذف هذا المرسل إليه؟",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            old = self._row(sid)
            with db() as c:
                c.execute("DELETE FROM senders WHERE id=?", (sid,))
            try:
                os.rmdir(os.path.join(
                    paths.ROOT, old["folder_name"] or safe_name(old["name"])))  # فقط إن كان فارغًا
            except OSError:
                pass
            self.refresh()
            self.changed.emit()
            show_toast(self, "تم حذف المرسل إليه.")


class DeptsPage(QWidget):
    changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        bar = QHBoxLayout()
        for text, fn, name in [("إضافة مصلحة", self.add, "primary"), ("تعديل", self.edit, ""),
                               ("إيقاف / تفعيل", self.toggle, ""), ("حذف", self.delete, "danger")]:
            b = QPushButton(text)
            if name:
                b.setObjectName(name)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch()
        lay.addLayout(bar)
        self.t = make_table(["المصلحة", "الهاتف", "العنوان", "المراسلات", "الحالة"])
        self.t.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.t.doubleClicked.connect(self.edit)
        lay.addWidget(self.t)

    def refresh(self):
        with db() as c:
            rows = c.execute("SELECT d.*, (SELECT COUNT(*) FROM mail WHERE dept_id=d.id "
                             "AND (deleted_at IS NULL OR deleted_at='')) AS n "
                             "FROM departments d ORDER BY d.name").fetchall()
        self.t.setRowCount(len(rows))
        for r, d in enumerate(rows):
            for c, it in enumerate([item(d["name"]), item(d["phone"]), item(d["address"]),
                                    item(d["n"], True),
                                    item("فعّالة" if d["active"] else "موقوفة", True)]):
                self.t.setItem(r, c, it)
            self.t.item(r, 0).setData(Qt.UserRole, d["id"])
            self.t.item(r, 0).setData(Qt.UserRole + 1, d["n"])
            if not d["active"]:
                for c in range(5):
                    self.t.item(r, c).setForeground(QBrush(QColor("#A8A7A0")))

    def _row(self, did):
        with db() as c:
            return c.execute("SELECT * FROM departments WHERE id=?", (did,)).fetchone()

    def _save(self, fn):
        try:
            fn()
        except sqlite3.IntegrityError:
            QMessageBox.warning(self, "اسم مكرر", "توجد مصلحة بهذا الاسم مسبقًا.")
            return
        self.refresh()
        self.changed.emit()
        show_toast(self, "تم الحفظ.")

    def add(self):
        d = DeptDialog(self)
        if d.exec_() == QDialog.Accepted:
            v = d.values()
            self._save(lambda: add_dept(v["name"], v["address"], v["phone"], v["notes"]))

    def edit(self):
        did = sel_id(self.t)
        if did is None:
            return
        d = DeptDialog(self, self._row(did))
        if d.exec_() != QDialog.Accepted:
            return
        v = d.values()

        def go():
            with db() as c:
                c.execute("UPDATE departments SET name=?,address=?,phone=?,notes=? WHERE id=?",
                          (v["name"], v["address"], v["phone"], v["notes"], did))
        self._save(go)

    def toggle(self):
        did = sel_id(self.t)
        if did is not None:
            def go():
                with db() as c:
                    c.execute("UPDATE departments SET active=1-active WHERE id=?", (did,))
            self._save(go)

    def delete(self):
        did = sel_id(self.t)
        if did is None:
            return
        with db() as c:
            linked = c.execute("SELECT COUNT(*) AS n FROM mail WHERE dept_id=?",
                               (did,)).fetchone()["n"]
        if linked > 0:
            QMessageBox.information(self, "لا يمكن الحذف",
                                    "هذه المصلحة مرتبطة بمراسلات.\nيمكنك إيقافها بدل حذفها.")
            return
        if QMessageBox.question(self, "تأكيد الحذف", "هل تريد حذف هذه المصلحة؟",
                                QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) != QMessageBox.Yes:
            return

        def go():
            with db() as c:
                c.execute("DELETE FROM departments WHERE id=?", (did,))
        self._save(go)


class TrashPage(QWidget):
    """سلة محذوفات المراسلات: استعادة أو حذف نهائي، وتنظيف تلقائي بعد 30 يومًا."""

    changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.lbl_info = QLabel(f"تُحذف المراسلات نهائيًا بعد {TRASH_DAYS} يومًا من نقلها إلى السلة.")
        self.lbl_info.setObjectName("sub")
        bar.addWidget(self.lbl_info)
        bar.addStretch()
        for text, fn, name in [("استعادة", self.restore, "primary"),
                               ("حذف نهائي", self.delete_forever, "danger"),
                               ("إفراغ السلة", self.empty, "")]:
            b = QPushButton(text)
            if name:
                b.setObjectName(name)
            b.clicked.connect(fn)
            bar.addWidget(b)
        lay.addLayout(bar)
        self.t = make_table(["الرقم", "المرسل إليه", "الموضوع", "تاريخ الحذف", "المتبقي"])
        self.t.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        for column, width in ((0, 90), (1, 220), (3, 175), (4, 95)):
            self.t.setColumnWidth(column, width)
        self.t.doubleClicked.connect(self.restore)
        lay.addWidget(self.t)

    def refresh(self):
        purge_expired_trash()
        rows = list_trash()
        now = datetime.now()
        self.t.setRowCount(len(rows))
        for r, m in enumerate(rows):
            try:
                deleted = datetime.fromisoformat(m["deleted_at"])
                remaining = max(0, ceil(
                    (deleted + timedelta(days=TRASH_DAYS) - now).total_seconds() / 86400))
                remaining_text = f"{remaining} يوم" if remaining else "اليوم"
                deleted_text = deleted.strftime("%Y-%m-%d %H:%M")
            except (TypeError, ValueError):
                deleted_text, remaining_text = m["deleted_at"] or "—", "—"
            cells = [item(f"{m['seq']}/{m['year']}", True), item(m["senders"] or m["sender"]),
                     item(m["subject"]), item(deleted_text, True),
                     item(remaining_text, True)]
            for c, it in enumerate(cells):
                self.t.setItem(r, c, it)
            self.t.item(r, 0).setData(Qt.UserRole, m["id"])

    def _selected(self):
        mail_id = sel_id(self.t)
        if mail_id is None:
            return None
        return next((m for m in list_trash() if m["id"] == mail_id), None)

    def restore(self, *_):
        m = self._selected()
        if not m:
            return
        try:
            restore_mail(m["id"])
        except Exception as e:
            QMessageBox.warning(self, "تعذّرت الاستعادة", str(e))
            return
        self.refresh()
        self.changed.emit()
        show_toast(self, f"تمت استعادة المراسلة {m['seq']}/{m['year']}.")

    def delete_forever(self):
        m = self._selected()
        if not m:
            return
        if QMessageBox.question(
                self, "حذف نهائي",
                f"حذف المراسلة {m['seq']}/{m['year']} وملفها نهائيًا؟\nلا يمكن التراجع.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            permanently_delete_mail(m["id"])
        except Exception as e:
            QMessageBox.warning(self, "تعذّر الحذف النهائي", str(e))
            return
        self.refresh()
        self.changed.emit()
        show_toast(self, "تم الحذف نهائيًا.")

    def empty(self):
        rows = list_trash()
        if not rows:
            return
        if QMessageBox.question(
                self, "إفراغ السلة",
                f"حذف {len(rows)} مراسلة وملفاتها نهائيًا؟\nلا يمكن التراجع.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        errors = []
        for m in rows:
            try:
                permanently_delete_mail(m["id"])
            except Exception as e:
                errors.append(str(e))
        self.refresh()
        self.changed.emit()
        if errors:
            QMessageBox.warning(self, "تعذّر حذف بعض المراسلات", "\n".join(errors[:8]))
        else:
            show_toast(self, "تم إفراغ سلة المحذوفات.")


class StatsPage(QWidget):
    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("السنة:"))
        self.cmb_year = QComboBox()
        self.cmb_year.currentIndexChanged.connect(self._load)
        top.addWidget(self.cmb_year)
        top.addStretch()
        lay.addLayout(top)
        row = QHBoxLayout()
        self.lbl = {}
        for key in ("total", "recipients", "depts"):
            self.lbl[key] = QLabel()
            self.lbl[key].setObjectName("stat")
            self.lbl[key].setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            row.addWidget(self.lbl[key])
        lay.addLayout(row)
        body = QHBoxLayout()
        self.t_month = make_table(["الشهر", "العدد", ""])
        self.t_month.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.t_top = make_table(["أكثر المرسل إليهم", "العدد"])
        self.t_top.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        body.addWidget(self.t_month, 3)
        body.addWidget(self.t_top, 2)
        lay.addLayout(body, 1)

    def refresh(self):
        with db() as c:
            years = [r["year"] for r in c.execute(
                "SELECT DISTINCT year FROM mail "
                "WHERE deleted_at IS NULL OR deleted_at='' ORDER BY year DESC")]
        years = years or [date.today().year]
        cur = self.cmb_year.currentData()
        self.cmb_year.blockSignals(True)
        self.cmb_year.clear()
        for y in years:
            self.cmb_year.addItem(str(y), y)
        i = self.cmb_year.findData(cur)
        self.cmb_year.setCurrentIndex(max(0, i))
        self.cmb_year.blockSignals(False)
        self._load()

    def _load(self):
        y = self.cmb_year.currentData()
        if y is None:
            return
        active = "(m.deleted_at IS NULL OR m.deleted_at='')"
        with db() as c:
            total = c.execute(
                f"SELECT COUNT(*) AS n FROM mail m WHERE m.year=? AND {active}",
                (y,)).fetchone()["n"]
            has_mr = c.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name='mail_recipients'").fetchone()
            if has_mr:
                recipients = c.execute(
                    "SELECT COUNT(DISTINCT mr.sender_id) AS n FROM mail m "
                    "JOIN mail_recipients mr ON mr.mail_id=m.id "
                    f"WHERE m.year=? AND {active}", (y,)).fetchone()["n"]
                top = c.execute(
                    "SELECT s.name, COUNT(*) AS n FROM mail m "
                    "JOIN mail_recipients mr ON mr.mail_id=m.id "
                    "JOIN senders s ON s.id=mr.sender_id "
                    f"WHERE m.year=? AND {active} "
                    "GROUP BY s.id ORDER BY n DESC LIMIT 8", (y,)).fetchall()
            else:
                recipients = c.execute(
                    f"SELECT COUNT(DISTINCT m.sender_id) AS n FROM mail m "
                    f"WHERE m.year=? AND {active}", (y,)).fetchone()["n"]
                top = c.execute(
                    "SELECT s.name, COUNT(*) AS n FROM mail m "
                    "JOIN senders s ON s.id=m.sender_id "
                    f"WHERE m.year=? AND {active} "
                    "GROUP BY s.id ORDER BY n DESC LIMIT 8", (y,)).fetchall()
            depts = c.execute(
                f"SELECT COUNT(DISTINCT m.dept_id) AS n FROM mail m "
                f"WHERE m.year=? AND {active} AND m.dept_id IS NOT NULL",
                (y,)).fetchone()["n"]
            mon = {int(r["m"]): r["n"] for r in c.execute(
                "SELECT substr(received_date,6,2) AS m, COUNT(*) AS n FROM mail "
                "WHERE year=? AND (deleted_at IS NULL OR deleted_at='') "
                "GROUP BY m", (y,))}
        self.lbl["total"].setText(f"المراسلات\n{total}")
        self.lbl["recipients"].setText(f"المرسل إليهم\n{recipients}")
        self.lbl["depts"].setText(f"المصالح\n{depts}")
        mx = max(mon.values()) if mon else 1
        self.t_month.setRowCount(12)
        for m in range(12):
            self.t_month.setItem(m, 0, item(MONTHS_AR[m]))
            self.t_month.setItem(m, 1, item(mon.get(m + 1, 0), True))
            bar = QProgressBar()
            bar.setRange(0, mx)
            bar.setValue(mon.get(m + 1, 0))
            bar.setTextVisible(False)
            self.t_month.setCellWidget(m, 2, bar)
        self.t_top.setRowCount(len(top))
        for r, t in enumerate(top):
            self.t_top.setItem(r, 0, item(t["name"]))
            self.t_top.setItem(r, 1, item(t["n"], True))


class _Switch(QAbstractButton):
    """مفتاح تشغيل بشكل عصري. الحالة محلية إلى أن تُربط الإعدادات لاحقًا."""

    def __init__(self, checked=False):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(46, 26)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#534AB7" if self.isChecked() else "#D3D1C7"))
        painter.drawRoundedRect(0, 3, 46, 20, 10, 10)
        painter.setBrush(QColor("#FFFFFF"))
        # الواجهة من اليمين: التشغيل يحرّك القرص نحو البداية
        knob_x = 2 if self.isChecked() else 24
        painter.drawEllipse(knob_x, 2, 20, 20)
        painter.end()


class _ThemeCard(QFrame):
    def __init__(self, key, title, mode):
        super().__init__()
        self.key = key
        self.mode = mode
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(168, 108)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 8)
        lay.setSpacing(6)
        self.preview = QLabel()
        self.preview.setFixedHeight(62)
        self.preview.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.caption = QLabel(title)
        self.caption.setObjectName("themeCaption")
        self.caption.setAlignment(Qt.AlignCenter)
        self.caption.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.preview)
        lay.addWidget(self.caption)
        self.set_selected(False)

    def set_selected(self, selected):
        self.setObjectName("themeOn" if selected else "themeOff")
        self.style().unpolish(self)
        self.style().polish(self)
        self.preview.setPixmap(self._preview(selected))

    def _preview(self, selected):
        pix = QPixmap(148, 62)
        if self.mode == "dark":
            bg, panel, accent = QColor("#242422"), QColor("#343430"), QColor("#7A72D6")
        elif self.mode == "system":
            bg, panel, accent = QColor("#EEEDFE"), QColor("#FFFFFF"), QColor("#534AB7")
        else:
            bg, panel, accent = QColor("#F7F6F3"), QColor("#FFFFFF"), QColor("#534AB7")
        pix.fill(bg)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(accent)
        painter.drawRoundedRect(8, 8, 36, 46, 6, 6)
        painter.setBrush(panel)
        painter.drawRoundedRect(50, 8, 90, 14, 4, 4)
        painter.drawRoundedRect(50, 28, 90, 26, 4, 4)
        if selected:
            painter.setBrush(QColor("#FFFFFF"))
            painter.drawEllipse(18, 26, 12, 12)
        painter.end()
        return pix

    def mousePressEvent(self, event):
        self.parent().theme_picked(self.key)
        super().mousePressEvent(event)


class SettingsPage(QWidget):
    password_requested = pyqtSignal()
    migration_requested = pyqtSignal()

    def __init__(self):
        super().__init__()
        self._anchors = {}
        self._nav_btns = {}
        self._search_items = []
        self._order = []
        self._scroll_lock = False
        self._theme_cards = {}
        self._theme = "light"

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)
        root.addWidget(self._build_hero())

        search_box = QFrame()
        search_box.setObjectName("searchBox")
        search_lay = QHBoxLayout(search_box)
        search_lay.setContentsMargins(12, 4, 12, 4)
        search_icon = QLabel()
        search_icon.setPixmap(make_nav_icon("search").pixmap(QSize(18, 18)))
        self.search = QLineEdit()
        self.search.setObjectName("settingsSearch")
        self.search.setPlaceholderText("ابحث في الإعدادات: مسار، كلمة السر، الماسح، المظهر…")
        self.search.textChanged.connect(self._apply_search)
        search_lay.addWidget(search_icon)
        search_lay.addWidget(self.search, 1)
        root.addWidget(search_box)

        self.notice = QLabel("")
        self.notice.setObjectName("settingsNotice")
        self.notice.setWordWrap(True)
        self.notice.hide()
        root.addWidget(self.notice)

        body = QHBoxLayout()
        body.setSpacing(14)
        body.addWidget(self._build_nav())
        body.addWidget(self._build_content(), 1)
        root.addLayout(body, 1)
        self.refresh()

    def _build_hero(self):
        hero = QFrame()
        hero.setObjectName("settingsHero")
        lay = QHBoxLayout(hero)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(18)
        text = QVBoxLayout()
        text.setSpacing(4)
        title = QLabel("الإعدادات")
        title.setObjectName("settingsHeroTitle")
        sub = QLabel("مكان واحد لمسار الأرشيف، النسخ الاحتياطي، المسح، الأمان، ومظهر البرنامج.")
        sub.setObjectName("settingsHeroSub")
        sub.setWordWrap(True)
        text.addWidget(title)
        text.addWidget(sub)
        text.addStretch()
        lay.addLayout(text, 1)
        stats = QHBoxLayout()
        stats.setSpacing(10)
        self.stat_mail = self._stat_chip("0", "مراسلة")
        self.stat_senders = self._stat_chip("0", "مرسل إليه")
        self.stat_backup = self._stat_chip("—", "آخر نسخة")
        for chip in (self.stat_mail, self.stat_senders, self.stat_backup):
            stats.addWidget(chip)
        lay.addLayout(stats)
        return hero

    def _stat_chip(self, value, caption):
        chip = QFrame()
        chip.setObjectName("heroStat")
        chip.setFixedWidth(112)
        lay = QVBoxLayout(chip)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(0)
        val = QLabel(value)
        val.setObjectName("heroStatValue")
        val.setAlignment(Qt.AlignCenter)
        cap = QLabel(caption)
        cap.setObjectName("heroStatCaption")
        cap.setAlignment(Qt.AlignCenter)
        lay.addWidget(val)
        lay.addWidget(cap)
        chip.value_label = val
        return chip

    def _build_nav(self):
        nav = QFrame()
        nav.setObjectName("settingsNav")
        nav.setFixedWidth(228)
        lay = QVBoxLayout(nav)
        lay.setContentsMargins(10, 14, 10, 14)
        lay.setSpacing(4)
        heading = QLabel("الأقسام")
        heading.setObjectName("navHeading")
        lay.addWidget(heading)
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        sections = [
            ("general", "عام", "settings", "#534AB7"),
            ("archive", "الأرشيف والنسخ", "folder", "#534AB7"),
            ("scan", "المسح الضوئي", "scan", "#534AB7"),
            ("security", "الأمان", "lock", "#534AB7"),
            ("look", "المظهر", "palette", "#534AB7"),
            ("about", "حول البرنامج", "info", "#534AB7"),
        ]
        for key, text, icon, color in sections:
            button = QPushButton(text)
            button.setObjectName("settingsNav")
            button.setIcon(make_nav_icon(icon, color))
            button.setIconSize(QSize(18, 18))
            button.setCursor(Qt.PointingHandCursor)
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, k=key: self._scroll_to(k))
            self._nav_group.addButton(button)
            self._nav_btns[key] = button
            self._order.append(key)
            lay.addWidget(button)
        self._nav_btns["general"].setChecked(True)
        lay.addStretch()
        return nav

    def _build_content(self):
        scroll = QScrollArea()
        scroll.setObjectName("settingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.viewport().setStyleSheet("background:transparent;")
        self._scroll = scroll
        content = QWidget()
        content.setStyleSheet("background:transparent;")
        self._content_lay = QVBoxLayout(content)
        self._content_lay.setContentsMargins(0, 0, 2, 8)
        self._content_lay.setSpacing(16)

        self._add_general()
        self._add_archive()
        self._add_scan()
        self._add_security()
        self._add_look()
        self._add_about()

        self.empty = QLabel("لا توجد إعدادات مطابقة للبحث.")
        self.empty.setObjectName("settingsEmpty")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.hide()
        self._content_lay.addWidget(self.empty)
        self._content_lay.addStretch()
        scroll.setWidget(content)
        scroll.verticalScrollBar().valueChanged.connect(self._sync_nav)
        return scroll

    def _section(self, key, title, subtitle):
        block = QWidget()
        block.setStyleSheet("background:transparent;")
        lay = QVBoxLayout(block)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        heading = QLabel(title)
        heading.setObjectName("sectionTitle")
        hint = QLabel(subtitle)
        hint.setObjectName("rowHint")
        hint.setWordWrap(True)
        lay.addWidget(heading)
        lay.addWidget(hint)
        block.search_title = f"{title} {subtitle}"
        self._anchors[key] = block
        self._content_lay.addWidget(block)
        return block, lay

    def _card(self, parent_lay):
        card = QFrame()
        card.setObjectName("settingsCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 6, 18, 6)
        lay.setSpacing(0)
        parent_lay.addWidget(card)
        card._rows = []
        return card, lay

    def _row(self, card, card_lay, section, title, hint, control, last=False):
        row = QFrame()
        row.setObjectName("settingRowLast" if last else "settingRow")
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 12, 0, 12)
        lay.setSpacing(16)
        text = QVBoxLayout()
        text.setSpacing(2)
        label = QLabel(title)
        label.setObjectName("rowTitle")
        sub = QLabel(hint)
        sub.setObjectName("rowHint")
        sub.setWordWrap(True)
        text.addWidget(label)
        text.addWidget(sub)
        lay.addLayout(text, 1)
        lay.addWidget(control, 0, Qt.AlignVCenter)
        card_lay.addWidget(row)
        card._rows.append(row)
        self._search_items.append((row, f"{title} {hint}", section))
        return row

    def _combo(self, items, current=0, width=168):
        box = QComboBox()
        box.setFixedWidth(width)
        for item in items:
            box.addItem(item)
        box.setCurrentIndex(current)
        return box

    def _segment(self, labels, current=0):
        wrap = QFrame()
        wrap.setObjectName("segment")
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        group = QButtonGroup(wrap)
        group.setExclusive(True)
        for index, label in enumerate(labels):
            button = QPushButton(label)
            button.setObjectName("segmentBtn")
            button.setCursor(Qt.PointingHandCursor)
            button.setCheckable(True)
            button.setChecked(index == current)
            group.addButton(button)
            lay.addWidget(button)
        return wrap

    def _later_button(self, text, name=None):
        button = QPushButton(text)
        if name:
            button.setObjectName(name)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(lambda _checked=False, label=text: self._show_later(label))
        return button

    def _add_general(self):
        section, lay = self._section(
            "general", "عام", "هوية الجهة على الختم، وسنة العمل، وسلوك أول تشغيل.")
        card, rows = self._card(lay)
        office = QLineEdit(APP_NAME)
        office.setFixedWidth(220)
        office.setPlaceholderText("الاسم الظاهر على الختم")
        self._row(card, rows, section, "اسم الجهة على الختم",
                  "يظهر لاحقًا على ختم المراسلة بجانب الرقم وتاريخ الإصدار.", office)
        year = date.today().year
        years = self._combo([str(year - 1), str(year), str(year + 1)], 1, 120)
        self._row(card, rows, section, "سنة العمل",
                  "السنة التي تُفتح عند بدء البرنامج وتُحسب عليها أرقام الصادر.", years)
        self._row(card, rows, section, "لغة الواجهة",
                  "العربية واتجاه اليمين إلى اليسار هما لغة البرنامج.",
                  self._combo(["العربية"], 0, 140))
        self._row(card, rows, section, "بيانات تجريبية عند أول تشغيل",
                  "تملأ الأرشيف بمرسل إليهم ومراسلات للتجربة فقط، ولا تُعاد إذا كانت القاعدة موجودة.",
                  _Switch(SEED_SAMPLE), last=True)

    def _add_archive(self):
        section, lay = self._section(
            "archive", "الأرشيف والنسخ", "مكان حفظ الملفات، ومجلد النسخ، وآخر نسخة أُخذت.")
        pair = QHBoxLayout()
        pair.setSpacing(12)
        root_card = self._path_card("المجلد الرئيسي")
        backup_card = self._path_card("مجلد النسخ الاحتياطي")
        self.root_card = root_card
        self.lbl_root = root_card.value
        self.lbl_backup = backup_card.value
        self.lbl_last_backup = backup_card.meta
        open_root = QPushButton("فتح المجلد")
        open_root.setCursor(Qt.PointingHandCursor)
        open_root.clicked.connect(lambda: self._open_dir(paths.ROOT))
        change_root = self._later_button("تغيير المسار")
        root_card.actions.addWidget(open_root)
        root_card.actions.addWidget(change_root)
        root_card.actions.addStretch()
        open_backup = QPushButton("فتح المجلد")
        open_backup.setCursor(Qt.PointingHandCursor)
        open_backup.clicked.connect(lambda: self._open_dir(paths.BACKUP_DIR))
        backup_now = self._later_button("نسخ الآن")
        backup_card.actions.addWidget(open_backup)
        backup_card.actions.addWidget(backup_now)
        backup_card.actions.addStretch()
        pair.addWidget(root_card, 1)
        pair.addWidget(backup_card, 1)
        holder = QWidget()
        holder.setLayout(pair)
        lay.addWidget(holder)
        self._search_items.append((holder, "المجلد الرئيسي مسار الأرشيف النسخ الاحتياطي فتح المجلد", section))

        card, rows = self._card(lay)
        self._row(card, rows, section, "نسخ احتياطي أسبوعي",
                  "يحفظ نسخة من قاعدة البيانات عند مرور أسبوع على آخر نسخة.",
                  _Switch(True))
        self._row(card, rows, section, "استعادة من نسخة",
                  "يعيد القاعدة من ملف نسخة سابق. الملفات المرتبطة تبقى في مجلد الأرشيف.",
                  self._later_button("استعادة"))
        migrate_btn = QPushButton("ترحيل من البرنامج القديم")
        migrate_btn.setCursor(Qt.PointingHandCursor)
        migrate_btn.clicked.connect(self.migration_requested.emit)
        self._row(card, rows, section, "ترحيل البريد الصادر القديم",
                  "نقل سجلات وملفات البرنامج القديم (outgoing_mail.db) إلى هنا: "
                  "معاينة أولًا، نسخ فقط دون مسّ القديم، وتقرير CSV.",
                  migrate_btn, last=True)

    def _path_card(self, caption):
        card = QFrame()
        card.setObjectName("pathCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)
        cap = QLabel(caption)
        cap.setObjectName("rowHint")
        value = QLabel("—")
        value.setObjectName("pathValue")
        value.setWordWrap(True)
        value.setTextInteractionFlags(Qt.TextSelectableByMouse)
        value.setLayoutDirection(Qt.LeftToRight)
        meta = QLabel("")
        meta.setObjectName("rowHint")
        meta.setWordWrap(True)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        lay.addWidget(cap)
        lay.addWidget(value)
        lay.addWidget(meta)
        lay.addStretch()
        lay.addLayout(actions)
        card.value = value
        card.meta = meta
        card.actions = actions
        return card

    def _add_scan(self):
        section, lay = self._section(
            "scan", "المسح الضوئي", "القيم التي تُقترح عند فتح نافذة المسح. يمكن تغييرها هناك أيضًا.")
        card, rows = self._card(lay)
        glass_dpi, glass_color = SCAN_DEFAULTS["glass"]
        feeder_dpi, feeder_color = SCAN_DEFAULTS["feeder"]
        color_labels = {"Gray": "رمادي", "Color": "ملون", "BW": "أبيض وأسود"}
        self._row(card, rows, section, "زجاج الماسح",
                  "الدقة واللون المقترحان عند المسح من الزجاج.",
                  self._combo([f"{glass_dpi} · {color_labels.get(glass_color, glass_color)}",
                               "300 · ملون", "150 · رمادي"], 0, 150))
        self._row(card, rows, section, "وحدة التغذية",
                  "الدقة واللون المقترحان عند سحب الرزمة من المغذي.",
                  self._combo([f"{feeder_dpi} · {color_labels.get(feeder_color, feeder_color)}",
                               "300 · رمادي", "200 · أبيض وأسود"], 0, 160))
        self._row(card, rows, section, "صوت عند انتهاء الصفحة",
                  "تنبيه قصير بعد كل صفحة حتى لا تبقى العين على الشاشة.",
                  _Switch(True))
        self._row(card, rows, section, "ماسح تجريبي",
                  "يرسم صفحات وهمية لتجربة الواجهة من غير جهاز متصل.",
                  _Switch(SIMULATE_SCANNER), last=True)

    def _add_security(self):
        section, lay = self._section(
            "security", "الأمان", "حماية المراسلات ذات الأهمية «سري» وقفل الجلسة.")
        card, rows = self._card(lay)
        password = QPushButton("تغيير كلمة السر")
        password.setObjectName("primary")
        password.setCursor(Qt.PointingHandCursor)
        password.clicked.connect(self.password_requested.emit)
        self._row(card, rows, section, "كلمة سر البريد السري",
                  "تُطلب قبل فتح مراسلة سرية، وتبقى الجلسة مفتوحة عشر دقائق بعد النجاح.",
                  password)
        self._row(card, rows, section, "مدة بقاء الفتح",
                  "بعد إدخال الكلمة الصحيحة، كم تبقى المراسلات السرية متاحة دون سؤال جديد.",
                  self._combo(["٥ دقائق", "١٠ دقائق", "٣٠ دقيقة", "حتى إغلاق البرنامج"], 1, 170))
        self._row(card, rows, section, "إخفاء الموضوع السري في الجدول",
                  "يعرض «سري» مكان نص الموضوع إلى أن تُفتح الجلسة.",
                  _Switch(False), last=True)

    def _add_look(self):
        section, lay = self._section(
            "look", "المظهر", "اختر شكل الشاشة وكثافة الصفوف. التطبيق الفعلي للسمة يأتي لاحقًا.")
        card, rows = self._card(lay)
        themes = QWidget()
        themes.theme_picked = self._pick_theme
        theme_lay = QHBoxLayout(themes)
        theme_lay.setContentsMargins(0, 4, 0, 4)
        theme_lay.setSpacing(10)
        for key, title, mode in (("light", "فاتح", "light"),
                                 ("dark", "داكن", "dark"),
                                 ("system", "تلقائي", "system")):
            theme = _ThemeCard(key, title, mode)
            theme.setParent(themes)
            self._theme_cards[key] = theme
            theme_lay.addWidget(theme)
        theme_lay.addStretch()
        self._pick_theme("light")
        self._row(card, rows, section, "السمة",
                  "الفاتح هو مظهر البرنامج الحالي. الداكن والتلقائي يظهران هنا للمعاينة.",
                  themes)
        self._row(card, rows, section, "كثافة الجدول",
                  "مريح يترك مسافة أوضح بين المراسلات. مضغوط يعرض صفوفًا أكثر.",
                  self._segment(["مريح", "مضغوط"], 0), last=True)

    def _add_about(self):
        section, lay = self._section(
            "about", "حول البرنامج", "أرشفة المراسلات الورقية ومسحها وترقيمها حسب المرسل إليه والسنة.")
        card, rows = self._card(lay)
        name = QLabel(APP_NAME)
        name.setObjectName("rowTitle")
        self._row(card, rows, section, "المرسل إليه",
                  "الاسم المستخدم في عنوان النافذة وعلى ختم الملف.", name)
        kind = QLabel("سطح المكتب")
        kind.setObjectName("rowTitle")
        self._row(card, rows, section, "نوع النسخة",
                  "برنامج محلي يحفظ الملفات وقاعدة البيانات على هذا الجهاز.", kind, last=True)

    def _pick_theme(self, key):
        self._theme = key
        for name, card in self._theme_cards.items():
            card.set_selected(name == key)

    def _scroll_to(self, key):
        anchor = self._anchors.get(key)
        if anchor is None:
            return
        self._scroll_lock = True
        for name, button in self._nav_btns.items():
            button.setChecked(name == key)
        self._scroll.verticalScrollBar().setValue(max(0, anchor.y() - 4))
        QTimer.singleShot(80, lambda: setattr(self, "_scroll_lock", False))

    def _sync_nav(self):
        if self._scroll_lock or self.search.text().strip():
            return
        y = self._scroll.verticalScrollBar().value() + 24
        current = self._order[0]
        for key in self._order:
            anchor = self._anchors.get(key)
            if anchor is not None and anchor.isVisible() and anchor.y() <= y:
                current = key
        button = self._nav_btns.get(current)
        if button is not None and not button.isChecked():
            button.setChecked(True)

    def _apply_search(self, text):
        query = text.strip()
        parents = {}
        for widget, blob, parent in self._search_items:
            parents.setdefault(parent, []).append((widget, blob))
        any_hit = False
        for parent, items in parents.items():
            title = getattr(parent, "search_title", "")
            section_hit = bool(query) and query in title
            child_hit = False
            for widget, blob in items:
                visible = (not query) or section_hit or (query in blob)
                widget.setVisible(visible)
                child_hit = child_hit or visible
            parent.setVisible(child_hit if query else True)
            any_hit = any_hit or child_hit
        self.empty.setVisible(bool(query) and not any_hit)
        if query:
            self._scroll.verticalScrollBar().setValue(0)

    def _show_later(self, label):
        self.notice.setText(f"«{label}» ظاهر في التصميم، وسيُربط تنفيذه في المرحلة القادمة.")
        self.notice.show()

    def _open_dir(self, path):
        try:
            open_path(path)
        except Exception as exc:
            self.notice.setText(f"تعذّر فتح المجلد: {exc}")
            self.notice.show()

    def refresh(self):
        self.lbl_root.setText(paths.ROOT or "—")
        self.lbl_backup.setText(paths.BACKUP_DIR or "—")
        last = get_setting("last_backup") or ""
        if last:
            shown = last.replace("T", "  ")
            self.lbl_last_backup.setText(f"آخر نسخة: {shown}")
            self.stat_backup.value_label.setText(shown[5:10] if len(shown) >= 10 else shown[:5])
        else:
            self.lbl_last_backup.setText("لا توجد نسخة بعد")
            self.stat_backup.value_label.setText("—")
        try:
            with db() as conn:
                mails = conn.execute(
                    "SELECT COUNT(*) AS n FROM mail "
                    "WHERE deleted_at IS NULL OR deleted_at=''").fetchone()["n"]
                senders = conn.execute("SELECT COUNT(*) AS n FROM senders").fetchone()["n"]
        except Exception:
            mails, senders = 0, 0
        self.stat_mail.value_label.setText(str(mails))
        self.stat_senders.value_label.setText(str(senders))
        root_card = getattr(self, "root_card", None)
        if root_card is not None and hasattr(root_card, "meta"):
            try:
                info = archive_disk_info()
                warning = "⚠ مساحة منخفضة — " if info["level"] != "ok" else ""
                root_card.meta.setText(
                    f"{warning}حجم الأرشيف: {format_bytes(info['archive_bytes'])} | "
                    f"المتبقي على القرص: {format_bytes(info['free_bytes'])} من "
                    f"{format_bytes(info['total_bytes'])}")
                root_card.meta.setStyleSheet(
                    "color:#A32D2D;font-weight:bold;"
                    if info["level"] == "critical"
                    else "color:#7A4A00;font-weight:bold;"
                    if info["level"] == "warning" else "")
            except Exception:
                root_card.meta.setText("ملفات المراسلات ومجلدات المرسل إليهم تُحفظ هنا.")

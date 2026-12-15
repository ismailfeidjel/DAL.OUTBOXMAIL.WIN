"""معالج ترحيل بيانات البرنامج القديم: اختيار، معاينة، تنفيذ، ملخص."""

import os

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (QCheckBox, QDialog, QFileDialog, QHBoxLayout,
                             QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                             QProgressBar, QPushButton, QVBoxLayout)

import migration
import paths


class _MigrateWorker(QThread):
    progress = pyqtSignal(int, int)
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, plan):
        super().__init__()
        self.plan = plan

    def run(self):
        try:
            summary = migration.execute_migration(
                self.plan,
                progress=lambda i, n, item: self.progress.emit(i, n))
            self.done.emit(summary)
        except Exception as e:
            self.failed.emit(str(e))


class MigrationDialog(QDialog):
    """new_root=None يعني مجلد بيانات البرنامج الحالي (من داخل البرنامج)."""

    migrated = pyqtSignal()

    def __init__(self, parent=None, new_root=None):
        super().__init__(parent)
        self.fixed_new_root = new_root
        self.plan = None
        self.worker = None
        self.setWindowTitle("ترحيل بيانات البريد الصادر القديم")
        self.setLayoutDirection(Qt.RightToLeft)
        self.resize(680, 620)
        lay = QVBoxLayout(self)
        intro = QLabel(
            "ينقل هذا المعالج سجلات وملفات البرنامج القديم إلى البرنامج الجديد "
            "بالنسخ فقط: لا يُعدَّل ولا يُحذف أي شيء من القديم، ويمكن إعادة "
            "تشغيله بأمان دون تكرار. ابدأ دائمًا بالمعاينة.")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        self.old_db = QLineEdit()
        self.old_root = QLineEdit(
            os.path.expanduser(os.path.join("~", "Documents", "البريد_الصادر")))
        self.new_root = QLineEdit(new_root or paths.ROOT)
        if new_root:
            self.new_root.setReadOnly(True)
        for label, field, is_file in (
                ("قاعدة البيانات القديمة (outgoing_mail.db)", self.old_db, True),
                ("مجلد الملفات القديمة", self.old_root, False),
                ("مجلد بيانات البرنامج الجديد", self.new_root, False)):
            lay.addWidget(QLabel(label))
            row = QHBoxLayout()
            browse = QPushButton("اختيار…")
            browse.clicked.connect(
                lambda _=False, f=field, isf=is_file: self._browse(f, isf))
            if field is self.new_root and new_root:
                browse.setEnabled(False)
            row.addWidget(field, 1)
            row.addWidget(browse)
            lay.addLayout(row)

        self.orphans = QCheckBox(
            "استيراد الملفات اليتيمة أيضًا (ملفات في المجلد القديم بلا سجل)")
        lay.addWidget(self.orphans)

        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText("نتيجة المعاينة ستظهر هنا…")
        lay.addWidget(self.preview, 1)

        self.bar = QProgressBar()
        self.bar.setVisible(False)
        lay.addWidget(self.bar)

        buttons = QHBoxLayout()
        self.btn_preview = QPushButton("معاينة (دون كتابة)")
        self.btn_preview.clicked.connect(self._preview)
        self.btn_run = QPushButton("تنفيذ الترحيل")
        self.btn_run.setObjectName("primary")
        self.btn_run.setEnabled(False)
        self.btn_run.clicked.connect(self._run)
        btn_close = QPushButton("إغلاق")
        btn_close.clicked.connect(self.reject)
        buttons.addWidget(self.btn_preview)
        buttons.addWidget(self.btn_run)
        buttons.addWidget(btn_close)
        lay.addLayout(buttons)
        for field in (self.old_db, self.old_root, self.new_root):
            field.textChanged.connect(self._invalidate)
        self.orphans.toggled.connect(self._invalidate)

    def _browse(self, field, is_file):
        if is_file:
            path, _ = QFileDialog.getOpenFileName(
                self, "اختر قاعدة البيانات القديمة", field.text(),
                "SQLite (*.db);;كل الملفات (*)")
        else:
            path = QFileDialog.getExistingDirectory(
                self, "اختر المجلد", field.text())
        if path:
            field.setText(path)

    def _invalidate(self):
        self.plan = None
        self.btn_run.setEnabled(False)

    def _preview(self):
        try:
            self.plan = migration.plan_migration(
                self.old_db.text().strip(), self.old_root.text().strip(),
                self.new_root.text().strip(), self.orphans.isChecked())
        except Exception as e:
            QMessageBox.critical(self, "تعذّرت المعاينة", str(e))
            return
        self.preview.setPlainText(
            migration.format_plan(self.plan)
            + "\n\nملاحظات:\n"
            "- السجلات ذات الملف المفقود تُستورد أيضًا حتى لا يضيع السجل، "
              "وتظهر بعلامة «ملف مفقود».\n"
            "- الأرقام المكررة/غير الرقمية تُحفظ في مرجع المراسلة والملاحظة ولا تضيع.\n"
            "- تاريخ الإصدار القديم معروف بالشهر فقط، ويُدوَّن ذلك في الملاحظة.\n"
            "- تُعلَّم السجلات المرحّلة «تم الإرسال» دون طريقة أو تاريخ.\n"
            "- بعد الترحيل اترك المجلد القديم كما هو أرشيفًا احتياطيًا.")
        self.btn_run.setEnabled(True)

    def _run(self):
        if self.plan is None:
            return
        answer = QMessageBox.question(
            self, "تنفيذ الترحيل",
            "سيتم نسخ الملفات وإنشاء السجلات في البرنامج الجديد. "
            "البيانات القديمة لن تُمس.\n\nمتابعة؟",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if answer != QMessageBox.Yes:
            return
        self.btn_preview.setEnabled(False)
        self.btn_run.setEnabled(False)
        self.bar.setVisible(True)
        self.worker = _MigrateWorker(self.plan)
        self.worker.progress.connect(
            lambda i, n: (self.bar.setMaximum(n), self.bar.setValue(i)))
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.worker.start()

    def _done(self, summary):
        self.bar.setVisible(False)
        self.btn_preview.setEnabled(True)
        text = (f"اكتمل الترحيل.\n\n"
                f"سجلات قديمة: {summary['old_rows']}\n"
                f"استُورد: {summary['imported']}   "
                f"تُخطي (مرحّل سابقًا/مكرر): {summary['skipped']}   "
                f"أخطاء: {summary['errors']}\n"
                f"التحقق من الأعداد: "
                f"{'سليم' if summary['verified'] else 'غير مكتمل — راجع التقرير'}\n\n"
                f"تقرير مفصّل بكل سجل:\n{summary['report_path']}\n\n"
                "اترك مجلد البرنامج القديم كما هو أرشيفًا، ولا تحذفه "
                "حتى تتأكد من سلامة كل شيء في البرنامج الجديد.")
        self.preview.setPlainText(text)
        QMessageBox.information(self, "اكتمل الترحيل", text)
        self.plan = None
        self.migrated.emit()

    def _failed(self, message):
        self.bar.setVisible(False)
        self.btn_preview.setEnabled(True)
        self.btn_run.setEnabled(True)
        QMessageBox.critical(self, "فشل الترحيل", message)

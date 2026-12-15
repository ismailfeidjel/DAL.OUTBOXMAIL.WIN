"""
نقطة تشغيل البرنامج:  python main.py
"""

import getpass
import os
import re
import sys

from PyQt5.QtCore import QLocale, QLockFile, QStandardPaths, Qt
from PyQt5.QtNetwork import QLocalServer, QLocalSocket
from PyQt5.QtWidgets import QApplication, QMessageBox

from config import SEED_SAMPLE
from database import init_db, weekly_backup
import paths
from paths import choose_root, setup_paths
from sample_data import seed_sample
from ui.icons import make_app_icon
from ui.main_window import MainWindow


def _instance_name():
    try:
        user = getpass.getuser()
    except Exception:
        user = "user"
    user = re.sub(r"[^A-Za-z0-9_.-]+", "_", user) or "user"
    return f"DAL.OUTBOXMAIL.WIN-{user}"


def _notify_existing_instance(name):
    socket = QLocalSocket()
    socket.connectToServer(name)
    if not socket.waitForConnected(300):
        return False
    socket.write(b"show")
    socket.flush()
    socket.waitForBytesWritten(300)
    socket.disconnectFromServer()
    return True


def _acquire_single_instance(app):
    """يمنع نسخة ثانية، ويطلب من النسخة المفتوحة الظهور في المقدمة."""
    name = _instance_name()
    temp_dir = QStandardPaths.writableLocation(QStandardPaths.TempLocation) or os.getcwd()
    lock = QLockFile(os.path.join(temp_dir, f"{name}.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        _notify_existing_instance(name)
        QMessageBox.information(
            None, "البريد الصادر", "البرنامج مفتوح مسبقًا.")
        return None

    server = QLocalServer(app)
    if not server.listen(name):
        QLocalServer.removeServer(name)
        server.listen(name)
    return lock, server


def main():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "DAL.OUTBOXMAIL.WIN")
        except Exception:
            pass
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv)
    app.setWindowIcon(make_app_icon())
    app.setLayoutDirection(Qt.RightToLeft)
    QLocale.setDefault(QLocale(QLocale.Arabic, QLocale.Algeria))
    font = app.font()
    font.setFamilies(["Segoe UI", "Tahoma", "Arial"])
    font.setPointSizeF(10.5)
    app.setFont(font)

    guard = _acquire_single_instance(app)
    if guard is None:
        return 0
    # إبقاء القفل والخادم حيّين طوال عمر البرنامج.
    app._single_instance_guard = guard
    _lock, server = guard

    setup_paths(choose_root())
    init_db()
    if SEED_SAMPLE and not paths.READ_ONLY:
        seed_sample()
    last = weekly_backup()
    win = MainWindow(last)

    def show_existing_window():
        while server.hasPendingConnections():
            connection = server.nextPendingConnection()
            if connection is not None:
                connection.disconnectFromServer()
                connection.deleteLater()
        if win.isMinimized():
            win.showMaximized()
        else:
            win.show()
        win.raise_()
        win.activateWindow()

    server.newConnection.connect(show_existing_window)
    win.showMaximized()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())

"""
رسم أيقونات التنقل.
"""

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QIcon, QPainter, QPixmap

import base64

from assets import APP_ICON_B64


def make_nav_icon(kind, color=None):
    """أيقونة بسيطة ملوّنة مرسومة برمجيًا حتى لا تعتمد على خط رموز."""
    colors = {"mail": "#534AB7", "senders": "#0F766E", "depts": "#D97706",
              "stats": "#15803D", "settings": "#64748B", "scan": "#2563EB",
              "feeder": "#7C3AED", "stop": "#DC2626", "refresh": "#0891B2",
              "rescan": "#2563EB", "rotate": "#7C3AED", "shift": "#475569",
              "delete": "#DC2626", "undo": "#D97706", "select": "#0F766E",
              "save": "#15803D", "close": "#64748B", "eye": "#0891B2",
              "open": "#2563EB", "edit": "#D97706", "panel": "#534AB7",
              "add": "#15803D", "lock": "#B45309", "search": "#475569",
              "print": "#534AB7"}
    main = QColor(color or colors.get(kind, "#534AB7"))
    pix = QPixmap(48, 48)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    tint = QColor(main)
    tint.setAlpha(28)
    p.setPen(Qt.NoPen)
    p.setBrush(tint)
    p.drawRoundedRect(3, 3, 42, 42, 10, 10)
    pen = p.pen()
    pen.setStyle(Qt.SolidLine)
    pen.setColor(main)
    pen.setWidth(3)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    if kind == "mail":
        p.drawRoundedRect(8, 14, 32, 22, 3, 3)
        p.drawLine(9, 16, 24, 27)
        p.drawLine(39, 16, 24, 27)
    elif kind == "senders":
        p.drawEllipse(17, 8, 14, 14)
        p.drawArc(9, 24, 30, 20, 0, 180 * 16)
    elif kind == "depts":
        p.drawRoundedRect(8, 17, 32, 22, 3, 3)
        p.drawLine(18, 17, 18, 12)
        p.drawLine(30, 17, 30, 12)
        p.drawLine(18, 12, 30, 12)
        p.drawLine(8, 27, 40, 27)
    elif kind == "stats":
        p.drawLine(10, 40, 40, 40)
        for x, h in ((15, 13), (24, 23), (33, 17)):
            p.drawLine(x, 40, x, 40 - h)
    elif kind == "settings":
        p.drawEllipse(17, 17, 14, 14)
        for x1, y1, x2, y2 in ((24, 7, 24, 13), (24, 35, 24, 41),
                               (7, 24, 13, 24), (35, 24, 41, 24),
                               (12, 12, 16, 16), (32, 32, 36, 36),
                               (36, 12, 32, 16), (16, 32, 12, 36)):
            p.drawLine(x1, y1, x2, y2)
    elif kind in ("scan", "feeder", "rescan"):
        p.drawRoundedRect(9, 18, 30, 18, 3, 3)
        p.drawLine(14, 18, 18, 10)
        p.drawLine(34, 18, 30, 10)
        p.drawLine(18, 10, 30, 10)
        p.setBrush(main)
        p.drawEllipse(21, 24, 6, 6)
    elif kind == "stop":
        p.setBrush(main)
        p.drawRoundedRect(15, 15, 18, 18, 3, 3)
    elif kind in ("refresh", "rotate", "undo"):
        p.drawArc(12, 12, 24, 24, 35 * 16, 290 * 16)
        p.drawLine(35, 10, 36, 18)
        p.drawLine(35, 10, 28, 12)
    elif kind == "shift":
        p.drawLine(12, 24, 36, 24)
        p.drawLine(29, 16, 37, 24)
        p.drawLine(29, 32, 37, 24)
    elif kind == "delete":
        p.drawRoundedRect(14, 16, 20, 24, 2, 2)
        p.drawLine(10, 16, 38, 16)
        p.drawLine(19, 16, 21, 10)
        p.drawLine(29, 16, 27, 10)
        p.drawLine(21, 10, 27, 10)
        p.drawLine(20, 22, 20, 34)
        p.drawLine(28, 22, 28, 34)
    elif kind == "select":
        p.drawRoundedRect(11, 11, 26, 26, 4, 4)
        p.drawLine(17, 25, 22, 31)
        p.drawLine(22, 31, 32, 17)
    elif kind == "save":
        p.drawRoundedRect(11, 10, 26, 28, 3, 3)
        p.drawLine(17, 10, 17, 20)
        p.drawLine(31, 10, 31, 20)
        p.drawLine(17, 20, 31, 20)
        p.drawRoundedRect(17, 27, 14, 11, 2, 2)
    elif kind == "close":
        p.drawLine(15, 15, 33, 33)
        p.drawLine(33, 15, 15, 33)
    elif kind == "eye":
        p.drawArc(7, 14, 34, 20, 0, 180 * 16)
        p.drawArc(7, 14, 34, 20, 180 * 16, 180 * 16)
        p.setBrush(main)
        p.drawEllipse(20, 20, 8, 8)
    elif kind == "open":
        p.drawLine(15, 33, 33, 15)
        p.drawLine(20, 14, 34, 14)
        p.drawLine(34, 14, 34, 28)
    elif kind == "edit":
        p.drawLine(13, 35, 16, 26)
        p.drawLine(16, 26, 32, 10)
        p.drawLine(32, 10, 38, 16)
        p.drawLine(38, 16, 22, 32)
        p.drawLine(22, 32, 13, 35)
    elif kind == "panel":
        p.drawRoundedRect(10, 11, 28, 26, 3, 3)
        p.drawLine(27, 11, 27, 37)
    elif kind == "print":
        p.drawRoundedRect(15, 8, 18, 12, 2, 2)
        p.drawRoundedRect(9, 18, 30, 14, 3, 3)
        p.drawRoundedRect(15, 27, 18, 13, 2, 2)
        p.setBrush(main)
        p.drawEllipse(33, 22, 3, 3)
    elif kind == "add":
        p.drawLine(24, 13, 24, 35)
        p.drawLine(13, 24, 35, 24)
    elif kind == "lock":
        p.drawRoundedRect(13, 21, 22, 18, 3, 3)
        p.drawArc(17, 9, 14, 18, 0, 180 * 16)
        p.setBrush(main)
        p.drawEllipse(21, 27, 6, 6)
    elif kind == "search":
        p.drawEllipse(11, 11, 20, 20)
        p.drawLine(28, 28, 38, 38)
    elif kind == "folder":
        p.drawLine(11, 18, 18, 18)
        p.drawLine(18, 18, 22, 14)
        p.drawLine(22, 14, 30, 14)
        p.drawRoundedRect(11, 18, 26, 18, 3, 3)
    elif kind == "info":
        p.drawEllipse(10, 10, 28, 28)
        p.drawLine(24, 22, 24, 33)
        p.setBrush(main)
        p.drawEllipse(21, 15, 6, 6)
    elif kind == "palette":
        p.drawEllipse(11, 11, 26, 26)
        p.setBrush(main)
        p.drawEllipse(16, 16, 7, 7)
        p.drawEllipse(26, 18, 6, 6)
        p.drawEllipse(20, 26, 6, 6)
    p.end()
    return QIcon(pix)


def make_app_icon():
    """أيقونة البرنامج ونوافذه، مضمّنة حتى لا تعتمد على ملف خارجي."""
    pixmap = QPixmap()
    pixmap.loadFromData(base64.b64decode(APP_ICON_B64))
    return QIcon(pixmap)

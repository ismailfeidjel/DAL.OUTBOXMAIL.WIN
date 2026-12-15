"""
المكتبات الاختيارية: إن لم تكن مثبتة تصبح قيمتها None ويصبح العلم XXX_OK = False.
 - Pillow  : معالجة صور المسح وبناء PDF
 - pywin32 : الاتصال بالماسح عبر WIA (Windows فقط)
 - PyMuPDF : معاينة PDF وإضافة الصفحات
"""
try:
    from PIL import Image, ImageDraw, ImageFont
    PIL_OK = True
except ImportError:
    Image = ImageDraw = ImageFont = None
    PIL_OK = False

try:
    import win32com.client
    import pythoncom
    WIA_OK = True
except ImportError:
    win32com = pythoncom = None
    WIA_OK = False

try:
    import fitz  # PyMuPDF
    FITZ_OK = True
except ImportError:
    fitz = None
    FITZ_OK = False

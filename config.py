"""
إعدادات البرنامج وثوابته (الألوان، التصنيفات، الأشهر ...). عدّل هنا الخيارات العامة.
"""

import os
import sys


APP_NAME     = "FEIDJEL ISMAIL"          # اسم البرنامج (يُستعمل لاحقًا في الختم)
USE_D_DRIVE  = getattr(sys, "frozen", False)  # EXE = D drive, source = trial folder
SIMULATE_SCANNER = os.environ.get("OUT_DAL_SIMULATE") == "1"
SEED_SAMPLE  = not getattr(sys, "frozen", False)  # sample data only from source
INTERNAL_PDF_READER = False              # False = افتح PDF خارجيًا بدل القارئ الداخلي
D_ROOT       = r"D:\DAL OUTBOX"
# داخل EXE (PyInstaller) يكون __file__ داخل _internal؛ نستعمل مجلد EXE نفسه
# حتى يبقى config.json بجانب البرنامج ولا يضيع عند استبدال مجلد dist.
SCRIPT_DIR   = (os.path.dirname(os.path.abspath(sys.executable))
                if getattr(sys, "frozen", False)
                else os.path.dirname(os.path.abspath(__file__)))
LOCAL_ROOT   = os.path.join(SCRIPT_DIR, "بريد_صادر_تجريبي")
SCAN_DEFAULTS = {"glass": (200, "Gray"), "feeder": (200, "Gray")}   # الدقة واللون الافتراضيان
CATEGORIES  = ["وزارة", "دوائر", "بلديات", "مديريات", "ولايات", "مؤسسات", "أخرى"]
PLURAL      = {c: c for c in CATEGORIES}
CATEGORY_MIGRATION = {"مديرية": "مديريات", "بلدية": "بلديات",
                      "مؤسسة": "مؤسسات", "شركة": "مؤسسات", "شركات": "مؤسسات",
                      "دائرة": "دوائر", "ولاية": "ولايات", "وزارات": "وزارة"}
IMPORTANCE  = ["عادي", "مستعجل", "سري"]
# إضافات البريد الصادر (داخل نافذة الحفظ والتفاصيل فقط، دون تغيير الواجهة):
# senders = المرسل إليهم، received_date = تاريخ الإصدار،
# ref_no/ref_date = مرجع المراسلة، reply = الرد المنتظر من المرسل إليه.
DOC_TYPES   = ["رسالة", "مذكرة", "قرار", "محضر", "جدول إرسال", "إرسالية", "أخرى"]
DISPATCH_STATUS = ["لم تُرسل بعد", "تم الإرسال", "تم التسليم"]
DISPATCH_METHODS = ["يدوي", "بريد", "بريد إلكتروني", "فاكس", "أخرى"]
REPLY       = {"need": "تتطلب رد", "none": "لا تتطلب رد", "done": "تم الرد"}
MONTHS_AR   = ["جانفي", "فيفري", "مارس", "أفريل", "ماي", "جوان",
               "جويلية", "أوت", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
IMP_COLORS   = {"عادي": ("#EEEDFE", "#3C3489"), "مستعجل": ("#FCEBEB", "#A32D2D"),
                "سري": ("#2C2C2A", "#FFFFFF")}
REPLY_COLORS = {"need": ("#F5C76A", "#4A3000"), "none": ("#D6EFE3", "#0F6E56"),
                "done": ("#E1E0F9", "#3C3489")}
NEED_BG      = "#FFF1CC"      # لون موحد لكل مراسلة تتطلب رد
MISSING_COL  = ("#FCEBEB", "#A32D2D")

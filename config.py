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
# مقابلة الأسماء الداخلية: senders = المرسل إليهم،
# received_date = تاريخ الإصدار (التاريخ الواحد)، ref_no = رقم المراسلة،
# وref_date عمود خامل يُزامَن مع تاريخ الإصدار.
MONTHS_AR   = ["جانفي", "فيفري", "مارس", "أفريل", "ماي", "جوان",
               "جويلية", "أوت", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
IMP_COLORS   = {"عادي": ("#EEEDFE", "#3C3489"), "مستعجل": ("#FCEBEB", "#A32D2D"),
                "سري": ("#2C2C2A", "#FFFFFF")}
MISSING_COL  = ("#FCEBEB", "#A32D2D")

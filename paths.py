"""
المجلد الرئيسي ومسارات الملفات وأسماء المجلدات.
ROOT / DB_PATH / BACKUP_DIR تتغير عند التشغيل، فاقرأها دائمًا بالشكل paths.ROOT
ولا تنسخها بـ from paths import ROOT (وإلا تبقى قيمتها القديمة).
"""

import json
import os
import re
import shutil
import subprocess
import sys

from PyQt5.QtWidgets import QFileDialog, QMessageBox

from config import D_ROOT, LOCAL_ROOT, SCRIPT_DIR, USE_D_DRIVE


ROOT = DB_PATH = BACKUP_DIR = ""        # تُحدَّد عند التشغيل (setup_paths)
READ_ONLY = False                     # وضع الاطلاع فقط (جهاز ثانٍ)
BACKUP_WARNING = ""                     # تحذير النسخ الاحتياطي إن تعذر إنشاؤه


def choose_root():
    """يحدد المجلد الرئيسي. إن لم يوجد القرص D يسأل المستخدم.

    إن وُجد viewer.json بجانب البرنامج وفيه مسار مجلد البيانات المشترك،
    يعمل البرنامج في وضع الاطلاع فقط على ذلك المجلد.
    """
    global READ_ONLY
    viewer = os.path.join(SCRIPT_DIR, "viewer.json")
    if os.path.exists(viewer):
        # وجود الملف يعني أن هذا الجهاز للاطلاع فقط. أي خطأ فيه يوقف
        # التشغيل، ولا يتحول البرنامج صامتًا إلى الوضع الكامل على بيانات
        # محلية فارغة.
        try:
            with open(viewer, encoding="utf-8") as f:
                root = json.load(f).get("root", "")
            if not isinstance(root, str) or not root.strip():
                raise ValueError("root فارغ")
            root = root.strip()
        except Exception:
            QMessageBox.critical(
                None, "ملف viewer.json غير صالح",
                "تعذر قراءة ملف viewer.json بجانب البرنامج، فتوقف "
                "التشغيل حتى لا يفتح البرنامج في الوضع الكامل على هذا "
                "الجهاز.\n\nيجب أن يكون محتواه على هذا الشكل، مع مضاعفة "
                "كل شرطة مائلة عكسية:\n"
                '{"root": "\\\\\\\\PCBOUSAADA\\\\DAL OUTBOX"}')
            sys.exit(1)
        READ_ONLY = True
        if not os.path.exists(os.path.join(root, "data.db")):
            QMessageBox.critical(
                None, "تعذر الاتصال",
                "لا يمكن الوصول إلى مجلد البيانات المشترك:\n" + root
                + "\n\nتأكد أن الجهاز الرئيسي مشغّل وأن المجلد "
                  "مشارك على الشبكة، ثم أعد تشغيل البرنامج.")
            sys.exit(1)
        return root
    if not USE_D_DRIVE:
        return LOCAL_ROOT
    if os.path.isdir("D:\\"):
        # البريد الصادر له مجلده الخاص، ولا يمس مجلد البريد الوارد أبدًا.
        return D_ROOT
    cfg = os.path.join(SCRIPT_DIR, "config.json")
    try:
        with open(cfg, encoding="utf-8") as f:
            r = json.load(f).get("root", "")
        if r and os.path.isdir(os.path.dirname(r)):
            return r
    except Exception:
        pass
    QMessageBox.warning(None, "القرص D غير موجود",
                        "لم يتم العثور على القرص D.\nاختر مجلدًا بديلًا للبريد الصادر.")
    d = QFileDialog.getExistingDirectory(None, "اختر المجلد الرئيسي")
    if not d:
        sys.exit(0)
    r = os.path.join(d, "DAL OUTBOX")
    with open(cfg, "w", encoding="utf-8") as f:
        json.dump({"root": r}, f, ensure_ascii=False)
    return r


def setup_paths(root):
    global ROOT, DB_PATH, BACKUP_DIR
    ROOT = root
    DB_PATH = os.path.join(ROOT, "data.db")
    # النسخ الاحتياطي داخل مجلد البيانات الفعلي، حتى عند اختيار بديل عن D.
    BACKUP_DIR = os.path.join(ROOT, "النسخ الاحتياطي")
    if not READ_ONLY:
        os.makedirs(ROOT, exist_ok=True)


def safe_name(s, limit=100):
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", s or "")
    s = re.sub(r"\s+", " ", s).strip(" .")
    s = s[:limit].strip(" .") or "بدون_اسم"
    if s.split(".")[0].upper() in {
            "CON", "PRN", "AUX", "NUL",
            *(f"COM{i}" for i in range(1, 10)),
            *(f"LPT{i}" for i in range(1, 10))}:
        s = f"{s[:max(1, limit - 1)]}_"
    return s


def full_path(rel):
    return os.path.join(ROOT, *re.split(r"[\\/]+", rel or ""))


def rel_path_for(folder_name, year, seq, subject):
    prefix = f"{seq}-{year}-"
    subject_limit = max(1, 100 - len(prefix) - len(".pdf"))
    filename = f"{prefix}{safe_name(subject, subject_limit)}.pdf"
    return "\\".join((safe_name(folder_name), str(year), filename))


def unique_rel(rel):
    """إن وُجد ملف بالاسم نفسه يُضاف _2 ولا يُستبدل القديم أبدًا."""
    # قسمة على الفاصلين معًا: os.path.split لا يرى \ خارج Windows.
    parts = re.split(r"[\\/]+", rel or "")
    folder, filename = "\\".join(parts[:-1]), parts[-1]
    stem, ext = os.path.splitext(filename)
    cand, n = rel, 2
    while os.path.exists(full_path(cand)):
        suffix = f"_{n}"
        new_name = f"{stem[:max(1, 100 - len(ext) - len(suffix))]}{suffix}{ext}"
        cand = "\\".join((folder, new_name)) if folder else new_name
        n += 1
    return cand


def format_bytes(size):
    """حجم مقروء بالعربية: بايت، كيلوبايت، ميغابايت، غيغابايت..."""
    value = float(max(0, size or 0))
    for unit in ("بايت", "كيلوبايت", "ميغابايت", "غيغابايت", "تيرابايت"):
        if value < 1024 or unit == "تيرابايت":
            shown = f"{value:.0f}" if value >= 100 or unit == "بايت" else f"{value:.1f}"
            return f"{shown} {unit}"
        value /= 1024


def archive_disk_info(root=None):
    """حجم الأرشيف والمساحة المتبقية على قرصه ومستوى التحذير."""
    root = root or ROOT
    archive_bytes = 0
    if root and os.path.isdir(root):
        for folder, _dirs, files in os.walk(root):
            for name in files:
                try:
                    archive_bytes += os.path.getsize(os.path.join(folder, name))
                except OSError:
                    pass
    probe = root
    while probe and not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    try:
        usage = shutil.disk_usage(probe or ".")
        total, free = usage.total, usage.free
    except OSError:
        total, free = 0, 0
    free_ratio = free / total if total else 1
    if free and (free < 1024 ** 3 or free_ratio < 0.03):
        level = "critical"
    elif free and (free < 5 * 1024 ** 3 or free_ratio < 0.10):
        level = "warning"
    else:
        level = "ok"
    return {
        "archive_bytes": archive_bytes,
        "total_bytes": total,
        "free_bytes": free,
        "free_ratio": free_ratio,
        "level": level,
    }


def open_path(p):
    if sys.platform.startswith("win"):
        os.startfile(p)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", p])
    else:
        subprocess.Popen(["xdg-open", p])

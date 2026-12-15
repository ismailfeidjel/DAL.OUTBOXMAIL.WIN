"""
OCR تجريبي: استخراج نص المراسلة بـ Tesseract وحقول مقترحة منه.
يعمل محليًا دون إنترنت؛ إن غاب Tesseract يرجع خطأ واضحًا ولا يعطّل البرنامج.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile

from deps import FITZ_OK, fitz

MONTHS = {
    "جانفي": 1, "يناير": 1, "فيفري": 2, "فبراير": 2, "مارس": 3,
    "أفريل": 4, "أبريل": 4, "ماي": 5, "مايو": 5, "جوان": 6, "يونيو": 6,
    "جويلية": 7, "يوليو": 7, "أوت": 8, "أغسطس": 8, "سبتمبر": 9,
    "أكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12,
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4,
    "mai": 5, "juin": 6, "juillet": 7, "août": 8, "aout": 8,
    "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12,
    "decembre": 12,
}

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def tesseract_path():
    # Bundled copy inside the EXE (PyInstaller _internal/tesseract) first.
    bases = [getattr(sys, "_MEIPASS", ""),
             os.path.dirname(os.path.abspath(sys.executable)),
             os.path.dirname(os.path.abspath(__file__))]
    for base in bases:
        if base:
            cand = os.path.join(base, "tesseract", "tesseract.exe")
            if os.path.exists(cand):
                return cand
    found = shutil.which("tesseract")
    if found:
        return found
    for cand in (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                 r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"):
        if os.path.exists(cand):
            return cand
    return None


def ocr_available():
    return tesseract_path() is not None


def _preprocess(path):
    """تكبير الصورة الصغيرة وتحسين تباينها قبل OCR؛ يرجع مسارًا مؤقتًا أو None."""
    try:
        from PIL import Image, ImageOps
    except Exception:
        return None
    try:
        img = Image.open(path).convert("L")
    except Exception:
        return None
    # عرض مستهدف ~2200px (≈265dpi لـA4): تكبير صورة 200dpi إلى الضعف
    # (3300px) كان يجعل Tesseract بطيئًا جدًا ويخنق الواجهة عند الحفظ.
    target = 2200
    if img.width > target:
        img = img.resize((target, max(1, img.height * target // img.width)),
                         Image.LANCZOS)
    elif img.width < 1600:
        img = img.resize((target, max(1, img.height * target // img.width)),
                         Image.LANCZOS)
    img = ImageOps.autocontrast(img)
    fd, tmp = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    img.save(tmp)
    return tmp


def _run_tesseract(exe, path, psm):
    cmd = [exe, path, "stdout", "-l", "ara+fra", "--psm", str(psm)]
    # النسخة المدمجة تحمل بيانات اللغات بجانبها؛ دون هذا لا يجدها Tesseract.
    tessdata = os.path.join(os.path.dirname(os.path.abspath(exe)), "tessdata")
    if os.path.isdir(tessdata):
        cmd += ["--tessdata-dir", tessdata]
    # أولوية منخفضة على Windows حتى لا يخنق Tesseract واجهة البرنامج
    # (خصوصًا مع OCR التلقائي وطابور OCR الخلفي معًا عند الحفظ).
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
        subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    out = subprocess.run(cmd, capture_output=True, timeout=120,
                         creationflags=flags)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.decode("utf-8", "replace").strip()
                           or "فشل OCR")
    return out.stdout.decode("utf-8", "replace").strip()


def _ocr_image(path, quick=False):
    exe = tesseract_path()
    if not exe:
        raise RuntimeError(
            "Tesseract غير مثبت. ثبّته مع اللغتين العربية والفرنسية ثم أعد المحاولة.")
    tmp = _preprocess(path)
    try:
        text = _run_tesseract(exe, tmp or path, 6)
        # إن لم يظهر سطر موضوع، جرّب تقسيم صفحة مختلفًا قبل الاستسلام.
        # quick (OCR التلقائي في نافذة الحفظ): مرور واحد فقط حتى لا
        # يطول العمل في الخلفية أثناء تعبئة النموذج والحفظ.
        if not quick and not extract_fields(text).get("subject"):
            alt = _run_tesseract(exe, tmp or path, 4)
            if extract_fields(alt).get("subject") or len(alt) > len(text):
                text = alt
        return text
    finally:
        if tmp:
            os.remove(tmp)


def ocr_file(path, rotation=0, quick=False):
    """نص ملف PDF (كل الصفحات) أو صورة واحدة.
    quick: الصفحة الأولى فقط ومرور Tesseract واحد (لاقتراح الحقول)."""
    if not path.lower().endswith(".pdf"):
        return _ocr_image(path, quick=quick)
    if not FITZ_OK:
        raise RuntimeError("PyMuPDF غير مثبت، لا يمكن قراءة صفحات PDF.")
    texts = []
    with fitz.open(path) as doc:
        pages = [doc.load_page(0)] if quick and doc.page_count else doc
        for page in pages:
            pix = page.get_pixmap(dpi=250 if quick else 300)
            fd, tmp = tempfile.mkstemp(suffix=".png")
            os.close(fd)
            try:
                pix.save(tmp)
                texts.append(_ocr_image(tmp, quick=quick))
            finally:
                os.remove(tmp)
    return "\n".join(t for t in texts if t)


def _clean(text):
    return re.sub(r"\s+", " ", text or "").strip(" .،؛:|-")


IGNORED_LINE = re.compile(
    r"^(المرجع|المرفقات|المرفق|نسخة\s*(إلى|الى)|المراجع)\b")


def extract_fields(text):
    """حقول مقترحة من نص OCR: الموضوع، المرسل، الرقم، التاريخ، الأهمية.

    أسطر المرجع والمرفقات والنسخ تُتجاهل تمامًا حتى لا تلوث الموضوع
    أو رقم المراسلة أو تاريخها.
    """
    lines = [_clean(ln) for ln in (text or "").splitlines()]
    lines = [ln for ln in lines if ln and not IGNORED_LINE.match(ln)]
    fields = {}

    for i, ln in enumerate(lines):
        # خط مختلف قد يجعل OCR يقرأ "الموضوع" مشوهة، فنقبل صورها الشائعة،
        # وسطرًا يبدأ بـ ب/خ أو ف/ي وحده يكفي لاعتباره الموضوع.
        m = re.search(
            r"(?:الموضوع|الموضع|الموصوع|الموضوعات|ف\s*/\s*ي|ب\s*/\s*خ)"
            r"\s*[:：]?\s*(.+)", ln)
        if m:
            subject = m.group(1)
            # الموضوع قد يمتد لسطر ثانٍ قبل أول فقرة تبدأ بفعل مخاطبة.
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            if nxt and not re.match(
                    r"(يشرفني|أتشرف|اتشرف|أطلب|اطلب|المرسل|إلى|الى|تحية|تنفيذا|تنفيذًا|رقم\b)",
                    nxt) and not re.search(
                    r"\d{1,2}[/.\-]\d{1,2}[/.\-]20\d\d"
                    r"|في\s*[:：]?\s*\d", nxt.translate(_DIGITS)):
                subject += " " + lines[i + 1]
            subject = re.sub(r"^(?:ف|ب)\s*/\s*(?:ي|خ)\s*", "", subject)
            fields["subject"] = _clean(subject)
            break

    for ln in lines:
        m = re.search(r"المرسل\s*[:：]\s*(.+)", ln)
        if m:
            fields["sender"] = _clean(m.group(1))
            break

    # رقم المراسلة المكتوب في الترويسة: "رقم: 57/2026" أو "2026/57"
    # (قد يكون بخط اليد وبينه نقاط)، ولا يؤخذ رقم المرجع أبدًا.
    header = lines[:14]
    for ln in header:
        m = (re.search(r"رقم\s*[:.]?[.\s]*(\d{1,6})\s*/\s*(20\d\d)", ln)
             or re.search(r"رقم\s*[:.]?[.\s]*(20\d\d)\s*/[.\s]*(\d{1,6})", ln))
        if m:
            a, b = m.group(1), m.group(2)
            fields["ref_no"] = b if len(a) == 4 else a
            break
    if "ref_no" not in fields:
        for ln in header:
            m = re.search(r"(?:رقم|N[°o]?|№)\s*[:.]?[.\s]*(\d{1,6})\b", ln)
            if m and len(m.group(1)) != 4:
                fields["ref_no"] = m.group(1)
                break

    # تاريخ الإصدار من الترويسة، لا من سطر المرجع: «بوسعادة في:
    # 15/12/2026» و«في 15 ديسمبر 2026» و15.12.2026 والأرقام العربية
    # والفرنسية. إن لم يوجد في الترويسة يُبحث عن «في: تاريخ» في النص.
    def _valid(year, month, day):
        try:
            from datetime import date as _date
            return _date(year, month, day).isoformat()
        except ValueError:
            return None

    def _date_in(ln):
        ln = ln.translate(_DIGITS)
        for m in re.finditer(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](20\d\d)", ln):
            d, mo, y = (int(x) for x in m.groups())
            if _valid(y, mo, d):
                return _valid(y, mo, d)
        for m in re.finditer(r"(20\d\d)[/.-](\d{1,2})[/.-](\d{1,2})", ln):
            y, mo, d = (int(x) for x in m.groups())
            if _valid(y, mo, d):
                return _valid(y, mo, d)
        for name, month in MONTHS.items():
            m = re.search(r"(\d{1,2})\s+" + re.escape(name) +
                          r"\s+(?:سنة\s+)?(20\d\d)", ln, re.IGNORECASE)
            if m and _valid(int(m.group(2)), month, int(m.group(1))):
                return _valid(int(m.group(2)), month, int(m.group(1)))
        return None

    for ln in header:
        found = _date_in(ln)
        if found:
            fields["ref_date"] = found
            break
    if "ref_date" not in fields:
        for ln in lines:
            if re.search(r"(?:^|\s)في\s*[:：]?", ln):
                found = _date_in(ln)
                if found:
                    fields["ref_date"] = found
                    break

    body = "\n".join(lines)
    if re.search(r"مستعجل|عاجل|أهمية بالغة|اهمية بالغة", body):
        fields["importance"] = "مستعجل"
    m = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", body)
    if m:
        fields["email"] = m.group(0)
    return fields

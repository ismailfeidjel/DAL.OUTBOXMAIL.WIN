"""
أدوات PDF: كتابة ملف المراسلة، إضافة الصفحات، الملف التجريبي.
"""

import io
import os
import shutil
import tempfile

from deps import FITZ_OK, Image, fitz


def make_placeholder_pdf(path, pages=1, label="Sample"):
    """ملف PDF تجريبي بسيط (يُستبدل بالمسح الحقيقي في المرحلة 2)."""
    n = max(1, pages)
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Kids [{kids}] /Count {n} >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i in range(n):
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                    f"/Contents {5 + 2 * i} 0 R /Resources << /Font << /F1 3 0 R >> >> >>")
        stream = f"BT /F1 24 Tf 60 780 Td ({label} - page {i + 1}) Tj ET"
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for o in offs:
        out += f"{o:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF").encode()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(out)


def _prepared_page_image(src, rot):
    with Image.open(src) as opened:
        im = opened.copy()
    if rot:
        im = im.rotate(-rot, expand=True)
    if im.mode not in ("L", "RGB"):
        im = im.convert("RGB")
    return im


def _add_image_page(doc, im, dpi):
    """إضافة صورة إلى PDF بأبعادها الفعلية حسب دقتها، دون إعادة تحجيم البكسلات."""
    width_pt = im.width / float(dpi) * 72
    height_pt = im.height / float(dpi) * 72
    page = doc.new_page(width=width_pt, height=height_pt)
    buffer = io.BytesIO()
    im.save(buffer, "PNG", compress_level=1)
    page.insert_image(page.rect, stream=buffer.getvalue())


def make_pdf_writer(spec, recv_date):
    """spec = [(مسار الصورة، تدوير بالدرجات مع عقارب الساعة، دقة)] بترتيب الصفحات."""
    def writer(path, seq, year):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if FITZ_OK:
            doc = fitz.open()
            try:
                for src, rot, dpi in spec:
                    im = _prepared_page_image(src, rot)
                    _add_image_page(doc, im, dpi)
                    im.close()
                doc.save(path, garbage=4, deflate=True)
            finally:
                doc.close()
            return
        pages = []
        for src, rot, dpi in spec:
            pages.append(_prepared_page_image(src, rot))
        pages[0].save(path, "PDF", resolution=float(spec[0][2]), save_all=True,
                      append_images=pages[1:])
    return writer


IMPORT_IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp", ".gif",
}
IMPORT_EXTENSIONS = IMPORT_IMAGE_EXTENSIONS | {".pdf"}


def import_file_info(path):
    """يتحقق من ملف مستورد ويرجع نوعه وعدد صفحاته قبل إنشاء المراسلة."""
    ext = os.path.splitext(path or "")[1].lower()
    if ext not in IMPORT_EXTENSIONS:
        raise ValueError("الصيغة غير مدعومة. استعمل PDF أو صورة JPG/PNG/TIFF/WebP.")
    if not os.path.isfile(path):
        raise ValueError("الملف غير موجود.")
    if ext == ".pdf":
        if not FITZ_OK:
            raise RuntimeError("مكتبة PyMuPDF غير مثبتة، وهي مطلوبة لاستيراد PDF.")
        try:
            doc = fitz.open(path)
            try:
                if doc.needs_pass:
                    raise ValueError("ملف PDF محمي بكلمة سر، افتح حمايته أولًا.")
                pages = doc.page_count
            finally:
                doc.close()
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f"تعذّر قراءة ملف PDF: {exc}") from exc
        if pages < 1:
            raise ValueError("ملف PDF لا يحتوي على صفحات.")
        return {"kind": "pdf", "pages": pages}
    if Image is None:
        raise RuntimeError("مكتبة Pillow غير مثبتة، وهي مطلوبة لاستيراد الصور.")
    try:
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            pages = int(getattr(image, "n_frames", 1) or 1)
    except Exception as exc:
        raise ValueError(f"تعذّرت قراءة الصورة: {exc}") from exc
    return {"kind": "image", "pages": max(1, pages)}


def _imported_image_frames(path):
    """صور الملف كلها (إطارات TIFF/GIF أيضًا) مع تصحيح اتجاه EXIF."""
    try:
        from PIL import ImageOps
    except ImportError:
        ImageOps = None
    frames = []
    with Image.open(path) as opened:
        for index in range(int(getattr(opened, "n_frames", 1) or 1)):
            opened.seek(index)
            frame = opened.copy()
            if ImageOps is not None:
                frame = ImageOps.exif_transpose(frame)
            if frame.mode not in ("L", "RGB"):
                frame = frame.convert("RGB")
            dpi = opened.info.get("dpi", (200, 200))
            try:
                dpi = float(dpi[0] if isinstance(dpi, (tuple, list)) else dpi)
            except (TypeError, ValueError, IndexError):
                dpi = 200
            frames.append((frame, dpi if 50 <= dpi <= 1200 else 200))
    return frames


def make_import_writer(source_paths, recv_date):
    """كاتب ملف لمراسلة مستوردة: PDF يُنسخ كما هو، والصور تُجمع في PDF دون أي علامة."""
    source_paths = list(source_paths)

    def writer(path, seq, year):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if len(source_paths) == 1 and source_paths[0].lower().endswith(".pdf"):
            if os.path.abspath(source_paths[0]) != os.path.abspath(path):
                shutil.copy2(source_paths[0], path)
            return
        frames = []
        try:
            for source in source_paths:
                frames.extend(_imported_image_frames(source))
            if not frames:
                raise ValueError("لا توجد صفحات صالحة للاستيراد.")
            if FITZ_OK:
                doc = fitz.open()
                try:
                    for image, dpi in frames:
                        _add_image_page(doc, image, dpi)
                    doc.save(path, garbage=4, deflate=True)
                finally:
                    doc.close()
            else:
                images = [image for image, _dpi in frames]
                images[0].save(path, "PDF", resolution=float(frames[0][1]),
                               save_all=True, append_images=images[1:])
        finally:
            for image, _dpi in frames:
                image.close()

    return writer


def append_pages_to_pdf(path, spec):
    """إضافة صفحات ممسوحة إلى نهاية PDF موجود دون ختمها."""
    if not FITZ_OK:
        raise RuntimeError("مكتبة PyMuPDF غير مثبتة، وهي مطلوبة لإضافة صفحات إلى PDF موجود.")
    doc = fitz.open(path)
    tmp = None
    try:
        for src, rot, dpi in spec:
            im = _prepared_page_image(src, rot)
            _add_image_page(doc, im, dpi)
            im.close()
        fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=os.path.dirname(path))
        os.close(fd)
        os.remove(tmp)
        doc.save(tmp, garbage=4, deflate=True)
    finally:
        doc.close()
    os.replace(tmp, path)


def truncate_pdf(path, page_count):
    """حذف الصفحات الزائدة عن العدد المطلوب (للتراجع عن إضافة صفحات)."""
    if not FITZ_OK:
        raise RuntimeError("مكتبة PyMuPDF غير مثبتة.")
    doc = fitz.open(path)
    tmp = None
    try:
        if doc.page_count > page_count:
            doc.delete_pages(page_count, doc.page_count - 1)
        fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=os.path.dirname(path))
        os.close(fd)
        os.remove(tmp)
        doc.save(tmp, garbage=4, deflate=True)
    finally:
        doc.close()
    os.replace(tmp, path)

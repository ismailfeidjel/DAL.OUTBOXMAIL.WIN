"""
استيراد المرسل إليهم من ملف Excel أو CSV.
"""

import csv
import difflib
import os
import re

from config import CATEGORIES, CATEGORY_MIGRATION
from database import db
from repository import add_sender


IMPORT_HEADERS = {
    "الاسم": "name", "اسم الجهة": "name", "الجهة": "name",
    "المرسل إليه": "name", "اسم المرسل إليه": "name", "name": "name",
    "التصنيف": "category", "category": "category",
    "العنوان": "address", "address": "address",
    "الهاتف": "phone", "رقم الهاتف": "phone", "phone": "phone",
    "ملاحظات": "notes", "notes": "notes",
}
CATEGORY_ALIASES = {**{c: c for c in CATEGORIES}, **CATEGORY_MIGRATION,
                    "اخرى": "أخرى"}


def _import_cell(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def read_sender_import_file(path):
    """قراءة جهات من Excel أو CSV اعتمادًا على عناوين الأعمدة في الصف الأول."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".csv":
        with open(path, "rb") as f:
            raw = f.read()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1256")
        lines = text.splitlines()
        delimiter = ";" if lines and lines[0].count(";") >= lines[0].count(",") else ","
        rows = list(csv.reader(lines, delimiter=delimiter))
    elif ext in (".xlsx", ".xlsm"):
        try:
            from openpyxl import load_workbook
        except ImportError as e:
            raise RuntimeError("مكتبة openpyxl غير مثبتة، وهي مطلوبة لاستيراد Excel.") from e
        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            rows = [list(r) for r in wb.active.iter_rows(values_only=True)]
        finally:
            wb.close()
    else:
        raise ValueError("صيغة الملف غير مدعومة. اختر Excel بصيغة xlsx أو ملف CSV.")

    if not rows:
        raise ValueError("الملف فارغ.")
    fields = {}
    for i, header in enumerate(rows[0]):
        key = re.sub(r"\s+", " ", _import_cell(header).replace("_", " ")).strip().lower()
        field = IMPORT_HEADERS.get(key)
        if field and field not in fields.values():
            fields[i] = field
    if "name" not in fields.values():
        raise ValueError("لم يتم العثور على عمود الاسم. العناوين المتوقعة: "
                         "الاسم، التصنيف، العنوان، الهاتف، ملاحظات.")
    result = []
    for row_no, row in enumerate(rows[1:], 2):
        if not any(_import_cell(c) for c in row):
            continue
        item = {"_row": row_no, "name": "", "category": "أخرى",
                "address": "", "phone": "", "notes": ""}
        for i, field in fields.items():
            item[field] = _import_cell(row[i] if i < len(row) else "")
        item["category"] = CATEGORY_ALIASES.get(item["category"],
                                                item["category"] or "أخرى")
        result.append(item)
    return result


def import_senders(rows):
    summary = dict(added=0, skipped=0, similar=0, errors=[])
    for row in rows:
        name = row.get("name", "").strip()
        if not name:
            summary["errors"].append(f"الصف {row.get('_row', '?')}: الاسم فارغ.")
            continue
        with db() as c:
            names = [r["name"] for r in c.execute("SELECT name FROM senders")]
        if name.casefold() in {n.casefold() for n in names}:
            summary["skipped"] += 1
            continue
        if any(difflib.SequenceMatcher(None, name, n).ratio() >= 0.85 for n in names):
            summary["similar"] += 1
        if row.get("category") not in CATEGORIES:
            summary["errors"].append(
                f"الصف {row.get('_row', '?')}: تصنيف غير صحيح «{row.get('category')}».")
            continue
        try:
            add_sender(row)
            summary["added"] += 1
        except Exception as e:
            summary["errors"].append(f"الصف {row.get('_row', '?')}: {e}")
    return summary

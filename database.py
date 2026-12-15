"""
قاعدة البيانات SQLite: الاتصال، الجداول، الإعدادات، النسخ الاحتياطي الأسبوعي.
"""

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta

import paths
from config import CATEGORY_MIGRATION
from paths import safe_name


@contextmanager
def db():
    if paths.READ_ONLY:
        uri = "file:" + paths.DB_PATH.replace("\\", "/") + "?mode=ro"
        c = sqlite3.connect(uri, uri=True)
    else:
        c = sqlite3.connect(paths.DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    # طابور OCR الخلفي يكتب في القاعدة نفسها؛ انتظار قصير بدل خطأ
    # «database is locked» أو تجميد ظاهر عند الحفظ.
    c.execute("PRAGMA busy_timeout=10000")
    try:
        yield c
        c.commit()
    finally:
        c.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS senders(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    category TEXT NOT NULL DEFAULT 'أخرى',
    address TEXT DEFAULT '', phone TEXT DEFAULT '', notes TEXT DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    folder_name TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS departments(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    address TEXT DEFAULT '', phone TEXT DEFAULT '', notes TEXT DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS counters(year INTEGER PRIMARY KEY, last_seq INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS mail(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    year INTEGER NOT NULL, seq INTEGER NOT NULL,
    received_date TEXT NOT NULL, scan_date TEXT NOT NULL,
    sender_id INTEGER NOT NULL REFERENCES senders(id),
    dept_id INTEGER REFERENCES departments(id),
    subject TEXT NOT NULL,
    importance TEXT NOT NULL DEFAULT 'عادي',
    reply_status TEXT NOT NULL DEFAULT 'none',
    due_date TEXT DEFAULT '', reply_no TEXT DEFAULT '', reply_date TEXT DEFAULT '',
    ref_no TEXT DEFAULT '', ref_date TEXT DEFAULT '',
    pages INTEGER NOT NULL DEFAULT 1,
    rel_path TEXT NOT NULL, notes TEXT DEFAULT '',
    deleted_at TEXT DEFAULT '', trash_original_path TEXT DEFAULT '',
    ocr_text TEXT DEFAULT '', ocr_status TEXT DEFAULT '',
    doc_type TEXT NOT NULL DEFAULT 'رسالة',
    dispatch_status TEXT NOT NULL DEFAULT 'لم تُرسل بعد',
    dispatch_method TEXT DEFAULT '', dispatch_date TEXT DEFAULT '',
    attachments_count INTEGER NOT NULL DEFAULT 0,
    UNIQUE(year, seq));
CREATE TABLE IF NOT EXISTS mail_recipients(
    mail_id INTEGER NOT NULL REFERENCES mail(id) ON DELETE CASCADE,
    sender_id INTEGER NOT NULL REFERENCES senders(id),
    position INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(mail_id, sender_id));
CREATE INDEX IF NOT EXISTS idx_mail_recipients_sender
    ON mail_recipients(sender_id);
"""
# أعمدة تُضاف تلقائيًا للقواعد القديمة (Migration): (جدول، عمود، تعريف)
MIGRATIONS = [
    ("senders", "category", "TEXT NOT NULL DEFAULT 'أخرى'"),
    ("senders", "address", "TEXT DEFAULT ''"),
    ("senders", "phone", "TEXT DEFAULT ''"),
    ("senders", "notes", "TEXT DEFAULT ''"),
    ("senders", "active", "INTEGER NOT NULL DEFAULT 1"),
    ("senders", "folder_name", "TEXT NOT NULL DEFAULT ''"),
    ("departments", "address", "TEXT DEFAULT ''"),
    ("departments", "phone", "TEXT DEFAULT ''"),
    ("departments", "notes", "TEXT DEFAULT ''"),
    ("departments", "active", "INTEGER NOT NULL DEFAULT 1"),
    ("mail", "year", "INTEGER NOT NULL DEFAULT 0"),
    ("mail", "seq", "INTEGER NOT NULL DEFAULT 0"),
    ("mail", "received_date", "TEXT NOT NULL DEFAULT ''"),
    ("mail", "scan_date", "TEXT NOT NULL DEFAULT ''"),
    ("mail", "sender_id", "INTEGER"),
    ("mail", "dept_id", "INTEGER"),
    ("mail", "subject", "TEXT NOT NULL DEFAULT ''"),
    ("mail", "importance", "TEXT NOT NULL DEFAULT 'عادي'"),
    ("mail", "reply_status", "TEXT NOT NULL DEFAULT 'none'"),
    ("mail", "due_date", "TEXT DEFAULT ''"),
    ("mail", "reply_no", "TEXT DEFAULT ''"),
    ("mail", "reply_date", "TEXT DEFAULT ''"),
    ("mail", "ref_no", "TEXT DEFAULT ''"),
    ("mail", "ref_date", "TEXT DEFAULT ''"),
    ("mail", "pages", "INTEGER NOT NULL DEFAULT 1"),
    ("mail", "rel_path", "TEXT NOT NULL DEFAULT ''"),
    ("mail", "notes", "TEXT DEFAULT ''"),
    ("mail", "deleted_at", "TEXT DEFAULT ''"),
    ("mail", "trash_original_path", "TEXT DEFAULT ''"),
    ("mail", "ocr_text", "TEXT DEFAULT ''"),
    ("mail", "ocr_status", "TEXT DEFAULT ''"),
    ("mail", "doc_type", "TEXT NOT NULL DEFAULT 'رسالة'"),
    ("mail", "dispatch_status", "TEXT NOT NULL DEFAULT 'لم تُرسل بعد'"),
    ("mail", "dispatch_method", "TEXT DEFAULT ''"),
    ("mail", "dispatch_date", "TEXT DEFAULT ''"),
    ("mail", "attachments_count", "INTEGER NOT NULL DEFAULT 0"),
]


def init_db():
    if paths.READ_ONLY:
        return
    with db() as c:
        c.executescript(SCHEMA)
        for table, col, ddl in MIGRATIONS:
            cols = [r["name"] for r in c.execute(f"PRAGMA table_info({table})")]
            if col not in cols:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
        # تعبئة جدول المرسل إليهم المتعددين من المرسل الرئيسي القديم.
        c.execute(
            "INSERT OR IGNORE INTO mail_recipients(mail_id,sender_id,position) "
            "SELECT id,sender_id,0 FROM mail WHERE sender_id IS NOT NULL")
        for old, new in CATEGORY_MIGRATION.items():
            c.execute("UPDATE senders SET category=? WHERE category=?", (new, old))
        # تعبئة اسم مجلدات المرسل إليهم القدامى مع منع تصادم الأسماء بعد التنظيف.
        used = {r["folder_name"].casefold() for r in c.execute(
            "SELECT folder_name FROM senders WHERE folder_name<>''")}
        for r in c.execute(
                "SELECT id,name,folder_name FROM senders ORDER BY id").fetchall():
            if r["folder_name"]:
                continue
            base = safe_name(r["name"])
            cand, n = base, 2
            while cand.casefold() in used:
                suffix = f"_{n}"
                cand = f"{base[:100 - len(suffix)]}{suffix}"
                n += 1
            used.add(cand.casefold())
            c.execute("UPDATE senders SET folder_name=? WHERE id=?", (cand, r["id"]))


def get_setting(key, default=""):
    with db() as c:
        r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def set_setting(key, value):
    if paths.READ_ONLY:
        return
    with db() as c:
        c.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def weekly_backup():
    """نسخة أسبوعية للقاعدة، ويُحتفظ بآخر 8 نسخ. يرجع تاريخ آخر نسخة."""
    paths.BACKUP_WARNING = ""
    if paths.READ_ONLY:
        return get_setting("last_backup") or ""
    last = get_setting("last_backup")
    need = True
    if last:
        try:
            need = datetime.now() - datetime.fromisoformat(last) >= timedelta(days=7)
        except ValueError:
            need = True
    if need:
        try:
            os.makedirs(paths.BACKUP_DIR, exist_ok=True)
            now = datetime.now()
            dst = os.path.join(paths.BACKUP_DIR, f"data_{now:%Y%m%d_%H%M%S}.db")
            base, ext = os.path.splitext(dst)
            n = 2
            while os.path.exists(dst):
                dst = f"{base}_{n}{ext}"
                n += 1
            src = sqlite3.connect(paths.DB_PATH)
            out = sqlite3.connect(dst)
            try:
                src.backup(out)
            finally:
                out.close()
                src.close()
            set_setting("last_backup", now.isoformat(timespec="seconds"))
            files = sorted(f for f in os.listdir(paths.BACKUP_DIR)
                           if f.startswith("data_") and f.endswith(".db"))
            for old in files[:-8]:
                try:
                    os.remove(os.path.join(paths.BACKUP_DIR, old))
                except OSError:
                    pass
        except (OSError, sqlite3.Error) as e:
            paths.BACKUP_WARNING = f"تعذّر إنشاء النسخة الاحتياطية: {e}"
    return get_setting("last_backup")

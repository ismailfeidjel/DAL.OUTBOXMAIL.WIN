"""
كلمة السر للبريد السري (تُخزَّن مشفّرة).
"""

import hashlib
import secrets

from database import get_setting, set_setting


def _hash_pw(pw, salt_hex):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt_hex), 120_000).hex()


def set_password(pw):
    salt = secrets.token_hex(16)
    set_setting("pw_salt", salt)
    set_setting("pw_hash", _hash_pw(pw, salt))


def check_password(pw):
    h, s = get_setting("pw_hash"), get_setting("pw_salt")
    return bool(h and s) and secrets.compare_digest(_hash_pw(pw, s), h)

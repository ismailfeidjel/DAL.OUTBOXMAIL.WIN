"""Patch config.py setting lines as raw bytes for the production build.

Byte patching touches only the ASCII setting lines, so the Arabic text in
config.py can never be corrupted by PowerShell text encoding.
Usage: python patch_config.py smoke|production
"""

import re
import sys
from pathlib import Path

SETTINGS = {
    "smoke": [(rb"SIMULATE_SCANNER", b"True")],
    "production": [
        (rb"USE_D_DRIVE", b"True"),
        (rb"SIMULATE_SCANNER", b"False"),
        (rb"SEED_SAMPLE", b"False"),
        (rb"INTERNAL_PDF_READER", b"False"),
    ],
}


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode not in SETTINGS:
        raise SystemExit("usage: python patch_config.py smoke|production")
    path = Path(__file__).with_name("config.py")
    data = path.read_bytes()
    for name, value in SETTINGS[mode]:
        data, count = re.subn(rb"(?m)^" + name + rb".*$",
                              name + b" = " + value, data)
        if count != 1:
            raise SystemExit(f"setting not found in config.py: {name.decode()}")
    path.write_bytes(data)


if __name__ == "__main__":
    main()

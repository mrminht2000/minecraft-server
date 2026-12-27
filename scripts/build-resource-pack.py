#!/usr/bin/env python3
"""Zip resourcepack/pack into resourcepack/mc1-pack.zip and write its SHA-1 into docker-compose.yml.

Run after every change of the pack. With --check: write nothing, fail when the zip or the SHA-1 is out of date.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE, ZIP, COMPOSE = ROOT / "resourcepack/pack", ROOT / "resourcepack/mc1-pack.zip", ROOT / "docker-compose.yml"
SHA_LINE = re.compile(rb'(RESOURCE_PACK_SHA1: ")[0-9a-f]*(")')


def build() -> bytes:
    """The same bytes on every machine: fixed order and times, no compression, JSON rewritten (CRLF checkouts)."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as zf:
        for path in sorted((p for p in SOURCE.rglob("*") if p.is_file()), key=lambda p: p.relative_to(SOURCE).as_posix()):
            data = path.read_bytes()
            if path.suffix in {".json", ".mcmeta"}:
                data = json.dumps(json.loads(data), ensure_ascii=False, indent=2).encode("utf-8")
            info = zipfile.ZipInfo(path.relative_to(SOURCE).as_posix(), (2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)
    return out.getvalue()


def main() -> None:
    data, compose = build(), COMPOSE.read_bytes()
    sha1 = hashlib.sha1(data).hexdigest()
    wanted, found = SHA_LINE.subn(rb"\g<1>" + sha1.encode() + rb"\g<2>", compose)
    if found != 1:
        raise SystemExit("docker-compose.yml needs exactly one RESOURCE_PACK_SHA1 line")
    if "--check" in sys.argv[1:]:
        if wanted != compose or not ZIP.is_file() or ZIP.read_bytes() != data:
            raise SystemExit("Resource pack is out of date: run python3 scripts/build-resource-pack.py and commit the result")
    else:
        ZIP.write_bytes(data)
        COMPOSE.write_bytes(wanted)
    print(f"[OK] {ZIP.name} {len(data)} bytes, SHA-1 {sha1}")


if __name__ == "__main__":
    main()

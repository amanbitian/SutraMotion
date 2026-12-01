from __future__ import annotations
import json
from pathlib import Path
from sutramotion.engine.hashing import file_sha256


def verify_entry(entry: Path) -> tuple[bool, str | None]:
    marker=entry/"meta.json"
    if not marker.is_file():return False,"completion marker missing"
    try: meta=json.loads(marker.read_text(encoding="utf-8"))
    except Exception:return False,"metadata unreadable"
    for name,expected in meta.get("outputs",{}).items():
        path=(entry/name).resolve()
        if not path.is_relative_to(entry.resolve()):return False,"output path escapes cache entry"
        if not path.is_file():return False,f"output missing: {name}"
        if path.stat().st_size!=expected.get("bytes") or file_sha256(path)!=expected.get("sha256"):return False,f"output verification failed: {name}"
    return True,None

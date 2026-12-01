from __future__ import annotations
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any
from contextlib import contextmanager
from sutramotion.engine.locking import file_lock
from sutramotion.engine.hashing import file_sha256


class Cache:
    def __init__(self, root: Path) -> None:
        self.root = root
        (root / "tmp").mkdir(parents=True, exist_ok=True)

    def entry(self, node: str, key: str) -> Path:
        return self.root / node / key[:2] / key

    @contextmanager
    def lock(self, node: str, key: str):
        path = self.entry(node, key).with_suffix(".lock")
        path.parent.mkdir(parents=True, exist_ok=True)
        with file_lock(path):
            yield

    def valid(self, node: str, key: str) -> bool:
        entry = self.entry(node, key)
        marker = entry / "meta.json"
        if not marker.is_file(): return False
        try:
            meta = json.loads(marker.read_text(encoding="utf-8"))
            if meta.get("node") != node or meta.get("key") != key: return False
            for name, record in meta["outputs"].items():
                output = (entry / name).resolve()
                if not output.is_relative_to(entry.resolve()) or not output.is_file(): return False
                if output.stat().st_size != record["bytes"] or file_sha256(output) != record["sha256"]: return False
            return True
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def commit(self, node: str, key: str, work: Path, outputs: list[str], *, inputs: dict[str, Any] | None = None, extra: dict[str, Any] | None = None) -> Path:
        dest = self.entry(node, key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix=f"{key[:8]}-", dir=self.root / "tmp"))
        try:
            records: dict[str, dict[str, Any]] = {}
            for name in outputs:
                src = (work / name).resolve()
                if not src.is_file(): raise FileNotFoundError(src)
                shutil.copy2(src, stage / name)
                records[name] = {"bytes": (stage / name).stat().st_size, "sha256": file_sha256(stage / name)}
            meta = {"node": node, "key": key, "inputs": inputs or {}, "outputs": records, **(extra or {})}
            (stage / "meta.json.tmp").write_text(json.dumps(meta, sort_keys=True, indent=2), encoding="utf-8")
            os.replace(stage / "meta.json.tmp", stage / "meta.json")
            if dest.exists():
                old = dest.with_name(dest.name + ".corrupt")
                if old.exists(): shutil.rmtree(old)
                os.replace(dest, old)
                shutil.rmtree(old, ignore_errors=True)
            os.replace(stage, dest)
            return dest
        except Exception:
            shutil.rmtree(stage, ignore_errors=True)
            raise

    def gc(self, pinned: set[str] | None = None, *, dry_run: bool = True) -> list[tuple[Path, int]]:
        pinned = pinned or set(); results=[]
        for meta_path in self.root.glob("*/*/*/meta.json"):
            entry=meta_path.parent
            try: meta=json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception: continue
            if meta.get("key") in pinned: continue
            size=sum(p.stat().st_size for p in entry.rglob("*") if p.is_file())
            results.append((entry,size))
            if not dry_run: shutil.rmtree(entry)
        return results

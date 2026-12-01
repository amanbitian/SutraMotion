from __future__ import annotations
import json
from pathlib import Path


class Pins:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> set[str]:
        if not self.path.exists(): return set()
        return set(json.loads(self.path.read_text(encoding="utf-8")))

    def add(self, key: str) -> None:
        values=self.load(); values.add(key); self.path.parent.mkdir(parents=True,exist_ok=True)
        self.path.write_text(json.dumps(sorted(values),indent=2),encoding="utf-8")

    def remove(self, key: str) -> None:
        values=self.load(); values.discard(key); self.path.parent.mkdir(parents=True,exist_ok=True)
        self.path.write_text(json.dumps(sorted(values),indent=2),encoding="utf-8")

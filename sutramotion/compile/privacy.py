from __future__ import annotations
import re
from pathlib import Path
from sutramotion.util.paths import private_path

BUILTINS = (
    ("URL", re.compile(r"https?://\S+|www\.\S+", re.I)),
    ("email address", re.compile(r"\b[^\s@]+@[^\s@]+\.[^\s@]+\b")),
    ("absolute path", re.compile(r"(?<!\w)/(?:home|media|mnt|private)/\S+")),
    ("percentage mix", re.compile(r"\b\d+(?:\.\d+)?\s*%")),
)


def load_denylist(root: Path, name: str = "denylist.txt") -> list[re.Pattern[str]]:
    path = private_path(root, name)
    if not path.exists():
        return []
    patterns: list[re.Pattern[str]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        term = raw.strip()
        if not term or term.startswith("#"):
            continue
        try:
            patterns.append(re.compile(term[3:], re.I) if term.startswith("re:") else re.compile(re.escape(term), re.I))
        except re.error as exc:
            raise ValueError("private denylist contains an invalid regular expression") from exc
    return patterns


def scan(text: str, *, root: Path, denylist: list[re.Pattern[str]] | None = None,
         allow_percentages: bool = False) -> list[str]:
    hits = [label for label, pattern in BUILTINS
            if (not allow_percentages or label != "percentage mix") and pattern.search(text)]
    for pattern in denylist if denylist is not None else load_denylist(root):
        if pattern.search(text):
            hits.append("denylist match")
    return hits

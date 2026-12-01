from __future__ import annotations

from pathlib import Path
import inspect


def rooted_path(root: Path, relative: str) -> Path:
    candidate = Path(relative)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("path must stay inside its configured root")
    base = root.resolve()
    resolved = (base / candidate).resolve()
    if not resolved.is_relative_to(base):
        raise ValueError("path escapes its configured root")
    return resolved


def private_path(root: Path, relative: str) -> Path:
    """Private files are available only to the privacy scanner and TTS providers."""
    caller = inspect.currentframe().f_back
    module = caller.f_globals.get("__name__", "") if caller else ""
    allowed = module == "sutramotion.compile.privacy" or module.startswith("sutramotion.providers.tts")
    if not allowed:
        raise PermissionError("private path access is restricted to privacy and TTS providers")
    return rooted_path(root / "private", relative)

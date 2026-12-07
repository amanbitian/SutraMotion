"""Resolve the configured engines, including existing Windows clone installations."""
from __future__ import annotations

import json
import os
from pathlib import Path


def engine_path(engine: str, field: str, variable: str) -> Path:
    from sutramotion.services.presenter_profiles import clone_database

    if value := os.environ.get(variable):
        return Path(value).expanduser().resolve()
    directory = clone_database().parent
    settings = directory / "engines.json"
    if os.name == "nt" and settings.is_file():
        value = json.loads(settings.read_text(encoding="utf-8-sig")).get(engine, {}).get(field)
        if isinstance(value, str) and value:
            return (directory / value).resolve()
    return directory / ".engine-not-configured"


def offline_environment(work: Path) -> dict[str, str]:
    db = work / "miopen" / "userdb"
    (db / "miopen-lockfiles").mkdir(parents=True, exist_ok=True)
    cache = work / "miopen" / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    return {**os.environ, "PYTHONUTF8":"1", "HF_HUB_OFFLINE":"1", "TRANSFORMERS_OFFLINE":"1",
            "MIOPEN_USER_DB_PATH":str(db), "MIOPEN_CUSTOM_CACHE_DIR":str(cache),
            "MIOPEN_DEBUG_DISABLE_USER_DB":"1", "MIOPEN_DEBUG_DISABLE_FIND_DB":"1"}

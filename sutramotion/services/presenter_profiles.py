"""Read the existing clone's profile catalogue without changing its database."""
from __future__ import annotations

import os
import json
import sqlite3
from pathlib import Path


def clone_database() -> Path:
    default = (r"F:\AAA Project\HeyGen clone\.studio\studio.sqlite3" if os.name == "nt" else
               "/mnt/f/AAA Project/HeyGen clone/.studio/studio.sqlite3")
    return Path(os.environ.get("SUTRAMOTION_CLONE_DATABASE", default))


def profiles(path: Path) -> list[dict]:
    if not path.is_file():
        raise FileNotFoundError("Clone profile database not found; set SUTRAMOTION_CLONE_DATABASE")
    # Immutable mode avoids creating SQLite sidecars in the source directory. It
    # cannot see an active WAL, so refuse the read instead of returning stale data.
    if Path(str(path) + "-wal").exists():
        raise RuntimeError("Clone database has an active write-ahead log; close the clone and retry")
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("""SELECT p.id, p.kind, p.name, p.active_version,
            v.number AS version, p.created FROM profiles p
            LEFT JOIN versions v ON v.id=p.active_version AND v.profile_id=p.id
            WHERE p.kind IN ('voice','presenter') ORDER BY p.kind,p.name""").fetchall()
        return [{**dict(row), "consent": "not recorded in SutraMotion"} for row in rows]


def rendered_assets(path: Path) -> list[dict]:
    profiles(path)
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("SELECT id,name,info FROM assets WHERE kind='render' ORDER BY created DESC").fetchall()
        return [{"id": row["id"], "name": row["name"], "info": json.loads(row["info"])} for row in rows]


def training_assets(path: Path) -> list[dict]:
    profiles(path)
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True) as db:
        return [{"id": row[0], "name": row[1]} for row in
                db.execute("SELECT id,name FROM assets WHERE kind IN ('audio','video') ORDER BY created DESC")]


def training_asset(path: Path, asset_id: str) -> Path:
    profiles(path)
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True) as db:
        row = db.execute("SELECT filename FROM assets WHERE id=? AND kind IN ('audio','video')", (asset_id,)).fetchone()
    media = (path.parent / "media").resolve()
    result = (media / row[0]).resolve() if row else None
    if not result or result.parent != media or not result.is_file():
        raise ValueError("Training recording was not found")
    return result


def rendered_asset(path: Path, asset_id: str) -> Path:
    profiles(path)
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True) as db:
        row = db.execute("SELECT filename FROM assets WHERE id=? AND kind='render'", (asset_id,)).fetchone()
    if not row:
        raise ValueError("Presenter render was not found")
    media = (path.parent / "media").resolve()
    source = (media / row[0]).resolve()
    if source.parent != media or not source.is_file():
        raise ValueError("Presenter render is missing or outside the clone media directory")
    return source


def presenter_reference(path: Path, profile_id: str) -> dict:
    from sutramotion.services.presenter_local_profiles import reference
    if local := reference(profile_id, "presenter"):
        return local
    profiles(path)
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("""SELECT v.id,v.settings FROM profiles p JOIN versions v
            ON v.id=p.active_version AND v.profile_id=p.id
            WHERE p.id=? AND p.kind='presenter'""", (profile_id,)).fetchone()
        if not row:
            raise ValueError("Presenter profile or its active version was not found")
        settings = json.loads(row["settings"])
        asset = db.execute("SELECT filename FROM assets WHERE id=? AND kind='video'", (settings.get("take"),)).fetchone()
        if not asset:
            raise ValueError("Presenter recording was not found")
        media = (path.parent / "media").resolve()
        source = (media / asset["filename"]).resolve()
        if source.parent != media or not source.is_file():
            raise ValueError("Presenter recording is missing or outside the clone media directory")
        return {"version_id": row["id"], "settings": settings, "video": source}


def voice_reference(path: Path, profile_id: str) -> dict:
    """Resolve an active voice version and its local asset, without trusting paths in the database."""
    from sutramotion.services.presenter_local_profiles import reference
    if local := reference(profile_id, "voice"):
        return local
    profiles(path)  # Apply the same read-only and active-WAL checks.
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("""SELECT v.id, v.settings FROM profiles p JOIN versions v
            ON v.id=p.active_version AND v.profile_id=p.id
            WHERE p.id=? AND p.kind='voice'""", (profile_id,)).fetchone()
        if not row:
            raise ValueError("Voice profile or its active version was not found")
        settings = json.loads(row["settings"])
        if settings.get("engine") != "voxcpm":
            raise ValueError("This profile does not use VoxCPM2")
        asset = db.execute("SELECT filename FROM assets WHERE id=?", (settings.get("reference"),)).fetchone()
        if not asset:
            raise ValueError("Voice reference asset was not found")
        media = (path.parent / "media").resolve()
        reference = (media / asset["filename"]).resolve()
        if reference.parent != media or not reference.is_file():
            raise ValueError("Voice reference is missing or outside the clone media directory")
        checkpoint = None
        if settings.get("checkpoint"):
            item = db.execute("SELECT filename FROM assets WHERE id=?", (settings["checkpoint"],)).fetchone()
            if not item:
                raise ValueError("Voice checkpoint asset was not found")
            checkpoint = (media / item["filename"]).resolve()
            if checkpoint.parent != media or not checkpoint.is_file():
                raise ValueError("Voice checkpoint is missing or outside the clone media directory")
        return {"version_id": row["id"], "settings": settings, "reference": reference,
                "checkpoint": checkpoint}

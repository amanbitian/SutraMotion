"""Local reference profiles. Clone catalogue records remain read-only."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import Field, model_validator

from sutramotion.jobs.queue import JobQueue
from sutramotion.models.base import Strict


class Profile(Strict):
    id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    revision: int = Field(default=0, ge=0)
    kind: Literal["voice", "presenter"]
    name: str = Field(min_length=1, max_length=100)
    asset: str = Field(pattern=r"^[a-f0-9]{32}$")
    start: float = Field(default=0, ge=0, lt=120)
    end: float = Field(gt=0, le=120)
    transcript: str = Field(default="", max_length=3500)
    delivery: str = Field(default="", max_length=250)
    zoom: float = Field(default=1, ge=1, le=2.5)
    x: int = Field(default=0, ge=-100, le=100)
    y: int = Field(default=0, ge=-100, le=100)

    @model_validator(mode="after")
    def validate_trim(self):
        if self.end <= self.start:
            raise ValueError("The end of the reference trim must follow its start")
        if self.kind == "voice" and not 1 <= self.end - self.start <= 30:
            raise ValueError("Choose a voice reference between 1 and 30 seconds")
        return self


def catalogue(db: sqlite3.Connection) -> list[dict]:
    rows = db.execute("""SELECT p.id,p.kind,p.name,p.version_id,p.number,p.created_at,p.media,p.settings
        FROM presenter_profile_versions p WHERE p.number=(SELECT max(number) FROM presenter_profile_versions WHERE id=p.id)
        ORDER BY p.created_at DESC""")
    return [{"id":row[0], "kind":row[1], "name":row[2], "active_version":row[3], "version":row[4],
             "created":row[5], "asset":row[6], "settings":json.loads(row[7]), "consent":"not recorded in SutraMotion",
             "local":True} for row in rows]


def save(root: Path, queue: JobQueue, request: Profile) -> dict:
    from sutramotion.services.presenter_editor import asset_path
    import soundfile as sf

    profile_id = request.id or uuid4().hex
    version = uuid4().hex
    with closing(queue.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        asset = asset_path(root, db, request.asset)
        valid = {".wav"} if request.kind == "voice" else {".mp4"}
        if asset.suffix not in valid:
            raise ValueError("Choose an audio recording for a voice or a video for a presenter")
        if request.kind == "voice" and request.end > sf.info(asset).duration:
            raise ValueError("Reference trim exceeds the length of the recording")
        previous = db.execute("SELECT kind,number FROM presenter_profile_versions WHERE id=? ORDER BY number DESC LIMIT 1",
                              (profile_id,)).fetchone()
        if (previous and (previous[0] != request.kind or previous[1] != request.revision)) or (not previous and request.id):
            raise ValueError("The profile changed. Reload its latest version before saving.")
        number = 1 if not previous else previous[1] + 1
        settings = request.model_dump(include={"start","end","transcript","delivery","zoom","x","y"})
        if request.kind == "voice":
            settings.update(engine="voxcpm", mode="continuation" if request.transcript else "direction")
        db.execute("INSERT INTO presenter_profile_versions VALUES(?,?,?,?,?,?,?,?)",
                   (profile_id, version, number, request.name, request.kind, request.asset,
                    json.dumps(settings), datetime.now(UTC).isoformat()))
    return {"id":profile_id, "active_version":version, "version":number}


def reference(profile_id: str, kind: str) -> dict | None:
    from sutramotion.api.app import DB, ROOT
    from sutramotion.services.presenter_editor import asset_path

    if not DB.is_file():
        return None
    with closing(sqlite3.connect(DB)) as db:
        try:
            row = db.execute("""SELECT version_id,settings,media FROM presenter_profile_versions
                WHERE id=? AND kind=? ORDER BY number DESC LIMIT 1""", (profile_id, kind)).fetchone()
        except sqlite3.OperationalError as exc:
            if "no such table" in str(exc):
                return None
            raise
        if not row:
            return None
        source = asset_path(ROOT, db, row[2])
    result = {"version_id":row[0], "settings":json.loads(row[1])}
    if kind == "voice":
        return {**result, "reference":source, "checkpoint":None}
    return {**result, "video":source}

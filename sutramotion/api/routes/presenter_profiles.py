from datetime import datetime, timezone
from contextlib import closing
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from typing import Literal

from sutramotion.api.auth import current_user, require_role, check_csrf
from sutramotion.services import presenter_profiles
import sqlite3

router = APIRouter(prefix="/api/presenter-studio")


def catalogue(db):
    from sutramotion.services.presenter_local_profiles import catalogue as local_profiles

    local = local_profiles(db)
    try:
        imported = presenter_profiles.profiles(presenter_profiles.clone_database())
    except (OSError, RuntimeError, sqlite3.Error):
        if not local:
            raise
        imported = []
    return [*local, *imported]


@router.get("/profiles")
def list_profiles(user=Depends(current_user)):
    try:
        from sutramotion.api.app import connect
        with closing(connect()) as db:
            rows = catalogue(db)
            for row in rows:
                record = db.execute("SELECT subject, recorded_at FROM presenter_consents WHERE profile_id=? AND version_id=?",
                                    (row["id"], row["active_version"])).fetchone()
                if record:
                    row["consent"] = f"Recorded for {record['subject']} on {record['recorded_at']}"
                    audio = db.execute("SELECT asset FROM presenter_consent_audio WHERE profile_id=? AND version_id=?",
                                       (row["id"], row["active_version"])).fetchone()
                    if audio and user["role"] in {"owner", "producer"}:
                        row["consent_audio"] = audio[0]
                if user["role"] not in {"owner", "producer"}:
                    row.pop("settings", None)
                    row.pop("asset", None)
        return {"profiles": rows}
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        raise HTTPException(503, str(exc)) from exc


class ConsentBody(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    statement: str = Field(min_length=10, max_length=2000)
    audio: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


class BatchBody(BaseModel):
    title: str = Field(min_length=1, max_length=2400)
    script: str = Field(min_length=2, max_length=50000)
    csv: str = Field(min_length=1, max_length=500000)
    format: str = "youtube"


class DocumentBody(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    data: str = Field(min_length=1, max_length=13_400_000)
    instruction: str = Field(default="", max_length=1000)


class CompositionBody(BaseModel):
    asset_id: str = Field(min_length=1, max_length=128)
    layout: Literal["full", "side", "bubble"] = "bubble"
    color: str = Field(default="#21162e", pattern=r"^#[0-9A-Fa-f]{6}$")


class GenerateBody(BaseModel):
    voice: str = Field(min_length=1, max_length=128)
    presenter: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=1600)


@router.post("/generate", status_code=202)
def generate_presenter(body: GenerateBody, user=Depends(require_role("producer")), csrf=Depends(check_csrf)):
    from sutramotion.api.app import DB
    from sutramotion.jobs.queue import JobQueue
    from sutramotion.services.presenter_generation import versions
    text = body.text.strip()
    if not text:
        raise HTTPException(422, "Enter narration text")
    try:
        selected = versions(DB, body.voice, body.presenter)
        queue = JobQueue(DB)
        job = queue.enqueue("presenter_studio", ["youtube"], {**body.model_dump(), "text": text, **selected}, kind="presenter_generate")
        return {"job_id": job, "state": "queued"}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/renders")
def list_renders(user=Depends(current_user)):
    try:
        return {"renders": presenter_profiles.rendered_assets(presenter_profiles.clone_database())}
    except (OSError, RuntimeError, sqlite3.Error, ValueError) as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/compositions", status_code=202)
def create_composition(body: CompositionBody, user=Depends(require_role("producer")), csrf=Depends(check_csrf)):
    from sutramotion.api.app import DB
    from sutramotion.jobs.queue import JobQueue
    try:
        presenter_profiles.rendered_asset(presenter_profiles.clone_database(), body.asset_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        raise HTTPException(503, str(exc)) from exc
    queue = JobQueue(DB)
    job = queue.enqueue("presenter_studio", ["youtube"], body.model_dump(), kind="presenter_composition")
    return {"job_id": job, "state": "queued"}


@router.get("/compositions/{job_id}")
def download_composition(job_id: str, user=Depends(current_user)):
    from sutramotion.api.app import DB, ROOT
    from sutramotion.jobs.queue import JobQueue
    from sutramotion.services.presenter_composition import output_path
    try:
        path = output_path(ROOT, job_id)
    except ValueError as exc:
        raise HTTPException(404, "Composition not found") from exc
    job = JobQueue(DB).get(job_id)
    if not job or job["kind"] not in {"presenter_composition", "presenter_generate", "presenter_film"} or job["state"] != "completed" or not path.is_file():
        raise HTTPException(404, "Completed composition not found")
    return FileResponse(path, media_type="video/mp4", filename="presenter-video.mp4", content_disposition_type="inline")


@router.post("/document-script")
def document_script(body: DocumentBody, user=Depends(require_role("producer")), csrf=Depends(check_csrf)):
    from sutramotion.services import presenter_document
    try:
        text = presenter_document.extract(body.name, body.data)
        return presenter_document.draft(text, body.instruction).model_dump()
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/batch", status_code=202)
def create_batch(body: BatchBody, user=Depends(require_role("producer")), csrf=Depends(check_csrf)):
    from sutramotion.api.app import DB
    from sutramotion.jobs.queue import JobQueue
    from sutramotion.services import presenter_batch
    try:
        briefs = presenter_batch.prepare(body.title, body.script, body.csv, body.format)
        return {"videos": presenter_batch.enqueue(JobQueue(DB), briefs)}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/profiles/{profile_id}/consent")
def record_consent(profile_id: str, body: ConsentBody, user=Depends(require_role("producer")), csrf=Depends(check_csrf)):
    from sutramotion.api.app import ROOT, connect
    from sutramotion.services.presenter_editor import asset_path
    try:
        with closing(connect()) as db:
            found = next((p for p in catalogue(db) if p["id"] == profile_id and p["active_version"]), None)
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        raise HTTPException(503, str(exc)) from exc
    if not found:
        raise HTTPException(404, "Active profile version not found")
    subject, statement = body.subject.strip(), body.statement.strip()
    if not subject or len(statement) < 10:
        raise HTTPException(422, "Provide the subject and a consent statement")
    with closing(connect()) as db, db:
        if body.audio:
            try:
                source = asset_path(ROOT, db, body.audio)
                if source.suffix != ".wav":
                    raise ValueError("Choose an imported audio recording of consent")
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            db.execute("INSERT OR REPLACE INTO presenter_consent_audio VALUES(?,?,?)",
                       (profile_id, found["active_version"], body.audio))
        db.execute("""INSERT INTO presenter_consents(profile_id,version_id,subject,statement,recorded_by,recorded_at)
            VALUES(?,?,?,?,?,?) ON CONFLICT(profile_id,version_id) DO UPDATE SET
            subject=excluded.subject,statement=excluded.statement,recorded_by=excluded.recorded_by,recorded_at=excluded.recorded_at""",
            (profile_id, found["active_version"], subject, statement, user["id"], datetime.now(timezone.utc).isoformat()))
    return {"status": "recorded", "version_id": found["active_version"]}

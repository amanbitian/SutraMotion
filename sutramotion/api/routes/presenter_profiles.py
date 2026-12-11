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
                if user["role"] not in {"owner", "producer"}:
                    row.pop("settings", None)
                    row.pop("asset", None)
        return {"profiles": rows}
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        raise HTTPException(503, str(exc)) from exc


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
        selected = versions(body.voice, body.presenter)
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


@router.get("/compositions/{job_id}/qc")
def composition_qc(job_id: str, user=Depends(current_user)):
    from sutramotion.api.app import DB, ROOT
    from sutramotion.jobs.queue import JobQueue
    from sutramotion.services.presenter_composition import output_path

    try:
        path = output_path(ROOT, job_id).with_suffix(".qc.json")
    except ValueError as exc:
        raise HTTPException(404, "Presenter quality report not found") from exc
    job = JobQueue(DB).get(job_id)
    if not job or job["kind"] != "presenter_film" or job["state"] != "completed" or not path.is_file():
        raise HTTPException(404, "Presenter quality report not found")
    return FileResponse(path, media_type="application/json", filename="presenter-qc.json")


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

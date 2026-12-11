"""Presenter film editing and production API."""
from __future__ import annotations

import base64
import binascii
import sqlite3
from contextlib import closing
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from sutramotion.api.auth import check_csrf, current_user, require_role
from sutramotion.jobs.queue import JobQueue
from sutramotion.services import presenter_editor as editor
from sutramotion.services.presenter_translation import Language
from sutramotion.services.presenter_training import Training
from sutramotion.services.presenter_local_profiles import Profile

router = APIRouter(prefix="/api/presenter-studio")
producer = require_role("producer")


def context():
    from sutramotion.api.app import ROOT, DB
    return ROOT, JobQueue(DB)


class MediaBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["image", "video", "recording", "audio"]
    data: str = Field(min_length=4, max_length=50_331_648)


class SaveBody(BaseModel):
    film: editor.Film
    id: editor.AssetID | None = None
    revision: int = Field(default=0, ge=0)


class RenderBody(BaseModel):
    film: editor.Film
    csv: str | None = Field(default=None, max_length=500_000)


class TranslateBody(BaseModel):
    recording: editor.AssetID
    target: Language


class ScriptBody(BaseModel):
    brief: str = Field(min_length=5, max_length=4000)


class DialogueTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=800)


class Dialogue(BaseModel):
    turns: list[DialogueTurn] = Field(min_length=1, max_length=9)


class SpokenReply(BaseModel):
    reply: str = Field(min_length=1, max_length=700)


@router.post("/editor/live-reply")
def live_reply(body: Dialogue, user=Depends(producer), csrf=Depends(check_csrf)):
    from sutramotion.services.drafting import request_structured

    if body.turns[-1].role != "user":
        raise HTTPException(422, "Send a question to the avatar")
    try:
        result = request_structured(None, [
            {"role":"system", "content":"Reply conversationally in plain English suitable for speaking aloud. "
             "Use two or three short sentences and no Markdown."},
            *[turn.model_dump() for turn in body.turns],
        ], SpokenReply, timeout=60, max_tokens=280, role="presenter-live")
        return SpokenReply.model_validate_json(result)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, "The model did not return a short spoken reply") from exc


@router.get("/editor/live-art/{name}")
def live_art(name: str, user=Depends(current_user)):
    from sutramotion.api.app import ROOT

    layers = {"hair_back.png", "torso.png", "head.png", "eyes_open.png", "brows_neutral.png", "hair_front.png"}
    if name not in layers and name not in {f"mouth_{shape}.png" for shape in "XABCD"}:
        raise HTTPException(404, "Avatar layer not found")
    return FileResponse(ROOT / "assets/avatar/placeholder_v1" / name, media_type="image/png")


@router.post("/editor/script")
def write_script(body: ScriptBody, user=Depends(producer), csrf=Depends(check_csrf)):
    from sutramotion.services.drafting import request_structured
    from sutramotion.services.presenter_document import DocumentScript

    try:
        result = request_structured(None, [
            {"role":"system", "content":"Write a short title and spoken narration for a presenter video. "
             "Separate scenes with a blank line. Avoid invented statistics, quotes, or claims."},
            {"role":"user", "content":body.brief},
        ], DocumentScript, timeout=180, max_tokens=2000, role="writer")
        return DocumentScript.model_validate_json(result)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, "The model did not return a usable title and script") from exc


@router.get("/editor")
def state(user=Depends(current_user)):
    import json
    from sutramotion.services.presenter_composition import output_path

    root, queue = context()
    with closing(queue.connect()) as db:
        adapters = [{"id": row[0], "voice": json.loads(row[1])["training"]["voice"], "name": "Voice adapter " + row[0][:8]}
                    for row in db.execute("SELECT id,payload FROM jobs WHERE kind='presenter_train' AND state='completed' ORDER BY finished_at DESC LIMIT 100")]
        rows = db.execute("SELECT id, name, kind FROM presenter_assets ORDER BY rowid DESC LIMIT 200")
        jobs = []
        for row in db.execute("""SELECT id,kind,payload,state,error FROM jobs
                    WHERE kind IN ('presenter_film','presenter_train') ORDER BY created_at DESC LIMIT 50"""):
            payload = json.loads(row[2])
            jobs.append({"job_id":row[0], "state":row[3], "error":row[4],
                         "title":payload.get("film", {}).get("title", "Voice training"), "training":row[1] == "presenter_train",
                         "qc":row[1] == "presenter_film" and row[3] == "completed"
                         and output_path(root, row[0]).with_suffix(".qc.json").is_file()})
        return {"projects": editor.project_rows(db), "assets": [dict(row) for row in rows],
                "adapters": adapters, "jobs": jobs}


@router.post("/editor/media", status_code=201)
def upload(body: MediaBody, user=Depends(producer), csrf=Depends(check_csrf)):
    root, queue = context()
    try:
        data = base64.b64decode(body.data, validate=True)
        if not data or len(data) > 36 * 1024**2:
            raise ValueError("Media must be between 1 byte and 36 MB")
        return editor.import_media(root, queue, data, body.name, body.kind, user["id"])
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(422, "This recording could not be decoded") from exc


@router.post("/editor/profiles", status_code=201)
def save_profile(body: Profile, user=Depends(producer), csrf=Depends(check_csrf)):
    from sutramotion.services.presenter_local_profiles import save
    try:
        root, queue = context()
        return save(root, queue, body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/editor/media/{asset_id}")
def preview_asset(asset_id: editor.AssetID, user=Depends(producer)):
    root, queue = context()
    try:
        with closing(queue.connect()) as db:
            path = editor.asset_path(root, db, asset_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    content_type = {".png":"image/png", ".mp4":"video/mp4", ".wav":"audio/wav"}[path.suffix]
    return FileResponse(path, media_type=content_type, headers={"Cache-Control":"no-store"})


@router.post("/editor/projects")
def save(body: SaveBody, user=Depends(producer), csrf=Depends(check_csrf)):
    _, queue = context()
    try:
        return editor.save_project(queue, body.film, user["id"], body.id, body.revision)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/editor/renders", status_code=202)
def render(body: RenderBody, user=Depends(producer), csrf=Depends(check_csrf)):
    root, queue = context()
    try:
        films = editor.personalize(body.film, body.csv) if body.csv else [body.film]
        requests = [editor.snapshot(root, queue, film) for film in films]
        with closing(queue.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            jobs = []
            for film, request in zip(films, requests):
                job_id = queue.enqueue(f"presenter_{uuid4().hex[:12]}", [film.format], request,
                                       kind="presenter_film", transaction=db)
                jobs.append({"job_id": job_id, "title": film.title, "state": "queued"})
        return {"jobs": jobs}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/editor/translation")
def translate(body: TranslateBody, user=Depends(producer), csrf=Depends(check_csrf)):
    from sutramotion.services.presenter_translation import draft

    root, queue = context()
    try:
        with closing(queue.connect()) as db:
            recording = editor.asset_path(root, db, body.recording, likeness="recording")
        return {"scenes": draft(root, recording.with_suffix(".wav"), body.recording, body.target)}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/editor/training-samples")
def training_samples(user=Depends(producer)):
    from sutramotion.services.presenter_profiles import clone_database, training_assets
    _, queue = context()
    with closing(queue.connect()) as db:
        local = [dict(row) for row in db.execute("SELECT id,name FROM presenter_assets WHERE kind IN ('audio','recording')")]
    try:
        return {"samples": [*local, *training_assets(clone_database())]}
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        if local:
            return {"samples":local}
        raise HTTPException(503, str(exc)) from exc


@router.post("/editor/training", status_code=202)
def queue_training(body: Training, user=Depends(producer), csrf=Depends(check_csrf)):
    from sutramotion.services.presenter_generation import versions
    from sutramotion.services.presenter_training import sample_path
    root, queue = context()
    try:
        selected = versions(body.voice, None)
        for sample in [*body.train, *body.validation]:
            sample_path(root, queue, sample.asset)
        job = queue.enqueue("presenter_training", [], {"training": body.model_dump(), **selected}, kind="presenter_train")
        return {"job_id": job, "state": "queued", "title": "Voice training"}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/editor/training/{job_id}")
def training_export(job_id: str, user=Depends(current_user)):
    from sutramotion.services.presenter_training import adapter_path
    root, queue = context()
    try:
        path = adapter_path(root, job_id)
    except ValueError as exc:
        raise HTTPException(404, "Voice adapter not found") from exc
    job = queue.get(job_id)
    if not job or job["kind"] != "presenter_train" or job["state"] != "completed" or not path.is_file():
        raise HTTPException(404, "Voice adapter not found")
    return FileResponse(path, media_type="application/zip", filename="voice-adapter.zip")

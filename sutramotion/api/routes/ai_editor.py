"""Project-scoped API for the local AI Video Editor Studio."""
from __future__ import annotations

from contextlib import closing, contextmanager
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import Field

from sutramotion.api.auth import check_csrf, require_role
from sutramotion.jobs.queue import JobQueue
from sutramotion.services.ai_editor.jobs import capabilities
from sutramotion.services.ai_editor.operations import Edit
from sutramotion.services.ai_editor.store import CHUNK_BYTES, Conflict, Store
from sutramotion.services.ai_editor.timeline import ID, Clock, Strict, Timeline

router = APIRouter(prefix="/api/ai-editor")
producer = require_role("producer")


def context() -> Store:
    from sutramotion.api.app import DB, ROOT

    return Store(ROOT, JobQueue(DB))


PRODUCER = Depends(producer)
CSRF = Depends(check_csrf)
STORE = Depends(context)


@contextmanager
def request_errors():
    try:
        yield
    except (LookupError, FileNotFoundError) as exc:
        raise HTTPException(404, "Editor resource not found") from exc
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


class Create(Strict):
    title: str = Field(min_length=1, max_length=160)


class Expected(Strict):
    expected_revision: int = Field(ge=0, strict=True)


class Save(Expected):
    timeline: Timeline
    label: str = Field(default="Timeline edit", min_length=1, max_length=160)


class Restore(Expected):
    revision: int = Field(ge=0, strict=True)


class Operations(Expected):
    edits: list[Edit] = Field(min_length=1, max_length=24)
    label: str = Field(default="Typed edit", min_length=1, max_length=160)
    dry_run: bool = True


class Upload(Strict):
    name: str = Field(min_length=1, max_length=200)
    size: int = Field(gt=0, strict=True)
    license: str = Field(default="User-provided; rights not independently verified", max_length=300)


class QueueJob(Expected):
    kind: Literal["preview", "render", "analyze", "plan", "transcribe", "interchange", "beats"]
    asset_id: ID | None = None
    clip_id: ID | None = None
    brief: str | None = Field(default=None, max_length=2500)
    start_ms: Clock | None = None
    end_ms: Clock | None = None
    mode: Literal["rules", "model"] | None = None
    style: Literal["cinematic", "freestyle", "travel", "reel", "raw-highlight"] = "cinematic"
    depth: Literal["fast", "professional", "studio"] = "fast"
    target_ms: int = Field(default=30_000, ge=500, le=300_000, strict=True)
    provider: Literal["faster-whisper", "whisper.cpp"] = "faster-whisper"
    language: str = Field(default="auto", pattern=r"^(auto|[a-z]{2,3})$")
    translate: bool = False
    vision: bool = False
    backend: Literal["ffmpeg", "mlt"] = "ffmpeg"


class OtioImport(Expected):
    document: str = Field(min_length=1, max_length=2_000_000)
    media_map: dict[str, ID] = Field(max_length=96)


class Telemetry(Strict):
    asset_id: ID
    format: Literal["csv", "gpx"]
    document: str = Field(min_length=1, max_length=1_000_000)
    include_location: bool = False
    offset_ms: int = Field(default=0, strict=True, ge=-604_800_000, le=604_800_000)
    anchors: tuple[tuple[Clock, Clock], tuple[Clock, Clock]] | None = None


class ReviewNote(Strict):
    revision: int = Field(strict=True, ge=0)
    time_ms: Clock
    body: str = Field(min_length=1, max_length=2000)


@router.get("/capabilities")
def doctor(actor=PRODUCER, store=STORE):
    return capabilities(store.root)


@router.get("/skills")
def skills(q: str = Query(default="", max_length=512), limit: int = Query(default=5, ge=1, le=10),
           actor=PRODUCER, store=STORE):
    from sutramotion.services.ai_editor.catalog import search

    with request_errors():
        return {"skills": search(store.root, q, limit=limit)}


@router.get("/projects")
def projects(actor=PRODUCER, store=STORE):
    return store.list_projects(actor)


@router.post("/projects", status_code=201)
def create(body: Create, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        return store.create(body.title, actor)


@router.get("/projects/{project_id}")
def project(project_id: ID, actor=PRODUCER, store=STORE):
    with request_errors():
        return store.get(project_id, actor)


@router.get("/projects/{project_id}/revisions")
def revisions(project_id: ID, actor=PRODUCER, store=STORE):
    with request_errors():
        return store.revisions(project_id, actor)


@router.get("/projects/{project_id}/revisions/{revision}")
def revision_detail(project_id: ID, revision: int, actor=PRODUCER, store=STORE):
    with request_errors():
        return store.revision_detail(project_id, actor, revision)


@router.get("/projects/{project_id}/review")
def review_notes(project_id: ID, revision: int = Query(ge=0), actor=PRODUCER, store=STORE):
    with request_errors():
        return store.notes(project_id, actor, revision)


@router.post("/projects/{project_id}/review", status_code=201)
def add_review_note(project_id: ID, body: ReviewNote, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        return store.add_note(project_id, actor, body.revision, body.time_ms, body.body)


@router.post("/projects/{project_id}/review/{note_id}/resolve")
def resolve_review_note(project_id: ID, note_id: ID, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        return store.resolve_note(project_id, actor, note_id)


@router.post("/projects/{project_id}/revisions", status_code=201)
def save(project_id: ID, body: Save, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        return store.save(project_id, actor, body.expected_revision, body.timeline, body.label)


@router.post("/projects/{project_id}/operations")
def operations(project_id: ID, body: Operations, actor=PRODUCER, csrf=CSRF, store=STORE):
    from sutramotion.services.ai_editor.operations import apply

    with request_errors():
        project = store.get(project_id, actor)
        store.expect(project, body.expected_revision)
        timeline = apply(Timeline.model_validate(project["timeline"]), {item["id"]: item for item in project["assets"]}, body.edits)
        if body.dry_run:
            return {"project_id": project_id, "revision": project["revision"], "timeline": timeline.model_dump()}
        return store.save(project_id, actor, body.expected_revision, timeline, body.label)


@router.post("/projects/{project_id}/restore", status_code=201)
def restore(project_id: ID, body: Restore, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        return store.save(project_id, actor, body.expected_revision, None,
                          f"Restored revision {body.revision}", restore=body.revision)


@router.post("/projects/{project_id}/import-otio", status_code=201)
def import_timeline(project_id: ID, body: OtioImport, actor=PRODUCER, csrf=CSRF, store=STORE):
    from sutramotion.services.ai_editor.interchange import import_otio

    with request_errors():
        project = store.get(project_id, actor)
        timeline, losses = import_otio(body.document, {asset["id"]: asset for asset in project["assets"]}, body.media_map)
        return {"project": store.save(project_id, actor, body.expected_revision, timeline, "Imported OTIO timeline"),
                "losses": losses}


@router.post("/projects/{project_id}/telemetry")
def telemetry(project_id: ID, body: Telemetry, actor=PRODUCER, csrf=CSRF, store=STORE):
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from sutramotion.services.ai_editor.telemetry import align_telemetry, read_telemetry

    with request_errors(), closing(store.queue.connect()) as db:
        store.project(db, project_id, actor)
        asset = store.assets(db, project_id).get(body.asset_id)
        if asset is None or asset["kind"] != "video":
            raise ValueError("Select a video asset to align telemetry")
        with TemporaryDirectory(dir=store.directory) as folder:
            path = Path(folder) / ("telemetry." + body.format)
            path.write_text(body.document, encoding="utf-8")
            report = read_telemetry(path, include_location=body.include_location)
        return align_telemetry(report, video_duration_ms=asset["duration_ms"], offset_ms=body.offset_ms, anchors=body.anchors)


@router.post("/projects/{project_id}/uploads", status_code=201)
def begin_upload(project_id: ID, body: Upload, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        return store.upload(project_id, actor, body.name, body.size, body.license)


@router.get("/projects/{project_id}/uploads/{upload_id}")
def upload_status(project_id: ID, upload_id: ID, actor=PRODUCER, store=STORE):
    with request_errors():
        return store.upload_status(project_id, actor, upload_id)


@router.put("/projects/{project_id}/uploads/{upload_id}")
async def receive_chunk(project_id: ID, upload_id: ID, request: Request, offset: int = Query(ge=0),
                        actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        await run_in_threadpool(store.upload_status, project_id, actor, upload_id)
        payload = bytearray()
        async for chunk in request.stream():
            if len(chunk) + len(payload) > CHUNK_BYTES:
                raise HTTPException(413, "Upload chunks must be at most 8 MiB")
            payload.extend(chunk)
        return await run_in_threadpool(store.chunk, project_id, actor, upload_id, offset, bytes(payload))


@router.post("/projects/{project_id}/uploads/{upload_id}/finish", status_code=202)
def finish_upload(project_id: ID, upload_id: ID, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        return store.finish_upload(project_id, actor, upload_id)


@router.delete("/projects/{project_id}/uploads/{upload_id}", status_code=204)
def discard_upload(project_id: ID, upload_id: ID, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        store.discard_upload(project_id, actor, upload_id)


MIME = {".mp4": "video/mp4", ".mov": "video/quicktime", ".m4a": "audio/mp4", ".webm": "video/webm",
        ".wav": "audio/wav", ".mp3": "audio/mpeg", ".png": "image/png", ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg", ".webp": "image/webp", ".flac": "audio/flac", ".ogg": "audio/ogg", ".opus": "audio/ogg"}
PRIVATE_HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}


@router.get("/projects/{project_id}/assets/{asset_id}/media")
def original(project_id: ID, asset_id: ID, actor=PRODUCER, store=STORE):
    with request_errors(), closing(store.queue.connect()) as db:
        store.project(db, project_id, actor)
        item = store.assets(db, project_id).get(asset_id)
        if item is None:
            raise LookupError("Original not found")
        path = store.asset_path(item)
        if not path.is_file():
            raise LookupError("Original is missing from disk")
        return FileResponse(path, media_type=MIME.get(path.suffix, "application/octet-stream"), headers=PRIVATE_HEADERS)


@router.get("/projects/{project_id}/assets/{asset_id}/thumbnail")
def thumbnail(project_id: ID, asset_id: ID, actor=PRODUCER, store=STORE):
    with request_errors(), closing(store.queue.connect()) as db:
        store.project(db, project_id, actor)
        item = store.assets(db, project_id).get(asset_id)
        path = store.path(f"thumbnail-{asset_id}.jpg")
        if item is None or not item.get("thumbnail") or not path.is_file():
            raise LookupError("Asset thumbnail not available")
        return FileResponse(path, media_type="image/jpeg", headers=PRIVATE_HEADERS)


@router.get("/projects/{project_id}/jobs")
def jobs(project_id: ID, actor=PRODUCER, store=STORE):
    with request_errors():
        from sutramotion.jobs.eta import estimates

        items = store.jobs(project_id, actor)
        eta = estimates(store.root, store.queue) if any(item["state"] in {"queued", "running"} for item in items) else {}
        return [{**item, "eta": eta.get(item["id"])} for item in items]


@router.get("/projects/{project_id}/jobs/{job_id}")
def job(project_id: ID, job_id: ID, actor=PRODUCER, store=STORE):
    with request_errors():
        return store.job(project_id, actor, job_id)


@router.post("/projects/{project_id}/jobs", status_code=202)
def enqueue(project_id: ID, body: QueueJob, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        options = body.model_dump(exclude={"kind", "expected_revision"}, exclude_none=True)
        if body.kind == "plan" and body.mode is None:
            options["mode"] = "model" if body.brief else "rules"
        if body.kind != "preview" and (body.start_ms is not None or body.end_ms is not None):
            raise ValueError("Select a range for preview jobs only")
        if body.backend == "mlt" and body.kind != "render":
            raise ValueError("MLT is supported for compatible final renders only")
        return store.enqueue(project_id, actor, body.kind, body.expected_revision, options)


@router.post("/projects/{project_id}/jobs/{job_id}/cancel")
def cancel(project_id: ID, job_id: ID, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        store.job(project_id, actor, job_id)
        if not store.queue.cancel(job_id):
            raise Conflict("Editor job is no longer cancellable")
        return store.job(project_id, actor, job_id)


@router.post("/projects/{project_id}/jobs/{job_id}/retry", status_code=202)
def retry(project_id: ID, job_id: ID, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        return store.retry(project_id, actor, job_id)


@router.get("/projects/{project_id}/jobs/{job_id}/media")
def output(project_id: ID, job_id: ID, artifact: Literal["video", "manifest", "srt", "vtt", "ass", "package"] = "video",
           download: bool = False, actor=PRODUCER, store=STORE):
    with request_errors():
        item = store.job(project_id, actor, job_id)
        if item["state"] != "completed":
            raise LookupError("Job artifact is not available")
        if item["kind"] == "interchange" and artifact == "package":
            extension, mime = "zip", "application/zip"
        elif item["kind"] in {"preview", "render"} and artifact != "package":
            extension, mime = {"video": ("mp4", "video/mp4"), "manifest": ("json", "application/json"),
                               "srt": ("srt", "text/plain"), "vtt": ("vtt", "text/vtt"), "ass": ("ass", "text/plain")}[artifact]
        else:
            raise LookupError("Job artifact is not available")
        path = store.path(f"job-{job_id}.{extension}")
        if not path.is_file():
            raise LookupError("Job artifact is missing")
        return FileResponse(path, media_type=mime, filename=f"SutraMotion-r{item['revision']}.{extension}" if download else None,
                            headers=PRIVATE_HEADERS)

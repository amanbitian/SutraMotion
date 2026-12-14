"""Project-scoped API for the local AI Video Editor Studio."""
from __future__ import annotations

from contextlib import closing, contextmanager
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from pydantic import Field, TypeAdapter

from sutramotion.api.auth import check_csrf, require_role
from sutramotion.jobs.queue import JobQueue
from sutramotion.services.ai_editor.hyperframes.composition import (
    Extension as HyperFramesExtension,
)
from sutramotion.services.ai_editor.jobs import capabilities
from sutramotion.services.ai_editor.objects import (
    EditingOperation,
    Feedback,
    ObjectRequest,
    Scope,
)
from sutramotion.services.ai_editor.operations import Edit
from sutramotion.services.ai_editor.store import CHUNK_BYTES, Conflict, Store
from sutramotion.services.ai_editor.timeline import ID, Clock, Profile, Strict, Timeline, Track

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


class ObjectInspection(Expected):
    action: Literal["get_composition", "get_object", "get_visible_objects", "inspect_frame",
                    "get_selection", "get_editable_properties"] = "inspect_frame"
    scope: Scope
    feedback: Feedback
    object_id: ID | None = None


class ObjectProposal(Expected):
    request: ObjectRequest


class ObjectPatch(Expected):
    action: Literal["validate_patch", "preview_patch", "commit_revision", "discard_patch"] = "preview_patch"
    scope: Scope | None = None
    edits: list[EditingOperation] = Field(default_factory=list, max_length=16)
    proposal_id: ID | None = None


class Upload(Strict):
    name: str = Field(min_length=1, max_length=200)
    size: int = Field(gt=0, strict=True)
    license: str = Field(default="User-provided; rights not independently verified", max_length=300)


class FlightRanges(Strict):
    must_keep: list[tuple[Clock, Clock]] = Field(default_factory=list, max_length=12)
    reject: list[tuple[Clock, Clock]] = Field(default_factory=list, max_length=12)


class QueueJob(Expected):
    kind: Literal["preview", "render", "analyze", "plan", "transcribe", "interchange", "beats", "review", "stabilize", "proxy"]
    asset_id: ID | None = None
    asset_ids: list[ID] = Field(default_factory=list, max_length=4)
    music_asset_id: ID | None = None
    plan_profile: Profile | None = None
    planner_model: str | None = Field(default=None, min_length=1, max_length=200)
    source_ranges: dict[ID, FlightRanges] = Field(default_factory=dict, max_length=4)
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
    chronological: bool = True
    backend: Literal["ffmpeg", "mlt", "hyperframes"] = "ffmpeg"
    composition: HyperFramesExtension | None = None
    proxy_size: Literal[360, 540, 720, 1080] | None = None
    encoder: Literal["cpu", "vaapi"] = "cpu"
    gpu_lane: Literal["auto", "youtube", "reel"] = "auto"
    source_job_id: ID | None = None
    repair_gaps: bool = False
    strength: Literal["light", "medium", "strong"] = "light"
    crop_percent: int = Field(default=4, strict=True, ge=2, le=16)
    allow_8bit: bool = False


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
    clip_id: ID | None = None
    expected_revision: int | None = Field(default=None, strict=True, ge=0)
    overlay_fields: list[Literal["speed_mps", "altitude_m", "baro_altitude_m", "battery_v", "rssi_dbm",
                                 "throttle_percent", "link_quality_percent", "gyro_x_dps", "gyro_y_dps", "gyro_z_dps"]] = Field(default_factory=list, max_length=4)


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


@router.post("/projects/{project_id}/object-inspection")
def object_inspection(project_id: ID, body: ObjectInspection, actor=PRODUCER, csrf=CSRF, store=STORE):
    from sutramotion.services.ai_editor.objects import inspect

    with request_errors():
        project = store.get(project_id, actor)
        store.expect(project, body.expected_revision)
        snapshot = inspect(Timeline.model_validate(project["timeline"]), body.scope, body.feedback,
                           {item["id"]: item for item in project["assets"]})
        rows = snapshot["objects"]
        if body.action in {"get_object", "get_editable_properties"}:
            rows = [row for row in rows if row["id"] == body.object_id]
            if not rows:
                raise LookupError("Object not found")
        elif body.action == "get_visible_objects":
            rows = [row for row in rows if row["visible"]]
        elif body.action == "get_selection":
            rows = [row for row in rows if row["id"] in body.scope.ids]
        return {**snapshot, "project_id": project_id, "revision": project["revision"], "objects": rows}


@router.post("/projects/{project_id}/object-proposals", status_code=202)
def object_proposal(project_id: ID, body: ObjectProposal, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        return store.enqueue(project_id, actor, "object_plan", body.expected_revision,
                             {"request": body.request.model_dump(mode="json")})


@router.post("/projects/{project_id}/object-patch")
def object_patch(project_id: ID, body: ObjectPatch, actor=PRODUCER, csrf=CSRF, store=STORE):
    from sutramotion.services.ai_editor.live import projection
    from sutramotion.services.ai_editor.objects import apply

    with request_errors():
        project = store.get(project_id, actor)
        store.expect(project, body.expected_revision)
        if body.action == "discard_patch":
            return projection(store, project_id, actor, body.expected_revision, None)
        scope, edits, summary = body.scope, body.edits, "Edit composition objects"
        approved = ()
        if body.proposal_id:
            if scope is not None or edits:
                raise ValueError("Review a saved proposal as a whole")
            job = store.job(project_id, actor, body.proposal_id)
            if job["kind"] != "object_plan" or job["state"] != "completed" or not job["result"]:
                raise ValueError("Choose a completed object proposal")
            if job["revision"] != body.expected_revision:
                raise Conflict("This proposal targets an earlier revision")
            result = job["result"]
            scope = Scope.model_validate(result["scope"])
            from sutramotion.services.ai_editor.motion_components import Component

            edits = TypeAdapter(list[EditingOperation]).validate_python(result["edits"])
            approved = [Component.model_validate(value) for value in result.get("approved_components", [])]
            summary = result["summary"]
        if scope is None or not edits:
            raise ValueError("There are no operations to apply")
        working = apply(Timeline.model_validate(project["timeline"]), {item["id"]: item for item in project["assets"]},
                        scope, edits, model=bool(body.proposal_id), approved=approved)
        with closing(store.queue.connect()) as db:
            store.verify_motion_cues(db, project_id, working)
        if body.action == "commit_revision":
            return store.save(project_id, actor, body.expected_revision, working,
                              ("Object edits · " + summary)[:160])
        result = {"summary": summary, "edits": [edit.model_dump(mode="json") for edit in edits]}
        if body.action == "preview_patch":
            result["projection"] = projection(store, project_id, actor, body.expected_revision, None, working=working)
        return result


@router.get("/motion-components")
def list_motion_components(actor=PRODUCER):
    from sutramotion.services.ai_editor.motion_components import registry

    return registry()


@router.get("/motion-components/{template}/preview")
def motion_component_preview(template: ID, actor=PRODUCER):
    from sutramotion.services.ai_editor.motion_components import (
        ADAPTERS,
        CATALOG,
        example,
        layout_svg,
        svg,
    )

    if template in CATALOG:
        image = svg(example(template), cover=True)
    elif ADAPTERS.get(template, ("", "", ""))[2] == "layout":
        image = layout_svg(template)
    else:
        raise HTTPException(404, "No editable preview for this component")
    return Response(image, media_type="image/svg+xml",
                    headers={"Cache-Control": "private, max-age=3600", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})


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

    from sutramotion.services.ai_editor.telemetry import (
        align_telemetry,
        read_telemetry,
        telemetry_cues,
    )

    with request_errors(), closing(store.queue.connect()) as db:
        project = store.project(db, project_id, actor)
        assets = store.assets(db, project_id)
        asset = assets.get(body.asset_id)
        if asset is None or asset["kind"] != "video":
            raise ValueError("Select a video asset to align telemetry")
        with TemporaryDirectory(dir=store.directory) as folder:
            path = Path(folder) / ("telemetry." + body.format)
            path.write_text(body.document, encoding="utf-8")
            report = read_telemetry(path, include_location=body.include_location)
        result = align_telemetry(report, video_duration_ms=asset["duration_ms"], offset_ms=body.offset_ms, anchors=body.anchors)
        if body.overlay_fields:
            if body.expected_revision is None or body.clip_id is None:
                raise ValueError("Select a saved clip and revision for the flight overlay")
            store.expect(project, body.expected_revision)
            timeline = store.timeline(db, project_id, project["revision"])
            clip = next((clip for track in timeline.tracks if track.kind == "video" for clip in track.clips
                         if clip.id == body.clip_id and clip.asset_id == body.asset_id), None)
            if clip is None:
                raise ValueError("The selected timeline clip must use this flight source")
            cues = telemetry_cues(result, fields=body.overlay_fields, source_in_ms=clip.source_in_ms,
                                  source_out_ms=clip.source_out_ms, start_ms=clip.start_ms, speed=clip.speed)
            if not cues:
                raise ValueError("The selected clip has no fresh measurements in the requested fields")
            prefix = "t" + uuid4().hex
            cues = [cue.model_copy(update={"id": f"{prefix}-{index}"}) for index, cue in enumerate(cues)]
            timeline.tracks.append(Track(id=prefix, name="Flight telemetry", kind="caption", cues=cues))
            draft = Timeline.model_validate(timeline.model_dump())
            draft.check_assets(assets)
            result.update(overlay_timeline=draft.model_dump(), overlay_revision=project["revision"], overlay_cue_count=len(cues))
        return result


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


@router.get("/projects/{project_id}/live")
def live_composition(project_id: ID, revision: int = Query(ge=0), since: int | None = Query(None, ge=0),
                     actor=PRODUCER, store=STORE):
    from sutramotion.services.ai_editor.live import projection

    with request_errors():
        return projection(store, project_id, actor, revision, since)


@router.get("/projects/{project_id}/assets/{asset_id}/proxy/{size}/{artifact}")
def proxy_asset(project_id: ID, asset_id: ID, size: int,
                artifact: Literal["video", "thumbnail"], actor=PRODUCER, store=STORE):
    from sutramotion.services.ai_editor.proxies import lookup

    with request_errors(), closing(store.queue.connect()) as db:
        store.project(db, project_id, actor)
        asset = store.assets(db, project_id).get(asset_id)
        cached = lookup(store, asset, size) if asset and asset["kind"] == "video" else None
        if cached is None:
            raise LookupError("Proxy unavailable")
        video, thumbnail, _ = cached
        if artifact == "thumbnail" and not thumbnail.is_file():
            raise LookupError("Proxy thumbnail unavailable")
        return FileResponse(video if artifact == "video" else thumbnail,
                            media_type="video/mp4" if artifact == "video" else "image/jpeg", headers=PRIVATE_HEADERS)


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


@router.post("/projects/{project_id}/jobs/{job_id}/apply-review", status_code=201)
def apply_review(project_id: ID, job_id: ID, body: Expected, actor=PRODUCER, csrf=CSRF, store=STORE):
    with request_errors():
        return store.apply_review(project_id, actor, job_id, body.expected_revision)


@router.get("/projects/{project_id}/jobs/{job_id}/media")
def output(project_id: ID, job_id: ID, artifact: Literal["video", "manifest", "srt", "vtt", "ass", "package"] = "video",
           download: bool = False, actor=PRODUCER, store=STORE):
    with request_errors():
        item = store.job(project_id, actor, job_id)
        if item["state"] != "completed":
            raise LookupError("Job artifact is not available")
        if item["kind"] == "interchange" and artifact == "package":
            extension, mime = "zip", "application/zip"
        elif item["kind"] == "review" and artifact == "manifest":
            extension, mime = "json", "application/json"
        elif item["kind"] == "review" and artifact == "video" and item["result"].get("state") == "repair_ready":
            extension, mime = "mp4", "video/mp4"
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

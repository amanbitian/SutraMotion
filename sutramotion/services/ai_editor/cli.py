"""Local operator commands backed by the browser editor's project store."""
from __future__ import annotations

import json
from contextlib import closing, contextmanager
from pathlib import Path

import typer

editor = typer.Typer(no_args_is_help=True, help="Edit local media and queue AI Video Editor jobs")


@contextmanager
def local():
    from sutramotion.api.app import DB, ROOT
    from sutramotion.api.auth import local_owner
    from sutramotion.jobs.queue import JobQueue
    from sutramotion.services.ai_editor.store import Store

    queue = JobQueue(DB)
    with closing(queue.connect()) as db:
        actor = local_owner(db)
    try:
        yield Store(ROOT, queue), actor
    except (LookupError, ValueError, OSError, RuntimeError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2) from exc


def emit(value) -> None:
    typer.echo(json.dumps(value, ensure_ascii=False, indent=2))


@editor.command()
def doctor() -> None:
    """Check CPU and optional tools without loading models."""
    from sutramotion.api.app import ROOT
    from sutramotion.services.ai_editor.jobs import capabilities

    emit(capabilities(ROOT, verify=True))


@editor.command()
def benchmark(source: Path, target_ms: int = typer.Option(30_000, min=500, max=300_000),
              style: str = "cinematic", labels: Path | None = None) -> None:
    """Measure CPU motion analysis with optional intervals from human labels."""
    from sutramotion.services.ai_editor.benchmark import measure

    try:
        truth = json.loads(labels.read_text(encoding="utf-8")) if labels else None
        emit(measure(source, target_ms=target_ms, style=style, labels=truth))
    except (OSError, ValueError, RuntimeError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2) from exc


@editor.command()
def create(title: str) -> None:
    """Create a project with a blank revision."""
    with local() as (store, actor):
        emit(store.create(title, actor))


@editor.command("list")
def list_projects() -> None:
    """List editor projects."""
    with local() as (store, actor):
        emit(store.list_projects(actor))


@editor.command()
def show(project: str) -> None:
    """Print a project, its current timeline and original media metadata."""
    with local() as (store, actor):
        emit(store.get(project, actor))


@editor.command("import")
def import_media(project: str, source: Path, license_note: str = "User-provided; rights not independently verified",
                 resume: str | None = None) -> None:
    """Copy explicitly selected local files or a flat folder in resumable chunks, then queue inspection."""
    from sutramotion.services.ai_editor.media import FORMATS
    from sutramotion.services.ai_editor.store import CHUNK_BYTES

    with local() as (store, actor):
        if source.is_symlink():
            raise ValueError("Choose the local original directly")
        paths = sorted(path for path in source.iterdir() if path.is_file() and not path.is_symlink()
                       and path.suffix.lower() in FORMATS) if source.is_dir() else [source]
        if not paths or len(paths) > 100 or (resume and len(paths) != 1):
            raise ValueError("Choose 1–100 local files, or a single file when resuming")
        for path in paths:
            size = path.stat().st_size
            upload = (store.upload_status(project, actor, resume) if resume
                      else store.upload(project, actor, path.name, size, license_note))
            if upload["size"] != size:
                raise ValueError("Local source size changed since the upload began")
            with path.open("rb") as stream:
                stream.seek(upload["received"])
                while part := stream.read(CHUNK_BYTES):
                    upload = store.chunk(project, actor, upload["id"], upload["received"], part)
            emit(store.finish_upload(project, actor, upload["id"]))


@editor.command()
def edit(project: str, timeline: Path, expected_revision: int, label: str = "CLI edit") -> None:
    """Save a validated timeline JSON document at the given revision."""
    from sutramotion.services.ai_editor.timeline import Timeline

    with local() as (store, actor):
        emit(store.save(project, actor, expected_revision, Timeline.model_validate_json(timeline.read_bytes()), label))


@editor.command()
def revisions(project: str) -> None:
    """List immutable revisions for an editor project."""
    with local() as (store, actor):
        emit(store.revisions(project, actor))


@editor.command()
def restore(project: str, revision: int, expected_revision: int) -> None:
    """Create a fresh revision from a previous timeline."""
    with local() as (store, actor):
        emit(store.save(project, actor, expected_revision, None, f"Restored revision {revision}", restore=revision))


@editor.command("import-otio")
def import_otio(project: str, document: Path, media_map: Path, expected_revision: int) -> None:
    """Load an editable OTIO timeline using a relative-reference to original-asset ID map."""
    from sutramotion.services.ai_editor.interchange import import_otio as load_otio

    with local() as (store, actor):
        current = store.get(project, actor)
        timeline, losses = load_otio(document.read_bytes(), {item["id"]: item for item in current["assets"]},
                                    json.loads(media_map.read_text(encoding="utf-8")))
        emit({"project": store.save(project, actor, expected_revision, timeline, "Imported OTIO timeline"), "losses": losses})


@editor.command("queue")
def enqueue(project: str, kind: str, expected_revision: int, asset: str | None = None, brief: str | None = None,
            start_ms: int | None = None, end_ms: int | None = None, style: str = "cinematic",
            target_ms: int = 30_000, depth: str = "fast", provider: str = "faster-whisper", language: str = "auto",
            clip: str | None = None, translate: bool = False, vision: bool = False, backend: str = "ffmpeg",
            source: list[str] | None = None,
            music: str | None = None, chronological: bool = True, mode: str | None = None,
            encoder: str = "cpu", gpu_lane: str = "auto", source_job: str | None = None, repair_gaps: bool = False,
            strength: str = "light", crop_percent: int = 4, allow_8bit: bool = False,
            flight_ranges: Path | None = None, composition: Path | None = None) -> None:
    """Queue analysis, stabilization, editing, preview, export or review with the shared worker."""
    from sutramotion.api.routes.ai_editor import QueueJob

    with local() as (store, actor):
        ranges = json.loads(flight_ranges.read_text(encoding="utf-8")) if flight_ranges else {}
        if composition and composition.stat().st_size > 128 * 1024:
            raise ValueError("HyperFrames composition parameters must fit in 128 KiB")
        extension = json.loads(composition.read_text(encoding="utf-8")) if composition else None
        request = QueueJob.model_validate({"kind": kind, "expected_revision": expected_revision, "asset_id": asset,
                                           "clip_id": clip, "brief": brief, "start_ms": start_ms, "end_ms": end_ms,
                                           "style": style, "target_ms": target_ms, "depth": depth, "provider": provider,
                                           "language": language, "translate": translate, "vision": vision, "backend": backend,
                                           "asset_ids": source or [], "music_asset_id": music, "chronological": chronological,
                                           "mode": mode, "encoder": encoder, "gpu_lane": gpu_lane,
                                           "source_job_id": source_job, "repair_gaps": repair_gaps, "strength": strength,
                                           "crop_percent": crop_percent, "allow_8bit": allow_8bit, "source_ranges": ranges,
                                           "composition": extension})
        if kind != "preview" and (start_ms is not None or end_ms is not None):
            raise ValueError("Select a range for preview jobs only")
        if backend == "mlt" and kind != "render":
            raise ValueError("MLT is supported for compatible final renders only")
        options = request.model_dump(exclude={"kind", "expected_revision"}, exclude_none=True)
        if kind == "plan" and mode is None:
            options["mode"] = "model" if brief else "rules"
        emit(store.enqueue(project, actor, request.kind, expected_revision, options))


@editor.command()
def status(project: str, job: str | None = typer.Argument(None)) -> None:
    """Show job state, evidence, and path to a completed local artifact."""
    with local() as (store, actor):
        if job is None:
            emit(store.jobs(project, actor))
            return
        item = store.job(project, actor, job)
        if item["state"] == "completed" and item["kind"] in {"preview", "render", "interchange"}:
            extension = "zip" if item["kind"] == "interchange" else "mp4"
            item["local_artifact"] = str(store.path(f"job-{job}.{extension}"))
        if item["state"] == "completed" and item["kind"] == "review":
            extension = "mp4" if item["result"].get("state") == "repair_ready" else "json"
            item["local_artifact"] = str(store.path(f"job-{job}.{extension}"))
        emit(item)


@editor.command("apply-review")
def apply_review(project: str, job: str, expected_revision: int) -> None:
    """Apply a verified repair draft as a new revision."""
    with local() as (store, actor):
        emit(store.apply_review(project, actor, job, expected_revision))


@editor.command("align-flight-log")
def align_flight_log(project: str, asset: str, log: Path, offset_ms: int = 0,
                     optical_start_ms: int | None = None, optical_end_ms: int | None = None) -> None:
    """Align an authorized CSV or GPX log, optionally comparing actual video motion to gyro activity."""
    from sutramotion.services.ai_editor.fpv_telemetry import measure_optical_motion
    from sutramotion.services.ai_editor.jobs import checked_source
    from sutramotion.services.ai_editor.telemetry import align_telemetry, read_telemetry

    with local() as (store, actor):
        project_row = store.get(project, actor)
        item = next((value for value in project_row["assets"] if value["id"] == asset and value["kind"] == "video"), None)
        if item is None:
            raise ValueError("Choose a video asset in this project")
        motion = None
        unavailable = None
        if optical_start_ms is not None or optical_end_ms is not None:
            if optical_start_ms is None or optical_end_ms is None or not 0 <= optical_start_ms < optical_end_ms <= item["duration_ms"]:
                raise ValueError("Choose an optical sample range within the selected asset")
            source_path = checked_source(store, item)
            try:
                motion = measure_optical_motion(source_path, start_ms=optical_start_ms, end_ms=optical_end_ms)
            except RuntimeError:
                unavailable = {"state": "unavailable", "reason": "Optical sampling could not run. The manual offset is retained."}
        report = align_telemetry(read_telemetry(log), video_duration_ms=item["duration_ms"], offset_ms=offset_ms,
                                 optical_motion=motion)
        if unavailable:
            report["alignment"]["motion_evidence"] = unavailable
        emit(report)


@editor.command()
def cancel(project: str, job: str) -> None:
    """Cancel a queued or running editor job."""
    with local() as (store, actor):
        store.job(project, actor, job)
        if not store.queue.cancel(job):
            raise ValueError("Editor job is no longer cancellable")
        emit(store.job(project, actor, job))


@editor.command()
def retry(project: str, job: str) -> None:
    """Retry the immutable settings from a stopped job."""
    with local() as (store, actor):
        emit(store.retry(project, actor, job))

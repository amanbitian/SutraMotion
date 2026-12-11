"""Editor job handlers for the existing worker."""
from __future__ import annotations

import importlib.util
import json
import shutil
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from sutramotion.jobs.cancellation import checkpoint
from sutramotion.jobs.queue import JobQueue
from sutramotion.jobs.worker import stage
from sutramotion.media.ffmpeg import _binary, run_ffmpeg
from sutramotion.services.ai_editor import media
from sutramotion.services.ai_editor.store import CHUNK_BYTES, Store, write_json


def capabilities(root: Path, *, verify: bool = False) -> dict:
    from sutramotion.services.ai_editor.mlt import probe_mlt
    from sutramotion.services.ai_editor.speech import configured
    from sutramotion.services.ai_editor.vision import configured_model

    core = {}
    for binary in ("ffmpeg", "ffprobe"):
        try:
            _binary(binary)
            core[binary] = True
        except RuntimeError:
            core[binary] = False
    if verify and core["ffmpeg"]:
        encoders = run_ffmpeg(["-encoders"], timeout=10).stdout
        filters = run_ffmpeg(["-filters"], timeout=10).stdout
        core.update(libx264="libx264" in encoders, captions="subtitles" in filters)
    mlt_info = probe_mlt() if verify else {"available": None, "reason": "Run editor doctor to verify the optional local melt executable."}
    return {"core": core, "max_chunk_bytes": CHUNK_BYTES, "network_import": False, "renderer": "ffmpeg-cpu",
            "optional": {
                "faster-whisper": {"available": configured(root, "faster-whisper"), "detail": "Local CPU environment and checkpoint"},
                "whisper.cpp": {"available": configured(root, "whisper.cpp"), "detail": "Optional CPU binary and GGML checkpoint"},
                "opencv": {"available": importlib.util.find_spec("cv2") is not None, "detail": "Optical flow. The NumPy analysis fallback remains available."},
                "otio_parser": {"available": importlib.util.find_spec("opentimelineio") is not None, "detail": "Optional independent interchange parser"},
                "mlt": {"available": mlt_info["available"], "detected": shutil.which("melt") is not None,
                        "detail": mlt_info.get("reason") or "Verified binary. Restricted multitrack cuts only."},
                "gyroflow": {"available": False, "detected": shutil.which("gyroflow") is not None, "detail": "Import a locally stabilized copy as an asset."},
                "yt-dlp": {"available": False, "detected": shutil.which("yt-dlp") is not None, "detail": "Use the local picker with authorized media. Network ingestion requires separately enforced egress controls."},
                "motionclone": {"available": False, "detail": "No licensed and verified local editor backend configured."},
                "hyperframes": {"available": False, "detected": shutil.which("hyperframes") is not None, "detail": "Local HyperFrames execution is not enabled."},
                "remotion": {"available": False, "detail": "Use a rendered MP4 from your motion project as an editor asset."},
                "vision": {"available": None if configured_model() else False,
                           "detail": "Opt-in local vision review requires a gateway model verified to accept images and JSON schema."},
                "model_plan": {"available": None, "detail": "Explicit request uses the model selected in Studio settings via the existing local gateway."},
            }}


def checked_source(store: Store, asset: dict) -> Path:
    source = store.asset_path(asset)
    if media.sha256(source) != asset["sha256"]:
        raise ValueError("Original changed on disk. Import the changed file as a new asset.")
    return source


def handle(root: Path, queue: JobQueue, job: dict) -> None:
    store = Store(root, queue)
    job_id, project_id = job["id"], job["project_id"]
    kind = job["kind"].removeprefix("editor_")
    payload = json.loads(job["payload"])
    prior = store.result(job_id)
    if prior is not None:
        if kind == "ingest":
            store.cleanup_ingest(project_id, payload["upload_id"])
        return
    if kind == "ingest":
        with stage(queue, job_id, "Inspect and preserve original"):
            result = store.ingest(project_id, payload["upload_id"])
            checkpoint()
            if store.complete(job_id, result):
                store.cleanup_ingest(project_id, payload["upload_id"])
        return
    with closing(queue.connect()) as db:
        project = store.project(db, project_id)
        timeline = store.timeline(db, project_id, payload["revision"])
        assets = store.assets(db, project_id)
    asset_id = payload.get("asset_id")
    asset = assets.get(asset_id)
    if kind in {"preview", "render"}:
        from sutramotion.services.ai_editor.render import render

        label = "Render and verify CPU video"
        with stage(queue, job_id, label):
            output = store.path(f"job-{job_id}.mp4")
            max_bytes = store.export_budget(output)
            if payload.get("backend") == "mlt":
                from sutramotion.services.ai_editor.mlt import render_mlt

                selected = {clip.asset_id for track in timeline.active_tracks() for clip in track.clips}
                result = render_mlt(timeline, assets, {key: checked_source(store, assets[key]) for key in selected}, output,
                                    staging_bytes=max_bytes)
                result.update(source_checksums={key: assets[key]["sha256"] for key in selected}, full_decode=True,
                              captions=False, width=timeline.profile.width, height=timeline.profile.height, fps=timeline.profile.fps)
            else:
                result = render(timeline, assets, store.asset_path, output, store.path("render-cache"),
                                preview=kind == "preview", start_ms=payload.get("start_ms"), end_ms=payload.get("end_ms"),
                                max_bytes=max_bytes,
                                progress=lambda portion: queue.node_progress(job_id, label, portion))
            result.update(revision=payload["revision"], release_state="local-draft",
                          assets=[{key: assets[asset_id][key] for key in ("id", "name", "sha256", "license")}
                                  for asset_id in sorted(result["source_checksums"])])
            write_json(output.with_suffix(".json"), result)
    elif kind == "interchange":
        from sutramotion.services.ai_editor.interchange import export_package

        with stage(queue, job_id, "Package editable timeline"):
            output = store.path(f"job-{job_id}.zip")
            result = export_package(timeline, assets, {key: store.asset_path(asset) for key, asset in assets.items()},
                                    output, name=project["title"], max_bytes=store.export_budget(output))
    elif kind in {"analyze", "plan"}:
        from sutramotion.services.ai_editor import analysis, director

        if kind == "plan" and payload.get("mode") == "model":
            with stage(queue, job_id, "Validate model proposal"):
                result = director.model_plan(timeline, assets, payload.get("brief") or "Suggest conservative trims.",
                                             depth=payload.get("depth", "fast"), selected=payload.get("clip_id"))
        else:
            if asset is None or asset["kind"] != "video":
                raise ValueError("Select a project video before running motion analysis")
            filename = checked_source(store, asset)
            label = "Measure visual motion"
            duration = min(asset["duration_ms"], payload.get("target_ms", 30_000))
            with stage(queue, job_id, label):
                report = analysis.analyze(filename, asset["duration_ms"], input_args=media.safe_input(filename),
                                          style=payload.get("style", "cinematic"), target_ms=duration,
                                          progress=lambda portion: queue.node_progress(job_id, label, portion))
            if payload.get("vision"):
                from sutramotion.services.ai_editor.vision import observe

                with stage(queue, job_id, "Inspect sampled frames with local vision"):
                    report["vision"] = observe(filename, store.directory, report)
            if kind == "plan":
                with stage(queue, job_id, "Assemble highlight proposal"):
                    result = director.highlight_plan(timeline, assets, asset_id, report)
            else:
                result = report
    elif kind == "transcribe":
        from sutramotion.services.ai_editor.speech import transcribe

        if asset is None:
            raise ValueError("Select an asset to transcribe")
        with stage(queue, job_id, "Transcribe local speech"), TemporaryDirectory(dir=store.directory) as folder:
            result = transcribe(root, Path(folder), checked_source(store, asset), asset,
                                payload.get("provider", "faster-whisper"), payload.get("language", "auto"),
                                payload.get("translate", False))
    elif kind == "beats":
        from sutramotion.services.ai_editor.analysis import analyze_beats

        if asset is None:
            raise ValueError("Select an audio asset")
        label = "Measure local audio onsets"
        with stage(queue, job_id, label):
            path = checked_source(store, asset)
            result = analyze_beats(path, asset["duration_ms"], input_args=media.safe_input(path),
                                   progress=lambda portion: queue.node_progress(job_id, label, portion))
    else:
        raise ValueError("Unrecognized editor job")
    checkpoint()
    store.complete(job_id, result)

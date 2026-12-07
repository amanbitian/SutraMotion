from __future__ import annotations

import json
import math
import os
import re
import shutil
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from sutramotion.compile.privacy import scan
from sutramotion.engine.cache import Cache
from sutramotion.engine.hashing import file_sha256, stable_hash
from sutramotion.gpu.gateway import provider
from sutramotion.jobs.cancellation import checkpoint
from sutramotion.jobs.queue import JobQueue
from sutramotion.jobs.worker import JobRejected, stage
from sutramotion.media.ffmpeg import run_ffmpeg, stream_rgb_frames
from sutramotion.media.probe import probe
from sutramotion.services.cinematic import h3
from sutramotion.services.cinematic.contracts import (
    CANVAS,
    FPS,
    Production,
    Shot,
    ShotPlan,
)
from sutramotion.services.cinematic.scene_export import export_scene
from sutramotion.services.cinematic.staging import render_frame
from sutramotion.services.drafting import request_structured

VERSION = "2"
KIND = "cinematic"
STOPPED = {"failed", "cancelled", "interrupted", "quarantined"}


def directory(root: Path, identifier: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{32}", identifier):
        raise LookupError("Cinematic project was not found")
    base = (root / "data" / "cinematic" / "projects").resolve()
    folder = (base / identifier).resolve()
    if folder.parent != base or folder.name != identifier:
        raise LookupError("Cinematic project was not found")
    return folder


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def enqueue(root: Path, queue: JobQueue, project: Production) -> dict:
    if scan(project.model_dump_json(), root=root, allow_percentages=True):
        raise ValueError("Remove links and private details from the production")
    if project.output == "h3" and not h3.configured():
        raise ValueError("Configure the local ComfyUI H3 workflow before queuing this render")
    project_id = uuid4().hex
    job_id = queue.enqueue(project_id, [project.format], project.model_dump(mode="json"), kind=KIND)
    return {"id": project_id, "job_id": job_id, "state": "queued"}


def projects(queue: JobQueue, project_id: str | None = None) -> list[dict]:
    with closing(queue.connect()) as db:
        if project_id is None:
            rows = db.execute(
                "SELECT * FROM jobs WHERE rowid IN (SELECT MAX(rowid) FROM jobs WHERE kind=? "
                "GROUP BY project_id) ORDER BY created_at DESC LIMIT 75", (KIND,),
            )
        else:
            rows = db.execute("SELECT * FROM jobs WHERE kind=? AND project_id=? ORDER BY rowid DESC LIMIT 1",
                              (KIND, project_id))
        return [present(dict(row)) for row in rows]


def present(job: dict) -> dict:
    project = json.loads(job["payload"])
    return {"id": job["project_id"], "job_id": job["id"], "state": job["state"], "error": job["error"],
            "title": project["title"], "format": project["format"], "output": project["output"],
            "created_at": job["created_at"]}


def retry(queue: JobQueue, project_id: str, *, expected_job: str | None = None) -> dict:
    with closing(queue.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        job = db.execute("SELECT * FROM jobs WHERE kind=? AND project_id=? ORDER BY rowid DESC LIMIT 1",
                         (KIND, project_id)).fetchone()
        if job is None:
            raise LookupError("Cinematic project was not found")
        if job["state"] not in STOPPED or (expected_job and job["id"] != expected_job):
            raise ValueError("Only the latest stopped cinematic job can be retried")
        new = queue.enqueue(project_id, json.loads(job["formats"]), json.loads(job["payload"]),
                            job["priority"], kind=KIND, transaction=db)
        return {"id": project_id, "job_id": new, "state": "queued"}


def storyboard(root: Path, folder: Path, project: Production) -> ShotPlan:
    persisted = folder / "shot-plan.json"
    if persisted.is_file():
        return ShotPlan.model_validate_json(persisted.read_text(encoding="utf-8"))
    if project.shots:
        plan = ShotPlan(shots=project.shots)
    else:
        engine = provider(model_env="SUTRAMOTION_CINEMATIC_DIRECTOR_MODEL")
        schema = ShotPlan.model_json_schema()
        schema["properties"]["shots"].update(minItems=project.director_shots, maxItems=project.director_shots)
        messages = [
            {"role": "system", "content": "Plan a short animated storyboard for two reusable stage actors, "
             "Amber and Teal. Use only schema actions, camera moves, cast and locations. Follow the shot count and "
             "the requested actors and actions. Set direction as concise framing and art notes, with no links or commands."},
            {"role": "user", "content": json.dumps({"title": project.title, "brief": project.brief,
             "format": project.format, "shot_count": project.director_shots, "seconds_per_shot": project.director_seconds})},
        ]
        for attempt in range(2):
            raw = request_structured(engine, messages, ShotPlan, timeout=180,
                                     max_tokens=350 + 260 * project.director_shots,
                                     schema_document=schema, role="cinematic_director")
            try:
                plan = ShotPlan.model_validate_json(raw)
                if len(plan.shots) != project.director_shots:
                    raise ValueError("incorrect shot count")
                if scan(plan.model_dump_json(), root=root, allow_percentages=True):
                    raise ValueError("private data in plan")
                plan = ShotPlan(shots=[shot.model_copy(update={"seconds": project.director_seconds}) for shot in plan.shots])
                break
            except ValueError:
                if attempt == 1:
                    raise JobRejected("The director did not produce a valid shot plan")
                messages.append({"role": "user", "content": f"Return exactly {project.director_shots} shots using only the allowed fields."})
    write_json(persisted, plan.model_dump(mode="json"))
    return plan


def verify(path: Path, size: tuple[int, int], duration: int, *, decode: bool = True) -> None:
    meta = probe(path)
    stream = next((item for item in meta["streams"] if item.get("codec_type") == "video"), {})
    seconds = float(stream.get("duration") or meta["format"].get("duration") or 0)
    if ((stream.get("width"), stream.get("height")) != size or stream.get("r_frame_rate") != f"{FPS}/1"
            or stream.get("codec_name") != "h264" or not math.isfinite(seconds)
            or abs(seconds-duration) > 1.5 / FPS):
        raise JobRejected("Video dimensions, frame rate, or shot duration failed validation")
    if decode:
        run_ffmpeg(["-v", "error", "-xerror", "-threads", "2", "-i", str(path), "-f", "null", "-"], timeout=120)


def playblast(cache: Cache, shot: Shot, project: Production) -> str:
    size = CANVAS[project.format]
    key = stable_hash([VERSION, shot.model_dump(exclude={"title", "direction"}), size, project.palette])
    with cache.lock("guide", key):
        if cache.valid("guide", key):
            return key
        with TemporaryDirectory(prefix="guide-", dir=cache.root / "tmp") as scratch:
            folder = Path(scratch)
            def frames():
                for frame in range(shot.seconds * FPS):
                    image = render_frame(shot, project.palette, size, frame / FPS)
                    if frame == (shot.seconds * FPS) // 2:
                        image.save(folder / "cover.png")
                    yield image.tobytes()
            video = folder / "shot.mp4"
            stream_rgb_frames(frames(), *size, ["-c:v", "libx264", "-preset", "veryfast", "-threads", "3",
                                               "-pix_fmt", "yuv420p", "-crf", "18", str(video)], fps=FPS)
            verify(video, size, shot.seconds)
            # Keep its cache independent of the display title assigned by an editor.
            export_scene(shot.model_copy(update={"title": "Shot"}), project.palette, size, folder / "scene.gltf")
            cache.commit("guide", key, folder, ["shot.mp4", "cover.png", "scene.gltf"])
    return key


def refinement(root: Path, cache: Cache, shot: Shot, project: Production, guide_key: str, graph: dict) -> str:
    guide = cache.entry("guide", guide_key) / "shot.mp4"
    direction = (
        f"Use <Video 1> for the complete staging and camera motion. Original cinematic anime, {project.palette} lighting, {shot.setting}. "
        f"Preserve the staged character count, placement, {shot.action} action, {shot.camera} camera and timing. "
        f"{shot.direction}"
    )
    key = stable_hash([VERSION, file_sha256(guide), graph, direction, shot.seconds])
    with cache.lock("h3", key):
        if cache.valid("h3", key):
            return key
        with TemporaryDirectory(prefix="h3-", dir=cache.root / "tmp") as scratch:
            folder = Path(scratch)
            original = folder / "original.mp4"
            receipt = cache.entry("h3", key).with_suffix(".remote.json")
            h3.refine(root, graph, guide, direction, original, receipt)
            meta = probe(original)
            stream = next((item for item in meta["streams"] if item.get("codec_type") == "video"), None)
            input_seconds = float((stream or {}).get("duration") or meta["format"].get("duration") or 0)
            if stream is None or not math.isfinite(input_seconds) or input_seconds < shot.seconds - 1 / FPS:
                receipt.unlink(missing_ok=True)
                raise JobRejected("The H3 result ended before the staged shot")
            audio = any(stream.get("codec_type") == "audio" for stream in meta["streams"])
            width, height = CANVAS[project.format]
            run_ffmpeg(["-v", "error", "-i", str(original),
                        *([] if audio else ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]),
                        "-map", "0:v:0", "-map", "0:a:0" if audio else "1:a:0",
                        "-vf", f"fps={FPS},scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}",
                        "-af", "apad", "-t", str(shot.seconds), "-c:v", "libx264", "-preset", "veryfast",
                        "-threads", "3", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2",
                        str(folder / "shot.mp4")], timeout=120)
            verify(folder / "shot.mp4", (width, height), shot.seconds)
            cache.commit("h3", key, folder, ["shot.mp4"])
            receipt.unlink(missing_ok=True)
    return key


def run_production(root: Path, queue: JobQueue, job: dict) -> None:
    project = Production.model_validate_json(job["payload"])
    folder = directory(root, job["project_id"])
    folder.mkdir(parents=True, exist_ok=True)
    cache = Cache(folder.parents[1] / "cache")
    if shutil.disk_usage(folder).free < 512 * 1024**2:
        raise RuntimeError("Cinematic rendering needs at least 512 MB of free storage")
    with stage(queue, job["id"], "Shot plan"):
        plan = storyboard(root, folder, project)
    shots = [{"shot": shot.model_dump(mode="json")} for shot in plan.shots]
    for index, shot in enumerate(plan.shots, 1):
        with stage(queue, job["id"], f"Shot {index} · 3D playblast"):
            shots[index-1]["guide"] = playblast(cache, shot, project)
            write_json(folder / "progress.json", {"shots": shots})
    renderer = "guide"
    if project.output == "h3":
        renderer = "h3"
        for index, row in enumerate(shots, 1):
            shot = Shot.model_validate(row["shot"])
            with stage(queue, job["id"], f"Shot {index} · H3 refinement"):
                graph = h3.workflow(project.format, shot.seconds)
                row["h3"] = refinement(root, cache, shot, project, row["guide"], graph)
                write_json(folder / "progress.json", {"shots": shots})
    with stage(queue, job["id"], "Assemble and decode"), TemporaryDirectory(prefix=".final-", dir=folder) as work:
        staging = Path(work)
        paths = [cache.entry(renderer, row[renderer]) / "shot.mp4" for row in shots]
        for index, path in enumerate(paths):
            mapped = staging / f"shot-{index}.mp4"
            try:
                os.link(path, mapped)
            except OSError:
                shutil.copyfile(path, mapped)
        (staging / "concat.txt").write_text("".join(
            f"file 'shot-{index}.mp4'\nduration {shot.seconds}\n" for index, shot in enumerate(plan.shots)
        ), encoding="ascii")
        video = staging / "cinematic.mp4"
        duration = sum(shot.seconds for shot in plan.shots)
        # AAC adds priming packets at each shot boundary. Repair audio timestamps in one track.
        codecs = ["-c", "copy"]
        if renderer == "h3" and len(paths) > 1:
            codecs = ["-c:v", "copy", "-c:a", "aac", "-af",
                      f"aresample=async=1:first_pts=0:min_hard_comp=0.001,atrim=duration={duration}"]
        run_ffmpeg(["-v", "error", "-f", "concat", "-safe", "1", "-i", "concat.txt", *codecs,
                    "-movflags", "+faststart", video.name], cwd=staging, timeout=90)
        verify(video, CANVAS[project.format], duration)
        digest = file_sha256(video)
        checkpoint()
        video.replace(folder / video.name)
        write_json(folder / "manifest.json", {"title": project.title, "sha256": digest,
                                              "seconds": duration, "fps": FPS, "shots": shots,
                                              "renderer": project.output, "size": CANVAS[project.format]})

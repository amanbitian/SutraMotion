"""One record per video: what it is, how long it took and what the language model was asked."""
from __future__ import annotations

import json
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from sutramotion.gpu import gateway
from sutramotion.jobs.eta import PLAN
from sutramotion.jobs.queue import JobQueue

FPS = 30
# The build's own timers, in the order the work happens.
STAGES = {"scene_audio": "Narration", "audio_mastering": "Audio mix", "scene_render": "Animation",
          "export_and_peak_check": "Export"}
JOBS = {"explainer_create": "Made the video", "build": "Rebuilt the video", "cinematic": "Made the video",
        "story_episode": "Made the episode", "retake": "Recorded a new take", "comfy_art": "Drew artwork"}
TYPES = {"cinematic": "Cinematic", "story_episode": "Anime episode"}


def _seconds(start: str | None, end: str | None) -> float:
    if not start:
        return 0.0
    until = datetime.fromisoformat(end) if end else datetime.now(UTC)
    return max(0.0, (until - datetime.fromisoformat(start)).total_seconds())


def _read(path: Path) -> dict:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        return document if isinstance(document, dict) else {}
    except (OSError, ValueError):
        return {}


def _latest_video(bundles: list[dict]) -> dict:
    """The newest finished video, passing over previews of a single scene."""
    for bundle in reversed(bundles):
        files = json.loads(bundle["files"])
        manifest = _read(Path(files.get("manifest_public", {}).get("path", "")))
        if not manifest or "video" not in files:
            continue
        if not manifest.get("brand_intro_frames") and len(manifest.get("scenes", [])) == 1 and "motion_style" in manifest:
            continue
        stages = manifest.get("stage_seconds") or {}
        return {"video_seconds": round(manifest.get("duration_frames", 0) / FPS),
                "bytes": files["video"].get("bytes"), "folder": str(Path(files["video"]["path"]).parent),
                "scenes": len(manifest.get("scenes", [])), "devices": manifest.get("render_devices") or {},
                "steps": [{"name": label, "seconds": round(stages[key])} for key, label in STAGES.items()
                          if key in stages]}
    return {}


def report(root: Path, queue: JobQueue) -> dict:
    asked: dict[str, list[dict]] = {}
    for entry in gateway.request_log():
        asked.setdefault(entry["video"], []).append(entry)
    jobs: dict[str, list[dict]] = {}
    nodes: dict[str, dict] = {}
    bundles: dict[str, list[dict]] = {}
    episodes: dict[str, dict] = {}
    with closing(queue.connect()) as db:
        for row in db.execute("SELECT * FROM jobs WHERE kind NOT GLOB 'editor_*' ORDER BY created_at"):
            jobs.setdefault(row["project_id"], []).append(dict(row))
        for row in db.execute("SELECT id FROM editor_projects"):
            asked.pop(row["id"], None)
        for row in db.execute("SELECT * FROM job_nodes WHERE node=?", (PLAN,)):
            nodes[row["job_id"]] = dict(row)
        for row in db.execute("SELECT * FROM bundles ORDER BY created_at"):
            bundles.setdefault(row["project_id"], []).append(dict(row))
        for row in db.execute("SELECT id,snapshot FROM studio_episodes"):
            episodes[row["id"]] = json.loads(row["snapshot"])
    explainers = {path.parent.name: path for path in (root / "projects").glob("*/explainer.json")}

    videos = []
    for video_id in {*jobs, *asked, *explainers}:
        runs, requests = jobs.get(video_id, []), asked.get(video_id, [])
        meta = _read(explainers[video_id]) if video_id in explainers else {}
        brief = json.loads(runs[0]["payload"] or "{}") if runs else {}
        made = _latest_video(bundles.get(video_id, []))
        steps = made.pop("steps", [])
        plan = next((nodes[run["id"]] for run in runs if run["id"] in nodes), None)
        if plan:
            steps = [{"name": "Script", "seconds": round(_seconds(plan["started_at"], plan["finished_at"]))}, *steps]
        latest = runs[-1] if runs else None
        if video_id in explainers:
            created = datetime.fromtimestamp(explainers[video_id].stat().st_mtime, UTC).isoformat()
        else:
            created = requests[0]["at"] if requests else ""
        videos.append({
            "id": video_id,
            "title": (meta.get("title") or episodes.get(video_id, {}).get("topic") or brief.get("title")
                      or brief.get("idea") or video_id),
            "type": TYPES.get(runs[0]["kind"] if runs else "", "Explainer" if meta or brief.get("idea") else "Project"),
            "created": runs[0]["created_at"] if runs else created,
            "state": latest["state"] if latest else "storyboard only",
            "error": latest["error"] if latest else None,
            "formats": meta.get("formats") or (json.loads(latest["formats"]) if latest else []),
            "renderer": meta.get("renderer"),
            "requested_seconds": brief.get("seconds") if not brief.get("script") else None,
            "making_seconds": round(sum(_seconds(run["started_at"], run["finished_at"]) for run in runs
                                        if run["state"] != "queued")),
            "steps": steps,
            "input": sum(item["input"] for item in requests),
            "output": sum(item["output"] for item in requests),
            "requests": len(requests),
            "model_seconds": round(sum(item["seconds"] for item in requests)),
            "models": sorted({item["model"] for item in requests if item["model"]}),
            "jobs": [{"what": JOBS.get(run["kind"], run["kind"]), "at": run["started_at"] or run["created_at"],
                      "state": run["state"], "seconds": round(_seconds(run["started_at"], run["finished_at"]))
                      if run["state"] != "queued" else 0} for run in runs],
            "request_log": [{key: item[key] for key in ("at", "task", "input", "output", "seconds")}
                            for item in requests],
            **made,
        })
    videos.sort(key=lambda item: item["created"], reverse=True)
    return {"videos": videos, "totals": {
        "videos": len(videos), **{key: sum(item.get(key) or 0 for item in videos) for key in
                                  ("input", "output", "requests", "model_seconds", "making_seconds", "video_seconds")}}}

"""How long jobs still need, learned from the jobs this computer has already finished."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from statistics import median

from ruamel.yaml import YAML

from sutramotion.jobs.queue import JobQueue
from sutramotion.services.explainers import scene_total

PLAN = "Plan narration and scenes"
# Seconds of waiting, used until this computer has finished a job to learn from. A step takes "start" seconds to
# deliver its first scene and then one rate for each further scene. Script and export are per scene.
DEFAULTS = {"script": 6.0, "narration_start": 60.0, "narration": 3.5,
            "animation_start": 10.0, "animation": 2.0, "export": 1.0}


def _time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _span(start: datetime, end: datetime) -> float:
    return max(0.0, (end - start).total_seconds())


def _group(nodes: list[dict], prefix: str) -> list[dict]:
    return [node for node in nodes if node["node"].startswith(prefix)]


def _times(nodes: list[dict], since: datetime | None = None) -> tuple[datetime | None, list[datetime]]:
    """When a step began and when each of its finished scenes arrived."""
    # A job restarted after an interruption keeps its first start times, so nothing counts from before this run.
    starts = [max(_time(node["started_at"]), since or _time(node["started_at"])) for node in nodes if node["started_at"]]
    finished = sorted(_time(node["finished_at"]) for node in nodes
                      if node["state"] in {"completed", "cached"} and node["finished_at"])
    return min(starts, default=None), finished


STEADY = 6  # Finished scenes needed before a step's own pace means something.


def _pace(step: str, start: datetime, finished: list[datetime], end: datetime) -> float:
    """Seconds per scene. Scenes are made several at a time, so they arrive in batches."""
    if step == "narration":  # the voice engine's slow start is not part of its pace
        return _span(finished[0], end) / (len(finished) - 1)
    return _span(start, end) / len(finished)


def learn(history: list[tuple[dict, list[dict]]]) -> dict[str, float]:
    samples: dict[str, list[float]] = {name: [] for name in DEFAULTS}
    for _, nodes in history:
        audio, render = _group(nodes, "scene_audio:"), _group(nodes, "scene_render:")
        plan_start, planned = _times(_group(nodes, PLAN))
        if planned and audio:
            samples["script"].append(_span(plan_start, planned[-1]) / len(audio))
        for name, group in (("narration", audio), ("animation", render)):
            start, finished = _times(group)
            if finished:
                samples[name + "_start"].append(_span(start, finished[0]))
            if len(finished) >= STEADY:
                samples[name].append(_pace(name, start, finished, finished[-1]))
        export_start, exported = _times(_group(nodes, "export:"))
        render_start, rendered = _times(render)
        if exported and rendered and audio:
            # The export step wraps the animation; what is left over is mixing and joining.
            extra = _span(export_start, exported[-1]) - _span(render_start, rendered[-1])
            samples["export"].append(max(0.0, extra) / len(audio))
    return {name: median(values) if values else DEFAULTS[name] for name, values in samples.items()}


def _scene_count(root: Path, project_id: str, payload: dict) -> int:
    if payload.get("scene"):
        return 1
    story = root / "projects" / project_id / "storyboard.yaml"
    if story.is_file():
        return len(YAML(typ="safe").load(story.read_text(encoding="utf-8"))["scenes"])
    if payload.get("script"):
        return max(1, round(len(payload["script"].split()) / 60))
    return scene_total(payload.get("seconds") or 30)


def _scene_step(name: str, rate_name: str, nodes: list[dict], total: int, rates: dict,
                since: datetime | None, now: datetime) -> dict:
    start, finished = _times(nodes, since)
    done = min(len(finished), total)
    left = total - done
    rate = rates[rate_name]
    if done >= STEADY:
        rate = _pace(rate_name, start, finished, now)  # this job's own pace
    if not left:
        remaining = 0.0
    elif done:
        remaining = left * rate
    else:
        waited = _span(start, now) if start else 0.0
        remaining = max(5.0, rates[rate_name + "_start"] - waited) + (left - 1) * rate
    state = "completed" if not left else "running" if start else "pending"
    return {"name": name, "state": state, "done": done, "total": total, "remaining": round(remaining)}


def _build_steps(root: Path, job: dict, nodes: list[dict], rates: dict, now: datetime) -> list[dict]:
    payload = json.loads(job["payload"] or "{}")
    formats = json.loads(job["formats"] or "[]") or ["youtube"]
    scenes = _scene_count(root, job["project_id"], payload)
    since = _time(job["started_at"])
    steps = []
    if job["kind"] == "explainer_create":
        plan = next(iter(_group(nodes, PLAN)), None)
        expected = rates["script"] * scenes
        if plan and plan["state"] == "completed":
            state, remaining = "completed", 0.0
        elif plan:
            waited = _span(max(_time(plan["started_at"]), since), now)
            share = plan["progress"] or 0
            # A long script reports each finished part, which beats the learned rate.
            state, remaining = "running", waited * (1 - share) / share if share else max(5.0, expected - waited)
        else:
            state, remaining = "pending", expected
        steps.append({"name": "Script", "state": state, "done": int(state == "completed"), "total": 1,
                      "remaining": round(remaining)})
        if payload.get("render_now") is False:
            return steps
    steps.append(_scene_step("Narration", "narration", _group(nodes, "scene_audio:"), scenes, rates, since, now))
    steps.append(_scene_step("Animation", "animation", _group(nodes, "scene_render:"), scenes * len(formats),
                             rates, since, now))
    exports = _group(nodes, "export:")
    exported = sum(node["state"] == "completed" for node in exports)
    over = exported >= len(formats)
    steps.append({"name": "Export", "state": "completed" if over else "running" if exports else "pending",
                  "done": exported, "total": len(formats),
                  "remaining": 0 if over else max(3, round(rates["export"] * scenes))})
    return steps


def estimates(root: Path, queue: JobQueue, now: datetime | None = None) -> dict[str, dict]:
    """Time left for every queued or running job. One worker takes them in turn."""
    active = queue.active()
    if not active:
        return {}
    now = now or datetime.now(UTC)
    history = queue.history()
    rates = learn([(job, nodes) for job, nodes in history if job["kind"] in {"explainer_create", "build"}])
    durations: dict[str, list[float]] = {}
    for job, _ in history:
        if job["started_at"] and job["finished_at"]:
            durations.setdefault(job["kind"], []).append(_span(_time(job["started_at"]), _time(job["finished_at"])))
    result, ahead = {}, 0
    for job in active:
        running = job["state"] == "running"
        job = job if running else {**job, "started_at": None}
        nodes = queue.get(job["id"])["nodes"] if running else []
        if job["kind"] in {"explainer_create", "build"}:
            steps = _build_steps(root, job, nodes, rates, now)
            remaining = sum(step["remaining"] for step in steps)
        else:
            steps = []
            usual = durations.get(job["kind"])
            elapsed = _span(_time(job["started_at"]), now) if running else 0.0
            remaining = round(max(5.0, median(usual) - elapsed)) if usual else None
        result[job["id"]] = {"remaining": remaining, "starts_in": None if running else ahead, "steps": steps}
        ahead = None if ahead is None or remaining is None else ahead + remaining
    return result

"""Reorder the waiting jobs and describe the whole queue for the Queue page."""
from __future__ import annotations

import json
from contextlib import closing
from pathlib import Path

from sutramotion.jobs import eta as estimate
from sutramotion.jobs.queue import JobQueue
from sutramotion.jobs.worker import worker_running

WHERE = {"top", "up", "down", "bottom"}
RECENT = 8


def _editor(kind: str) -> bool:
    return kind.startswith("editor_")


def move(queue: JobQueue, job_id: str, where: str) -> list[str]:
    """Move one queued job and return the new run order of the films (not editor jobs)."""
    if where not in WHERE:
        raise ValueError("where must be top, up, down or bottom")
    with closing(queue.connect()) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            # The order JobQueue.claim() uses, so what is shown is what runs.
            rows = db.execute("SELECT id,kind FROM jobs WHERE state='queued' ORDER BY priority DESC,created_at").fetchall()
            films = [row["id"] for row in rows if not _editor(row["kind"])]
            if job_id not in films:
                raise ValueError("Only a waiting job can be moved")
            index = films.index(job_id)
            films.pop(index)
            target = {"top": 0, "up": max(0, index - 1), "down": min(len(films), index + 1), "bottom": len(films)}[where]
            films.insert(target, job_id)
            # Editor jobs keep their places; films fill the other places in the new order.
            order, queued = [], iter(films)
            for row in rows:
                order.append(row["id"] if _editor(row["kind"]) else next(queued))
            for place, queued_id in enumerate(order):
                db.execute("UPDATE jobs SET priority=? WHERE id=? AND state='queued'", (len(order) - place, queued_id))
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
    return films


def _title(root: Path, project_id: str) -> str:
    try:
        data = json.loads((root / "projects" / project_id / "explainer.json").read_text(encoding="utf-8"))
        return str(data.get("title") or project_id)
    except (OSError, ValueError, AttributeError):
        return project_id


def _view(root: Path, job: dict, left: dict, position: int | None = None) -> dict:
    return {"id": job["id"], "kind": job["kind"], "state": job["state"], "project_id": job["project_id"],
            "title": _title(root, job["project_id"]), "error": job.get("error"),
            "created_at": job.get("created_at"), "started_at": job.get("started_at"),
            "finished_at": job.get("finished_at"), "position": position, "eta": left.get(job["id"])}


def board(root: Path, queue: JobQueue) -> dict:
    """The running job, the waiting jobs in run order, and the latest finished ones."""
    active = [job for job in queue.active() if not _editor(job["kind"])]
    left = estimate.estimates(root, queue)
    running = [_view(root, job, left) for job in active if job["state"] == "running"]
    waiting = [_view(root, job, left, place) for place, job in
               enumerate((job for job in active if job["state"] == "queued"), 1)]
    with closing(queue.connect()) as db:
        rows = [dict(row) for row in db.execute(
            "SELECT * FROM jobs WHERE state NOT IN ('queued','running') AND kind NOT GLOB 'editor_*' "
            "ORDER BY COALESCE(finished_at,updated_at) DESC LIMIT ?", (RECENT,))]
    return {"worker": worker_running(queue),
            "running": running, "waiting": waiting, "recent": [_view(root, job, left) for job in rows]}

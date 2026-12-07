from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from stat import S_ISREG
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from sutramotion.api.auth import check_csrf, current_user, require_role
from sutramotion.engine.hashing import file_sha256
from sutramotion.jobs.queue import JobQueue
from sutramotion.services.cinematic import h3, production
from sutramotion.services.cinematic.contracts import Production

viewer = [Depends(current_user)]
producer = [Depends(require_role("producer")), Depends(check_csrf)]
router = APIRouter(prefix="/api/cinematic", tags=["cinematic"])


def resources():
    from sutramotion.api.app import DB, ROOT

    return ROOT, JobQueue(DB)


Storage = Annotated[tuple, Depends(resources)]


def project(queue: JobQueue, project_id: str):
    rows = production.projects(queue, project_id)
    if not rows:
        raise HTTPException(404, "Cinematic project was not found")
    return rows[0]


@router.get("", dependencies=viewer)
def workspace(storage: Storage):
    _, queue = storage
    return {"projects": production.projects(queue), "h3": h3.configured()}


@router.post("", status_code=202, dependencies=producer)
def create(body: Production, storage: Storage):
    try:
        return production.enqueue(*storage, body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/{project_id}", dependencies=viewer)
def details(project_id: str, storage: Storage):
    root, queue = storage
    item = project(queue, project_id)
    folder = production.directory(root, project_id)
    job = queue.get(item["job_id"])
    return {**item, "request": Production.model_validate_json(job["payload"]), "nodes": job["nodes"],
            "shots": production.read_json(folder / "progress.json").get("shots", []),
            "manifest": production.read_json(folder / "manifest.json") if item["state"] == "completed" else None}


@router.post("/{project_id}/cancel", dependencies=producer)
def cancel(project_id: str, storage: Storage):
    _, queue = storage
    if not queue.cancel(project(queue, project_id)["job_id"]):
        raise HTTPException(409, "This cinematic project is no longer cancellable")
    return {"state": "cancelled"}


@router.post("/{project_id}/retry", status_code=202, dependencies=producer)
def retry(project_id: str, storage: Storage):
    _, queue = storage
    try:
        return production.retry(queue, project_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


def _file_identity(stat) -> tuple[int, int, int, int, int]:
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


@lru_cache(maxsize=128)
def _digest(path: Path, identity: tuple[int, int, int, int, int]) -> str:
    checksum = file_sha256(path)
    if _file_identity(path.stat()) != identity:
        raise OSError("Cinematic artifact changed during validation")
    return checksum


@router.get("/{project_id}/files/{role}", dependencies=viewer)
def artifact(project_id: str, role: str, storage: Storage, shot: int = 1, download: bool = False):
    root, queue = storage
    item = project(queue, project_id)
    folder = production.directory(root, project_id)
    unavailable = HTTPException(404, "Cinematic artifact is unavailable")
    if role == "video":
        if item["state"] != "completed":
            raise unavailable
        target = (folder / "cinematic.mp4").resolve()
        expected_parent = folder
        expected = production.read_json(folder / "manifest.json").get("sha256")
    elif role in {"guide", "h3", "cover", "scene"}:
        shots = production.read_json(folder / "progress.json").get("shots", [])
        if not 1 <= shot <= len(shots):
            raise unavailable
        kind = "h3" if role == "h3" else "guide"
        key = shots[shot-1].get(kind, "")
        if not re.fullmatch(r"[a-f0-9]{64}", key):
            raise unavailable
        cache = folder.parents[1] / "cache"
        entry = cache / kind / key[:2] / key
        filename = {"cover": "cover.png", "scene": "scene.gltf"}.get(role, "shot.mp4")
        target = (entry / filename).resolve()
        expected_parent = entry
        manifest = production.read_json(entry / "meta.json")
        expected = manifest.get("outputs", {}).get(filename, {}).get("sha256")
    else:
        raise unavailable
    if target.parent != expected_parent or not isinstance(expected, str):
        raise unavailable
    try:
        stat = target.stat()
        if not S_ISREG(stat.st_mode) or _digest(target, _file_identity(stat)) != expected:
            raise unavailable
    except OSError as exc:
        raise unavailable from exc
    return FileResponse(target, stat_result=stat, filename=target.name if download else None,
                        headers={"Cache-Control": "private, no-store", "ETag": f'"{expected}"'})

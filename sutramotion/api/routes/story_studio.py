from __future__ import annotations

import re
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import FileResponse

from sutramotion.api.auth import check_csrf, current_user, require_role
from sutramotion.engine.hashing import file_sha256
from sutramotion.jobs.queue import JobQueue
from sutramotion.services.comfy_art import configured
from sutramotion.services.story_studio.contracts import (
    Channel,
    Character,
    Episode,
    Schedule,
)
from sutramotion.services.story_studio.pipeline import DELIVERY_FILES
from sutramotion.services.story_studio.planning import ATTEMPTS, channel_of
from sutramotion.services.story_studio.store import Conflict, Store, requirements

router = APIRouter(prefix="/api/story-studio", tags=["story-studio"])
producer = [Depends(require_role("producer")), Depends(check_csrf)]


def get_store() -> Store:
    from sutramotion.api.app import DB, ROOT

    return Store(ROOT, JobQueue(DB))


Studio = Annotated[Store, Depends(get_store)]
User = Annotated[dict, Depends(current_user)]
authenticated = [Depends(current_user)]


def summary(store: Store, episode: dict) -> dict:
    snapshot = episode["snapshot"]
    channel = snapshot["channel"]
    script = store.get(episode["id"], "script")
    return {**{key: value for key, value in episode.items() if key != "snapshot"},
            "title": script["script"]["title"] if script else snapshot["topic"] or "Automatic topic",
            "channel": {"id": channel["id"], "name": channel["name"], "version": channel["version"]}}


@router.get("", dependencies=authenticated)
def workspace(store: Studio):
    return {"channels": store.profiles("channel"), "characters": store.profiles("character"),
            "episodes": [summary(store, item) for item in store.list_episodes()],
            "counts": store.counts(), "schedules": store.schedules(), "comfyui": configured()}


@router.post("/channels/validate", dependencies=producer)
def validate_channel(profile: Channel, store: Studio):
    try:
        return {"requirements": store.inspect_channel(profile)}
    except LookupError as exc:
        raise HTTPException(422, str(exc)) from exc


def save_profile(store, profile, user, base_version):
    try:
        return store.save_profile(profile, user["id"], base_version)
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except (LookupError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/channels", status_code=201, dependencies=producer)
def save_channel(profile: Channel, user: User, store: Studio, base_version: Annotated[int, Query(ge=0)] = 0):
    return save_profile(store, profile, user, base_version)


@router.post("/characters", status_code=201, dependencies=producer)
def save_character(profile: Character, user: User, store: Studio, base_version: Annotated[int, Query(ge=0)] = 0):
    return save_profile(store, profile, user, base_version)


@router.post("/episodes", status_code=202, dependencies=producer)
def enqueue(body: Episode, user: User, store: Studio, idempotency_key: Annotated[str | None, Header()] = None):
    if idempotency_key and not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", idempotency_key):
        raise HTTPException(422, "Invalid idempotency key")
    try:
        return [summary(store, item) for item in store.enqueue(body, user["id"], idempotency_key or uuid4().hex)]
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except (LookupError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/schedules", status_code=201, dependencies=producer)
def schedule(spec: Schedule, user: User, store: Studio):
    try:
        return store.schedule(user["id"], spec)
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except (LookupError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/schedules/{schedule_id}/stop", dependencies=producer)
def stop_schedule(schedule_id: str, store: Studio):
    if not store.stop_schedule(schedule_id):
        raise HTTPException(409, "This schedule is no longer active")
    return {"state": "stopped"}


def get_episode(store: Store, episode_id: str):
    try:
        return store.episode(episode_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/episodes/{episode_id}", dependencies=authenticated)
def episode_details(episode_id: str, store: Studio):
    episode = get_episode(store, episode_id)
    snapshot = episode["snapshot"]
    channel = channel_of(snapshot)
    delivery = store.get(episode_id, "delivery") if episode["state"] == "completed" else None
    script = store.get(episode_id, "script")
    return {**summary(store, episode), "nodes": store.queue.get(episode["job_id"])["nodes"],
            "requirements": requirements(channel, snapshot["brief"], snapshot["topic"]),
            "concepts": store.get(episode_id, "concepts"), "script": script,
            "attempts": [report for attempt in range(1, ATTEMPTS + 1)
                         if (report := store.get(episode_id, f"attempt:{attempt}"))],
            "technical": store.get(episode_id, "technical") or [],
            "sources": [item.model_dump(exclude={"quotation"}) for item in channel.evidence],
            "manifest": delivery["manifest"] if delivery else None, "auto_export": channel.auto_export}


@router.post("/episodes/{episode_id}/retry", status_code=202, dependencies=producer)
def retry(episode_id: str, store: Studio):
    try:
        return summary(store, store.retry(episode_id))
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/episodes/{episode_id}/cancel", dependencies=producer)
def cancel(episode_id: str, store: Studio):
    episode = get_episode(store, episode_id)
    if not store.queue.cancel(episode["job_id"]):
        raise HTTPException(409, "Episode is no longer cancellable")
    return {"state": "cancelled"}


@router.get("/episodes/{episode_id}/files/{role}", dependencies=authenticated)
def artifact(episode_id: str, role: str, store: Studio, download: bool = False):
    episode = get_episode(store, episode_id)
    channel = channel_of(episode["snapshot"])
    name = DELIVERY_FILES.get(role)
    if not name or episode["state"] != "completed" or (not channel.auto_export and
                                                       (download or role not in {"video", "captions", "cover"})):
        raise HTTPException(404, "Episode artifact is unavailable")
    delivery = store.get(episode_id, "delivery")
    folder = store.directory(episode_id)
    candidate = (folder / name).resolve()
    if (not delivery or candidate.parent != folder or not candidate.is_file()
            or delivery["files"].get(name) != file_sha256(candidate)):
        raise HTTPException(404, "Episode artifact is unavailable")
    return FileResponse(candidate, filename=name if download else None, headers={"Cache-Control": "private, no-store"})

"""Read-only browser projections of saved HyperFrames compositions."""
from __future__ import annotations

from contextlib import closing

from sutramotion.services.ai_editor import proxies
from sutramotion.services.ai_editor.hyperframes.composition import (
    Extension,
    compile_project,
)
from sutramotion.services.ai_editor.store import Conflict, Store


def projection(store: Store, project_id: str, actor: dict, revision: int, since: int | None, *, working=None) -> dict:
    with closing(store.queue.connect()) as db:
        db.execute("BEGIN")
        project = store.project(db, project_id, actor)
        store.expect(project, revision)
        current = store.timeline(db, project_id, revision)
        if since is not None and since > revision:
            raise Conflict("Live preview base revision is newer than the saved revision")
        previous = store.timeline(db, project_id, since) if since is not None and since != revision else None
        assets = store.assets(db, project_id)
    if working is not None:
        current = working

    def describe(timeline, number):
        if not timeline.duration_ms:
            return {"layers": [], "warnings": [], "duration_frames": 0, "profile": timeline.profile.model_dump(),
                    "extension": timeline.composition or Extension().model_dump(mode="json")}
        return compile_project(timeline, assets, Extension.model_validate(timeline.composition or {}),
                               project_id=project_id, revision=number, preview=False, start_ms=None,
                               end_ms=None, max_bytes=0, browser=True).document

    document = describe(current, revision)
    if since == revision:
        former = document["layers"]
    else:
        former = describe(previous, since)["layers"] if previous is not None else []
    old = {layer["id"]: layer for layer in former}
    layers = {layer["id"]: layer for layer in document["layers"]}
    referenced = {layer[key] for layer in layers.values() for key in ("asset_id", "image_asset_id") if key in layer}
    sources = {}
    for asset_id in referenced:
        item = assets[asset_id]
        exists = store.asset_path(item).is_file()
        sources[asset_id] = {"name": item["name"], "kind": item["kind"], "available": exists,
                             "audio_streams": item["audio_streams"],
                             "proxies": proxies.available(store, item) if exists and item["kind"] == "video" else []}
    return {"project_id": project_id, "revision": revision, "base_revision": since,
            "motion": document["extension"].get("motion"),
            "composition_id": document["extension"].get("id", "main"),
            "profile": document["profile"], "duration_frames": document["duration_frames"],
            "duration_ms": current.duration_ms, "background": document["extension"]["background"],
            "caption_size": round(current.profile.height * .049), "warnings": document["warnings"], "assets": sources,
            "upsert": [layer for key, layer in layers.items() if old.get(key) != layer],
            "remove": sorted(old.keys() - layers.keys())}

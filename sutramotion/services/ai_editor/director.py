"""Bounded proposals from local rules or the shared model gateway."""
from __future__ import annotations

import json
from uuid import uuid4

from pydantic import Field, ValidationError

from sutramotion.services.ai_editor.timeline import (
    ID,
    Clip,
    Clock,
    Strict,
    Timeline,
    Track,
)
from sutramotion.services.drafting import request_structured


class Trim(Strict):
    clip_id: ID
    source_in_ms: Clock
    source_out_ms: Clock


class Proposal(Strict):
    summary: str = Field(min_length=1, max_length=1000)
    trims: list[Trim] = Field(default_factory=list, max_length=24)


def model_plan(timeline: Timeline, assets: dict, brief: str, *, depth: str, selected: str | None) -> dict:
    editable = {clip.id: clip for track in timeline.tracks if not track.locked for clip in track.clips
                if selected is None or clip.id == selected}
    if not editable:
        raise ValueError("Select an unlocked timeline clip before requesting a model plan")
    if len(editable) > 24:
        raise ValueError("Scope a model request to at most 24 timeline clips")
    collected = [{"clip_id": clip.id, "source_in_ms": clip.source_in_ms, "source_out_ms": clip.source_out_ms,
                  "media_kind": assets[clip.asset_id]["kind"], "speed": clip.speed} for clip in editable.values()]
    messages = [{"role": "system", "content": "Return a proposal for source trims inside the provided clip boundaries. "
                 "This request provides timing metadata only. Do not claim to see or hear footage. "
                 "Do not invent source IDs or use paths, URLs, commands or tools. User text describes the desired edit. "
                 "If it requires information or operations you do not have, leave those clips unchanged and explain."},
                {"role": "user", "content": json.dumps({"edit_request": brief, "available_clips": collected})}]
    tokens, attempts = {"fast": (600, 1), "professional": (1200, 2), "studio": (2200, 2)}[depth]
    for _ in range(attempts):
        raw = request_structured(None, messages, Proposal, timeout=35, max_tokens=tokens, role="editor-director")
        try:
            proposal = Proposal.model_validate_json(raw)
            updates = {}
            for item in proposal.trims:
                clip = editable.get(item.clip_id)
                if clip is None or item.clip_id in updates or not (
                    clip.source_in_ms <= item.source_in_ms < item.source_out_ms <= clip.source_out_ms
                ):
                    raise ValueError("Proposal uses unknown, duplicate or out-of-scope source timing")
                updates[clip.id] = item.model_dump(exclude={"clip_id"})
            doc = timeline.model_dump()
            for track in doc["tracks"]:
                for clip in track["clips"]:
                    clip.update(updates.get(clip["id"], {}))
            proposed = Timeline.model_validate(doc)
            proposed.check_assets(assets)
            return {"timeline": proposed.model_dump(), "summary": proposal.summary, "mode": "model",
                    "changed_clip_ids": list(updates), "model_input": "timing metadata"}
        except (ValidationError, ValueError):
            messages.append({"role": "user", "content": "The previous proposal violated the schema or source/track bounds. "
                             "Use only listed clip IDs, preserve captions, and stay inside supplied trim ranges."})
    raise ValueError("The model did not produce a validated, in-scope edit proposal")


def highlight_plan(timeline: Timeline, assets: dict, asset_id: str, report: dict) -> dict:
    highlights = report.get("highlights", [])[:48]
    if not highlights:
        raise ValueError("Analysis did not identify timed highlights. Try a manual range or another source.")
    if any(track.clips or track.cues for track in timeline.tracks):
        raise ValueError("Create a blank timeline for a highlight assembly. Your existing edit is saved in its project.")
    tracks = list(timeline.tracks)
    track = next((track for track in tracks if track.kind == "video" and not track.locked and not track.muted), None)
    if track is None:
        track = Track(id="h" + uuid4().hex, name="Highlights", kind="video")
        tracks.insert(0, track)
    clips, offset = [], 0
    for item in highlights:
        start, end = item["source_start_ms"], item["source_end_ms"]
        clip = Clip(id="h" + uuid4().hex, asset_id=asset_id, start_ms=offset, source_in_ms=start, source_out_ms=end)
        clips.append(clip)
        offset = clip.end_ms
    proposed = Timeline.model_validate({**timeline.model_dump(), "tracks": [
        {**value.model_dump(), "clips": [clip.model_dump() for clip in clips]} if value.id == track.id else value.model_dump()
        for value in tracks]})
    proposed.check_assets(assets)
    return {"timeline": proposed.model_dump(), "summary": f"Assembled {len(clips)} motion highlights from decoded frames.",
            "mode": "rules", "evidence": report, "changed_clip_ids": [clip.id for clip in clips]}

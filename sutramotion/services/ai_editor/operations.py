"""Typed edit transactions. The same validation applies to dry runs and saves."""
from __future__ import annotations

from fractions import Fraction
from typing import Annotated, Literal

from pydantic import Field

from sutramotion.services.ai_editor.timeline import (
    ID,
    Clip,
    Clock,
    Crop,
    Cue,
    Marker,
    Strict,
    Timeline,
    Track,
)


class Trim(Strict):
    op: Literal["trim"]
    clip_id: ID
    source_in_ms: Clock
    source_out_ms: Clock


class Move(Strict):
    op: Literal["move"]
    clip_id: ID
    start_ms: Clock
    track_id: ID | None = None


class Split(Strict):
    op: Literal["split"]
    clip_id: ID
    at_ms: Clock
    right_id: ID


class Remove(Strict):
    op: Literal["remove_clip"]
    clip_id: ID


class AddClip(Strict):
    op: Literal["add_clip"]
    track_id: ID
    clip: Clip


class AddTrack(Strict):
    op: Literal["add_track"]
    track: Track


class AddCue(Strict):
    op: Literal["add_caption"]
    track_id: ID
    cue: Cue


class AddMarker(Strict):
    op: Literal["add_marker"]
    marker: Marker


class Fit(Strict):
    op: Literal["crop"]
    clip_id: ID
    crop: Crop | None
    fit: Literal["contain", "cover"]


class Gain(Strict):
    op: Literal["set_gain"]
    clip_id: ID
    gain: float = Field(ge=0, le=4)


class Speed(Strict):
    op: Literal["set_speed"]
    clip_id: ID
    speed: float = Field(ge=.25, le=4)


Edit = Annotated[Trim | Move | Split | Remove | AddClip | AddTrack | AddCue | AddMarker | Fit | Gain | Speed,
                 Field(discriminator="op")]


def apply(timeline: Timeline, assets: dict[str, dict], edits: list[Edit]) -> Timeline:
    document = timeline.model_copy(deep=True)

    def track_by_id(track_id: str) -> Track:
        for track in document.tracks:
            if track.id == track_id:
                if track.locked:
                    raise ValueError(f"Unlock {track.name} before editing")
                return track
        raise ValueError("The selected track does not exist")

    def find_clip(clip_id: str) -> tuple[Track, Clip]:
        for track in document.tracks:
            for clip in track.clips:
                if clip.id == clip_id:
                    return track_by_id(track.id), clip
        raise ValueError("The selected clip does not exist")

    for edit in edits:
        if isinstance(edit, AddTrack):
            if any(track.id == edit.track.id for track in document.tracks):
                raise ValueError("The new track's ID is already used")
            document.tracks.append(edit.track.model_copy(deep=True))
        elif isinstance(edit, AddClip):
            track_by_id(edit.track_id).clips.append(edit.clip.model_copy())
        elif isinstance(edit, AddCue):
            track_by_id(edit.track_id).cues.append(edit.cue.model_copy())
        elif isinstance(edit, AddMarker):
            document.markers.append(edit.marker.model_copy())
        else:
            track, clip = find_clip(edit.clip_id)
            if isinstance(edit, Split):
                if not clip.start_ms < edit.at_ms < clip.end_ms:
                    raise ValueError("Split point must fall inside the clip")
                pivot = clip.source_in_ms + round((edit.at_ms - clip.start_ms) * Fraction(str(clip.speed)))
                if not clip.source_in_ms < pivot < clip.source_out_ms:
                    raise ValueError("Split does not map to two valid source ranges")
                left = clip.model_copy(update={"source_out_ms": pivot})
                right = clip.model_copy(update={"id": edit.right_id, "start_ms": left.end_ms, "source_in_ms": pivot})
                track.clips[track.clips.index(clip):track.clips.index(clip) + 1] = [left, right]
            elif isinstance(edit, Move):
                target = track_by_id(edit.track_id) if edit.track_id else track
                track.clips.remove(clip)
                target.clips.append(clip.model_copy(update={"start_ms": edit.start_ms}))
            elif isinstance(edit, Remove):
                track.clips.remove(clip)
            else:
                updated = clip.model_copy(update=edit.model_dump(exclude={"op", "clip_id"}))
                track.clips[track.clips.index(clip)] = updated
    result = Timeline.model_validate(document.model_dump())
    result.check_assets(assets)
    return result

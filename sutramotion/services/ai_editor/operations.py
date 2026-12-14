"""Typed edit transactions. The same validation applies to dry runs and saves."""
from __future__ import annotations

from fractions import Fraction
from math import ceil, floor
from typing import Annotated, Literal

from pydantic import Field

from sutramotion.services.ai_editor.timeline import (
    ID,
    Clip,
    Clock,
    ColorGrade,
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


class RippleTrim(Strict):
    op: Literal["ripple_trim"]
    clip_id: ID
    source_in_ms: Clock
    source_out_ms: Clock


class RippleDelete(Strict):
    op: Literal["ripple_delete"]
    clip_id: ID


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


class SpeedSection(Strict):
    source_out_ms: Clock
    speed: float = Field(ge=.25, le=4)


class SpeedSegments(Strict):
    op: Literal["speed_segments"]
    clip_id: ID
    sections: list[SpeedSection] = Field(min_length=2, max_length=8)


class Fades(Strict):
    op: Literal["set_fades"]
    clip_id: ID
    fade_in_ms: Clock
    fade_out_ms: Clock


class Grade(Strict):
    op: Literal["set_grade"]
    clip_id: ID
    grade: ColorGrade | None


Edit = Annotated[Trim | RippleTrim | RippleDelete | Move | Split | Remove | AddClip | AddTrack | AddCue | AddMarker | Fit | Gain | Speed | SpeedSegments | Fades | Grade,
                 Field(discriminator="op")]


def _fit_fades(clip: Clip) -> Clip:
    available = max(0, clip.duration_ms)
    total = clip.fade_in_ms + clip.fade_out_ms
    if total <= available:
        return clip
    first = round(Fraction(available * clip.fade_in_ms, total))
    return clip.model_copy(update={"fade_in_ms": first, "fade_out_ms": available - first})


def _occupied(document: Timeline) -> set[str]:
    identifiers = {item.id for track in document.tracks for item in [track, *track.clips, *track.cues]}
    identifiers.update(marker.id for marker in document.markers)
    return identifiers


def _new_clip_id(occupied: set[str], original: str, tag: str) -> str:
    for number in range(1, len(occupied) + 2):
        suffix = f"-{tag}{number}"
        candidate = original[:64 - len(suffix)] + suffix
        if candidate not in occupied:
            occupied.add(candidate)
            return candidate
    raise ValueError("Could not assign a unique ID to a split clip")


def _retime(document: Timeline, clip: Clip, sections: list[SpeedSection]) -> list[Clip]:
    if sections[-1].source_out_ms != clip.source_out_ms:
        raise ValueError("Speed sections must cover the exact selected source range")
    identifiers = _occupied(document)
    timeline_ms, source_ms = clip.start_ms, clip.source_in_ms
    parts = []
    for index, section in enumerate(sections):
        if section.source_out_ms <= source_ms:
            raise ValueError("Speed section boundaries must increase")
        part = clip.model_copy(update={"id": _new_clip_id(identifiers, clip.id, "s") if index else clip.id,
                                      "start_ms": timeline_ms, "source_in_ms": source_ms,
                                      "source_out_ms": section.source_out_ms, "speed": section.speed,
                                      "fade_in_ms": 0 if index else clip.fade_in_ms,
                                      "fade_out_ms": clip.fade_out_ms if index == len(sections) - 1 else 0})
        parts.append(_fit_fades(part))
        timeline_ms, source_ms = part.end_ms, part.source_out_ms
    return parts


def _cut_range(document: Timeline, start: int, end: int, *, anchor_id: str, new_clip: Clip | None = None) -> None:
    """Remove an interval from every track and preserve the media on either side."""
    if start >= end:
        return
    duration = end - start
    identifiers = _occupied(document)

    def shift(time_ms: int) -> int:
        return time_ms - min(duration, max(0, time_ms - start))

    def source_at(clip: Clip, time_ms: int, *, right: bool) -> int:
        position = (time_ms - clip.start_ms) * Fraction(str(clip.speed))
        offset = ceil(position) if right else floor(position)
        return min(clip.source_out_ms, max(clip.source_in_ms, clip.source_in_ms + offset))

    for track in document.tracks:
        if track.locked and any(item.end_ms > start for item in [*track.clips, *track.cues]):
            raise ValueError(f"Unlock {track.name} before rippling affected items")
        clips = []
        for clip in track.clips:
            if clip.id == anchor_id:
                if new_clip is not None:
                    clips.append(new_clip)
                continue
            if clip.end_ms <= start or clip.start_ms >= end:
                clips.append(clip.model_copy(update={"start_ms": shift(clip.start_ms)}))
                continue
            left_out = source_at(clip, start, right=False)
            right_in = source_at(clip, end, right=True)
            # Snap surviving fragments to the same source-to-output rounding used by Clip.
            if clip.start_ms < start and left_out > clip.source_in_ms:
                clips.append(_fit_fades(clip.model_copy(update={"source_out_ms": left_out, "fade_out_ms": 0})))
            if clip.end_ms > end and right_in < clip.source_out_ms:
                preserved_left = bool(clips and clips[-1].id == clip.id)
                begin = max(shift(max(end, clip.start_ms)), clips[-1].end_ms if preserved_left else 0)
                right = clip.model_copy(update={"id": _new_clip_id(identifiers, clip.id, "r") if preserved_left else clip.id,
                                                "source_in_ms": right_in, "start_ms": begin, "fade_in_ms": 0})
                clips.append(_fit_fades(right))
        track.clips = clips
        track.cues = [cue.model_copy(update={"start_ms": shift(cue.start_ms), "end_ms": shift(cue.end_ms)})
                      for cue in track.cues if shift(cue.start_ms) < shift(cue.end_ms)]
    document.markers = [marker.model_copy(update={"time_ms": shift(marker.time_ms)}) for marker in document.markers]


def _ripple_trim(document: Timeline, clip: Clip, edit: RippleTrim) -> None:
    if not clip.source_in_ms <= edit.source_in_ms < edit.source_out_ms <= clip.source_out_ms:
        raise ValueError("Ripple trim must shorten the existing source range")
    if (edit.source_in_ms, edit.source_out_ms) == (clip.source_in_ms, clip.source_out_ms):
        return
    speed = Fraction(str(clip.speed))
    retained = _fit_fades(clip.model_copy(update={"source_in_ms": edit.source_in_ms, "source_out_ms": edit.source_out_ms}))
    if retained.duration_ms <= 0:
        raise ValueError("Ripple trim must leave a visible clip")
    removed = clip.duration_ms - retained.duration_ms
    head = min(removed, round(Fraction(edit.source_in_ms - clip.source_in_ms) / speed))
    tail = removed - head
    if tail > 0:
        intermediate = retained.model_copy(update={"start_ms": clip.start_ms + head})
        _cut_range(document, clip.end_ms - tail, clip.end_ms, anchor_id=clip.id, new_clip=intermediate)
    if head > 0:
        _cut_range(document, clip.start_ms, clip.start_ms + head, anchor_id=clip.id, new_clip=retained)
    if removed == 0:
        for track in document.tracks:
            if clip in track.clips:
                track.clips[track.clips.index(clip)] = retained
                break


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
                left = _fit_fades(clip.model_copy(update={"source_out_ms": pivot, "fade_out_ms": 0}))
                right = _fit_fades(clip.model_copy(update={"id": edit.right_id, "start_ms": left.end_ms,
                                                         "source_in_ms": pivot, "fade_in_ms": 0}))
                track.clips[track.clips.index(clip):track.clips.index(clip) + 1] = [left, right]
            elif isinstance(edit, Move):
                target = track_by_id(edit.track_id) if edit.track_id else track
                track.clips.remove(clip)
                target.clips.append(clip.model_copy(update={"start_ms": edit.start_ms,
                                                           "hud_cleanup": clip.hud_cleanup if target.kind == "video" else None}))
            elif isinstance(edit, Remove):
                track.clips.remove(clip)
            elif isinstance(edit, RippleTrim):
                _ripple_trim(document, clip, edit)
            elif isinstance(edit, RippleDelete):
                _cut_range(document, clip.start_ms, clip.end_ms, anchor_id=clip.id)
            elif isinstance(edit, SpeedSegments):
                index = track.clips.index(clip)
                track.clips[index:index + 1] = _retime(document, clip, edit.sections)
            else:
                fields = {name: getattr(edit, name) for name in type(edit).model_fields if name not in {"op", "clip_id"}}
                updated = clip.model_copy(update=fields)
                if isinstance(edit, (Trim, Speed)):
                    updated = _fit_fades(updated)
                track.clips[track.clips.index(clip)] = updated
    if document.composition is not None:
        picture_ids = {item.id for track in document.tracks if track.kind in {"video", "caption"}
                       for item in [*track.clips, *track.cues]}
        transforms = document.composition["transforms"]
        document.composition["transforms"] = {key: value for key, value in transforms.items() if key in picture_ids}
        retained = picture_ids | {item["id"] for overlay in document.composition["overlays"]
                                 for item in [overlay, *overlay.get("children", [])]}
        if "objects" in document.composition:
            document.composition["objects"] = {key: value for key, value in document.composition["objects"].items()
                                               if key in retained}
        if document.composition.get("motion"):
            from sutramotion.services.ai_editor.motion import prune_deleted

            prune_deleted(document.composition["motion"], retained | {item.id for track in document.tracks for item in track.clips})
    result = Timeline.model_validate(document.model_dump())
    result.check_assets(assets)
    return result

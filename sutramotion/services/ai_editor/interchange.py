"""Restricted OpenTimelineIO cut interchange and portable original-media packages."""

from __future__ import annotations

import hashlib
import json
import re
from fractions import Fraction
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal
from uuid import uuid4
from zipfile import ZIP_STORED, ZipFile

from sutramotion.jobs.cancellation import checkpoint
from sutramotion.services.ai_editor import media
from sutramotion.services.ai_editor.timeline import (
    MAX_TIME_MS,
    Clip,
    Profile,
    Timeline,
    Track,
)

_MAX_DOCUMENT = 4 * 1024 * 1024
_DEFAULT_MEDIA = "DEFAULT_MEDIA"
_PORTABLE_SEGMENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_. -]{0,159}\Z")
_WINDOWS_RESERVED = re.compile(r"(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?\Z", re.IGNORECASE)


def _time(milliseconds: int, fps: int) -> dict:
    return {"OTIO_SCHEMA": "RationalTime.1", "rate": fps, "value": milliseconds * fps / 1000}


def _range(start_ms: int, duration_ms: int, fps: int) -> dict:
    return {"OTIO_SCHEMA": "TimeRange.1", "start_time": _time(start_ms, fps),
            "duration": _time(duration_ms, fps)}


def _item(schema: str, name: str, *, source_range: dict | None = None,
          enabled: bool = True, data: dict | None = None) -> dict:
    return {"OTIO_SCHEMA": schema, "name": name, "source_range": source_range, "enabled": enabled,
            "metadata": {"sutramotion": data} if data is not None else {}, "effects": [], "markers": []}


def _clip(clip: Clip, asset: dict, target: str, fps: int, *, derived: bool = False) -> dict:
    data = clip.model_dump(exclude={"start_ms", "source_in_ms", "source_out_ms", "asset_id"})
    data["original_source_duration_ms"] = clip.source_out_ms - clip.source_in_ms
    if derived:
        data.pop("id")
        data.pop("grade")
        data.pop("hud_cleanup", None)
    name = asset.get("name", clip.asset_id)
    item = _item("Clip.2", name, source_range=_range(clip.source_in_ms, clip.duration_ms, fps), data=data)
    item["active_media_reference_key"] = _DEFAULT_MEDIA
    item["media_references"] = {_DEFAULT_MEDIA: {
        "OTIO_SCHEMA": "ExternalReference.1", "name": name, "target_url": target, "metadata": {},
        "available_range": (
            _range(0, asset["duration_ms"], fps) if asset["kind"] != "image" else None
        ),
    }}
    if clip.speed != 1:
        item["effects"].append({
            "OTIO_SCHEMA": "LinearTimeWarp.1", "name": "Constant speed", "effect_name": "LinearTimeWarp",
            "enabled": True, "metadata": {}, "time_scalar": clip.speed,
        })
    return item


def _track(track: Track, assets: dict[str, dict], references: dict[str, str], fps: int,
           enabled: bool, *, derived: bool = False) -> dict:
    if derived:
        name = f"{track.name} source audio"
        data = {"source_audio_of": track.id}
        clips = [clip for clip in track.clips if assets[clip.asset_id]["has_audio"] and clip.gain > 0]
    else:
        name = track.name
        data = track.model_dump(exclude={"clips", "cues", "kind", "name"})
        data["original_enabled"] = enabled
        clips = track.clips
    result = _item("Track.1", name, enabled=enabled, data=data)
    result["kind"] = "Audio" if derived else track.kind.title()
    children = result["children"] = []
    cursor = 0
    for clip in clips:
        if clip.start_ms > cursor:
            children.append(_item("Gap.1", "", source_range=_range(0, clip.start_ms - cursor, fps)))
        children.append(_clip(clip, assets[clip.asset_id], references[clip.asset_id], fps, derived=derived))
        cursor = clip.end_ms
    return result


def _otio(timeline: Timeline, assets: dict[str, dict], references: dict[str, str], name: str) -> dict:
    fps = timeline.profile.fps
    stack = _item("Stack.1", "tracks")
    stack["children"] = []
    active = {track.id for track in timeline.active_tracks()}
    for track in timeline.tracks:
        if track.kind == "caption":
            continue
        stack["children"].append(_track(track, assets, references, fps, track.id in active))
        if track.kind == "video" and any(assets[clip.asset_id]["has_audio"] and clip.gain > 0 for clip in track.clips):
            stack["children"].append(_track(track, assets, references, fps, track.id in active, derived=True))
    stack["markers"] = [
        {"OTIO_SCHEMA": "Marker.2", "name": marker.label, "color": "GREEN", "comment": "",
         "marked_range": _range(marker.time_ms, 0, fps), "metadata": {"sutramotion": {"id": marker.id}}}
        for marker in timeline.markers
    ]
    caption_tracks = [track.model_dump() for track in timeline.tracks if track.kind == "caption"]
    return {"OTIO_SCHEMA": "Timeline.1", "name": name, "global_start_time": _time(0, fps), "tracks": stack,
            "metadata": {"sutramotion": {
                "schema_version": 1, "profile": timeline.profile.model_dump(), "captions": caption_tracks,
                "track_order": [track.id for track in timeline.tracks],
            }}}


def _subtitle_text(track: Track, *, vtt: bool = False) -> str:
    def stamp(value: int) -> str:
        seconds, milliseconds = divmod(value, 1000)
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        separator = "." if vtt else ","
        return f"{hours:02}:{minutes:02}:{seconds:02}{separator}{milliseconds:03}"

    text = "\n\n".join(
        f"{index}\n{stamp(cue.start_ms)} --> {stamp(cue.end_ms)}\n{' '.join(cue.text.split())}"
        for index, cue in enumerate(track.cues, 1)
    )
    return ("WEBVTT\n\n" if vtt else "") + text + "\n"


def _loss_report(timeline: Timeline) -> list[dict]:
    issues = [{
        "feature": "output_profile", "detail": "External editors may derive the project profile from the first video."
    }]
    for track in timeline.tracks:
        if track.kind == "caption" and track.cues:
            issues.append({"item_id": track.id, "feature": "captions", "detail": "Import the SRT or VTT sidecar separately."})
        if track.muted or track.solo or track.locked:
            issues.append({"item_id": track.id, "feature": "track_controls", "detail": "Track visibility is written as OTIO enabled. Lock and solo semantics are application-specific."})
        for clip in track.clips:
            if (clip.crop or clip.fit != "contain" or clip.opacity != 1 or clip.gain != 1 or clip.audio_stream
                    or clip.fade_in_ms or clip.fade_out_ms or clip.grade):
                issues.append({"item_id": clip.id, "feature": "clip_effects", "detail": "Crop, fit, opacity, fades, color adjustments, gain and stream selection use SutraMotion metadata. Apply them manually or use the rendered MP4."})
            if clip.hud_cleanup:
                issues.append({"item_id": clip.id, "feature": "hud_cleanup",
                               "detail": "FPV HUD cleanup uses SutraMotion metadata. Use the rendered MP4 to keep the effect."})
            if clip.speed != 1:
                issues.append({"item_id": clip.id, "feature": "speed", "detail": "Constant speed uses OTIO LinearTimeWarp. Verify support in the receiving editor."})
    return issues


def export_package(
    timeline: Timeline, assets: dict[str, dict], paths: dict[str, Path], output: Path,
    *, name: str = "SutraMotion edit", max_bytes: int = 16 * 1024**3,
) -> dict:
    """Write a ZIP of editable cuts, checksummed relative originals, and caption sidecars."""
    timeline.check_assets(assets)
    used = sorted({clip.asset_id for track in timeline.tracks for clip in track.clips})
    if not used:
        raise ValueError("Add media clips before exporting an editable project")
    references = {identifier: f"media/{identifier}{paths[identifier].suffix.lower()}" for identifier in used}
    sources = []
    for identifier in used:
        source = paths[identifier]
        if source.suffix.lower() not in media.FORMATS or source.is_symlink() or not source.is_file():
            raise ValueError("A portable original is missing or has an unsupported media type")
        sources.append((identifier, source.stat().st_size))
    total = sum(size for _, size in sources)
    if total > max_bytes:
        raise ValueError("Editable project media exceeds the portable package quota")
    otio = _otio(timeline, assets, references, name)
    losses = _loss_report(timeline)
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(prefix=".interchange-", dir=output.parent, delete=False) as temporary:
        staging = Path(temporary.name)
    try:
        with ZipFile(staging, "w", compression=ZIP_STORED, allowZip64=True) as package:
            package.writestr("timeline.otio", json.dumps(otio, ensure_ascii=False, allow_nan=False, indent=2))
            originals = []
            for identifier, size in sources:
                reference = references[identifier]
                asset = assets[identifier]
                digest = hashlib.sha256()
                copied = 0
                with paths[identifier].open("rb") as stream, package.open(reference, "w", force_zip64=True) as member:
                    while chunk := stream.read(1024 * 1024):
                        checkpoint()
                        copied += len(chunk)
                        if copied > size:
                            raise ValueError("Portable source changed while copying")
                        digest.update(chunk)
                        member.write(chunk)
                checksum = digest.hexdigest()
                if copied != size or (asset.get("sha256") and checksum != asset["sha256"]):
                    raise ValueError("Portable source changed since ingestion")
                originals.append({"asset_id": identifier, "path": reference, "bytes": copied, "sha256": checksum,
                                  "license": asset.get("license"), "name": asset.get("name")})
            for track in timeline.tracks:
                if track.kind == "caption" and track.cues:
                    package.writestr(f"captions/{track.id}.srt", _subtitle_text(track))
                    package.writestr(f"captions/{track.id}.vtt", _subtitle_text(track, vtt=True))
            manifest = {"format_version": 1, "timeline": "timeline.otio", "media": originals,
                        "portability_notes": losses, "profile": timeline.profile.model_dump()}
            package.writestr("sutramotion-manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        digest = media.sha256(staging)
        checkpoint()
        staging.replace(output)
    finally:
        staging.unlink(missing_ok=True)
    return {"asset_count": len(used), "original_bytes": total, "bytes": output.stat().st_size,
            "sha256": digest, "portability_notes": losses}


def _schema(value, *expected: str) -> dict:
    if not isinstance(value, dict) or value.get("OTIO_SCHEMA") not in expected:
        raise ValueError(f"Unsupported OTIO schema. Expected {', '.join(expected)}")
    return value


def _data(value: dict) -> dict:
    metadata = value.get("metadata", {})
    data = metadata.get("sutramotion", {}) if isinstance(metadata, dict) else {}
    return data if isinstance(data, dict) else {}


def _array(value, maximum: int) -> list:
    if not isinstance(value, list) or len(value) > maximum:
        raise ValueError("OTIO exceeds the supported track or item count")
    return value


def _ms(value) -> int:
    time = _schema(value, "RationalTime.1")
    try:
        amount, rate = time["value"], time["rate"]
        if type(amount) not in {float, int} or type(rate) not in {float, int} or not 0 < rate <= 1_000_000:
            raise ValueError
        milliseconds = round(Fraction(str(amount)) * 1000 / Fraction(str(rate)))
        if not 0 <= milliseconds <= MAX_TIME_MS:
            raise ValueError
        return milliseconds
    except (KeyError, ValueError, ZeroDivisionError) as exc:
        raise ValueError("Invalid or unsupported OTIO time") from exc


def _times(value) -> tuple[int, int]:
    span = _schema(value, "TimeRange.1")
    return _ms(span.get("start_time")), _ms(span.get("duration"))


def _validated_reference(target) -> str:
    if not isinstance(target, str) or not 0 < len(target) <= 500:
        raise ValueError("OTIO media references require short relative paths")
    parts = target.split("/")
    if any(not _PORTABLE_SEGMENT.fullmatch(part) or _WINDOWS_RESERVED.fullmatch(part)
           or part.endswith((".", " ")) for part in parts):
        raise ValueError("OTIO media references require portable relative paths")
    return target


def _reference(item: dict) -> dict:
    if item["OTIO_SCHEMA"] == "Clip.1":
        reference = item.get("media_reference")
    else:
        choices = item.get("media_references")
        if not isinstance(choices, dict) or len(choices) != 1:
            raise ValueError("OTIO import supports one media reference per clip")
        key = item.get("active_media_reference_key", _DEFAULT_MEDIA)
        reference = choices.get(key) if isinstance(key, str) else None
    return _schema(reference, "ExternalReference.1")


def _id(data: dict) -> str:
    return data["id"] if "id" in data else uuid4().hex


def _import_track(raw: dict, kind: Literal["video", "audio"], media_map: dict[str, str],
                  *, native: bool, warnings: list[dict]) -> Track:
    data = _data(raw)
    effective = raw.get("enabled", True)
    if effective is not True and effective is not False:
        raise ValueError("OTIO track enable state must be boolean")
    if raw.get("source_range") or raw.get("effects") or raw.get("markers"):
        raise ValueError("OTIO track ranges, effects and track-local markers require conversion before import")
    same_state = native and data.get("original_enabled") is effective
    clips = []
    cursor = 0
    for child in _array(raw.get("children"), 192):
        item = _schema(child, "Clip.1", "Clip.2", "Gap.1")
        if item.get("markers") or item.get("enabled", True) is not True:
            raise ValueError("OTIO clips with local markers or disabled items require conversion before import")
        effect_list = _array(item.get("effects", []), 1)
        if item["OTIO_SCHEMA"] == "Gap.1":
            if effect_list:
                raise ValueError("OTIO gap effects require conversion before import")
            _, duration_ms = _times(item.get("source_range"))
            cursor += duration_ms
            continue
        reference = _reference(item)
        target = _validated_reference(reference.get("target_url"))
        asset_id = media_map.get(target)
        if asset_id is None:
            raise ValueError("Every OTIO media reference must be mapped to a project asset")
        source_ms, duration_ms = _times(item.get("source_range") or reference.get("available_range"))
        speed = 1.0
        if effect_list:
            effect = _schema(effect_list[0], "LinearTimeWarp.1")
            speed = effect.get("time_scalar") if effect.get("enabled", True) is True else 1.0
            if type(speed) not in {float, int} or not .25 <= speed <= 4:
                raise ValueError("OTIO constant speed lies outside the editor limits")
        clip_data = _data(item) if native else {}
        source_duration = round(duration_ms * speed)
        original = clip_data.get("original_source_duration_ms")
        if type(original) is int and round(Fraction(original) / Fraction(str(speed))) == duration_ms:
            source_duration = original
        controls = {field: clip_data[field] for field in ("gain", "fit", "opacity", "crop", "audio_stream",
                                                         "fade_in_ms", "fade_out_ms", "grade", "hud_cleanup")
                    if field in clip_data}
        if not native and kind == "video":
            controls["gain"] = 0
        clip = Clip(id=_id(clip_data), asset_id=asset_id, start_ms=cursor, source_in_ms=source_ms,
                    source_out_ms=source_ms + source_duration, speed=speed, **controls)
        if clip.duration_ms != duration_ms:
            raise ValueError("OTIO speed and source timing cannot be represented at millisecond precision")
        clips.append(clip)
        cursor += duration_ms
        if len(clips) > 96:
            raise ValueError("Too many OTIO clips")
    if kind == "video" and not native and clips:
        warnings.append({"feature": "audio_routing", "detail": "Video tracks import their pictures. Map audio clips on an OTIO Audio track to retain audio."})
    return Track(id=_id(data if native else {}), name=raw.get("name") or kind.title(), kind=kind, clips=clips,
                 muted=data.get("muted", False) if same_state else not effective,
                 solo=data.get("solo", False) if same_state else False, locked=data.get("locked", False) if native else False)


def import_otio(
    document: bytes | str, assets: dict[str, dict], media_map: dict[str, str], *, profile: Profile | None = None,
) -> tuple[Timeline, list[dict]]:
    """Read trusted shapes from OTIO JSON and map references without reading media or running adapters."""
    if len(document.encode("utf-8") if isinstance(document, str) else document) > _MAX_DOCUMENT:
        raise ValueError("OTIO document exceeds 4 MiB")
    try:
        raw = json.loads(document)
    except (ValueError, RecursionError) as exc:
        raise ValueError("OTIO import requires bounded, valid JSON") from exc
    root = _schema(raw, "Timeline.1")
    data = _data(root)
    native = type(data.get("schema_version")) is int and data["schema_version"] == 1
    chosen_profile = profile or (Profile.model_validate(data["profile"]) if native and "profile" in data else Profile())
    stack = _schema(root.get("tracks"), "Stack.1")
    if stack.get("source_range") or stack.get("effects") or stack.get("enabled", True) is not True:
        raise ValueError("OTIO stack trims, stack effects and disabled stacks require conversion before import")
    tracks = []
    warnings: list[dict] = []
    if root.get("global_start_time") is not None and _ms(root["global_start_time"]) != 0:
        warnings.append({"feature": "start_timecode", "detail": "Imported cuts relative to the timeline start."})
    derived = []
    for value in _array(stack.get("children"), 32):
        checkpoint()
        raw_track = _schema(value, "Track.1")
        kind_value = raw_track.get("kind")
        if kind_value not in ("Video", "Audio"):
            raise ValueError("OTIO import supports flat video and audio tracks")
        kind: Literal["video", "audio"] = "video" if kind_value == "Video" else "audio"
        track = _import_track(raw_track, kind, media_map, native=native, warnings=warnings)
        parent_id = _data(raw_track).get("source_audio_of") if native and kind == "audio" else None
        if isinstance(parent_id, str):
            derived.append((parent_id, track))
        else:
            tracks.append(track)
    for parent_id, overlay in derived:
        parent = next((item for item in tracks if item.kind == "video" and item.id == parent_id), None)
        if parent is None:
            raise ValueError("An OTIO source audio track has lost its associated video track")
        inherited = [clip.model_dump(exclude={"id", "grade"}) for clip in parent.clips
                     if assets.get(clip.asset_id, {}).get("has_audio") and clip.gain > 0]
        received = [clip.model_dump(exclude={"id", "grade"}) for clip in overlay.clips]
        active = not parent.muted and (parent.solo or not any(
            item.kind == parent.kind and item.solo and not item.muted for item in tracks
        ))
        if inherited != received or overlay.muted != (not active):
            raise ValueError("An OTIO source audio track was edited independently. Separate source audio from its video clip before importing these changes.")
    if native:
        captions = [Track.model_validate(caption) for caption in _array(data.get("captions", []), 16)]
        if any(caption.kind != "caption" for caption in captions):
            raise ValueError("SutraMotion caption metadata requires caption tracks")
        order = _array(data.get("track_order", []), 16)
        # Keep OTIO's display order for edited media tracks. Reinsert caption tracks from metadata.
        for caption in captions:
            tracks.insert(order.index(caption.id) if caption.id in order else len(tracks), caption)
    markers = []
    for value in _array(stack.get("markers", []), 200):
        marker = _schema(value, "Marker.2", "Marker.3")
        position, span = _times(marker.get("marked_range"))
        if span:
            warnings.append({"feature": "marker_range", "detail": "Imported the start of a ranged OTIO marker."})
        markers.append({"id": _id(_data(marker) if native else {}), "time_ms": position,
                        "label": marker.get("name") or "Marker"})
    timeline = Timeline.model_validate({"profile": chosen_profile, "tracks": tracks, "markers": markers})
    timeline.check_assets(assets)
    return timeline, warnings

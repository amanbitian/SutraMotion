"""Optional MLT support for static cuts on the canonical timeline."""

from __future__ import annotations

import math
import re
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import Element, SubElement, indent, tostring

from sutramotion.jobs.cancellation import checkpoint, run_process
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.media.probe import probe
from sutramotion.services.ai_editor import media
from sutramotion.services.ai_editor.timeline import Timeline, Track

_RESOURCE = re.compile(r"(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.[A-Za-z0-9]{1,5}\Z")


def probe_mlt() -> dict:
    """Report the installed MLT reader/writer services without running a timeline."""
    executable = shutil.which("melt") or shutil.which("melt-7")
    if executable is None:
        return {"available": False, "reason": "Install the optional melt executable on PATH"}
    diagnostics: dict = {"available": False, "executable": executable}
    try:
        result = run_process([executable, "-version"], timeout=8)
        diagnostics["version"] = (result.stdout or result.stderr).strip()[:300]
        for kind, required in ("producer", "avformat"), ("consumer", "avformat"), ("transition", "mix"):
            result = run_process([executable, "-query", f"{kind}s"], timeout=8)
            if result.returncode or not re.search(rf"(?m)^\s*-\s+{required}\s*$", result.stdout):
                diagnostics["reason"] = f"MLT does not expose {kind} {required}"
                return diagnostics
        diagnostics["available"] = True
    except (OSError, subprocess.TimeoutExpired):
        diagnostics["reason"] = "The melt capability query could not complete"
    return diagnostics


def _tracks(timeline: Timeline, assets: dict[str, dict]) -> list[Track]:
    timeline.check_assets(assets)
    tracks = [track for track in timeline.active_tracks() if track.clips]
    if not any(track.kind == "video" for track in tracks):
        raise ValueError("MLT requires an active video track. Select FFmpeg for audio-only edits.")
    if any(track.kind == "caption" and track.cues for track in timeline.active_tracks()):
        raise ValueError("The MLT backend handles static cuts. Select FFmpeg for caption rendering.")
    fps = timeline.profile.fps
    for track in tracks:
        for clip in track.clips:
            asset = assets[clip.asset_id]
            if (clip.speed != 1 or clip.crop or clip.fit != "contain" or clip.opacity != 1 or clip.gain != 1
                    or clip.fade_in_ms or clip.fade_out_ms or clip.grade or clip.hud_cleanup
                    or clip.audio_stream or asset["kind"] == "image" or asset.get("rotation")
                    or asset.get("color_transfer") in {"smpte2084", "arib-std-b67"}):
                raise ValueError(f"Clip {clip.id} requires FFmpeg for its asset layout or effects")
            if any(value * fps % 1000 for value in (clip.start_ms, clip.end_ms, clip.source_in_ms)):
                raise ValueError(f"Clip {clip.id} requires FFmpeg for subframe cut boundaries")
    return tracks


def _property(parent: Element, name: str, value: str | int) -> None:
    SubElement(parent, "property", {"name": name}).text = str(value)


def build_xml(timeline: Timeline, assets: dict[str, dict], relative_refs: dict[str, str]) -> bytes:
    """Compile a restricted, editable MLT document with local relative media references."""
    tracks = _tracks(timeline, assets)
    profile = timeline.profile
    total_frames = timeline.duration_ms * profile.fps // 1000
    display_aspect = Fraction(profile.width, profile.height)
    document = Element("mlt", {"producer": "sequence", "LC_NUMERIC": "C"})
    SubElement(document, "profile", {
        "width": str(profile.width), "height": str(profile.height), "progressive": "1", "colorspace": "709",
        "sample_aspect_num": "1", "sample_aspect_den": "1", "display_aspect_num": str(display_aspect.numerator),
        "display_aspect_den": str(display_aspect.denominator), "frame_rate_num": str(profile.fps), "frame_rate_den": "1",
    })
    black = SubElement(document, "producer", {"id": "background", "in": "0", "out": str(total_frames - 1)})
    _property(black, "resource", "black")
    _property(black, "mlt_service", "color")
    _property(black, "length", total_frames)
    used = sorted({clip.asset_id for track in tracks for clip in track.clips})
    producer_ids = {}
    for index, identifier in enumerate(used):
        reference = relative_refs.get(identifier, "")
        if not _RESOURCE.fullmatch(reference) or Path(reference).suffix.lower() not in media.FORMATS:
            raise ValueError("MLT references must be portable relative local media paths")
        producer_id = producer_ids[identifier] = f"asset{index}"
        producer = SubElement(document, "producer", {"id": producer_id})
        _property(producer, "resource", reference)
        _property(producer, "mlt_service", "avformat")

    background = SubElement(document, "playlist", {"id": "background-playlist"})
    SubElement(background, "entry", {"producer": "background", "in": "0", "out": str(total_frames - 1)})
    for index, track in enumerate(tracks, start=1):
        playlist = SubElement(document, "playlist", {"id": f"track{index}"})
        cursor = 0
        for clip in track.clips:
            start = clip.start_ms * profile.fps // 1000
            count = clip.end_ms * profile.fps // 1000 - start
            if start > cursor:
                SubElement(playlist, "blank", {"length": str(start - cursor)})
            source_start = clip.source_in_ms * profile.fps // 1000
            SubElement(playlist, "entry", {"producer": producer_ids[clip.asset_id],
                                           "in": str(source_start), "out": str(source_start + count - 1)})
            cursor = start + count

    tractor = SubElement(document, "tractor", {"id": "sequence", "in": "0", "out": str(total_frames - 1)})
    multitrack = SubElement(tractor, "multitrack")
    SubElement(multitrack, "track", {"producer": "background-playlist"})
    for index, track in enumerate(tracks, start=1):
        properties = {"producer": f"track{index}"}
        if track.kind == "audio":
            properties["hide"] = "video"
        SubElement(multitrack, "track", properties)
        if any(assets[clip.asset_id]["has_audio"] for clip in track.clips):
            mix = SubElement(tractor, "transition", {"in": "0", "out": str(total_frames - 1)})
            for name, value in (("mlt_service", "mix"), ("a_track", 0), ("b_track", index),
                                ("always_active", 1), ("accepts_blanks", 1), ("sum", 1)):
                _property(mix, name, value)
    indent(document)
    return tostring(document, encoding="utf-8", xml_declaration=True)


def render_mlt(
    timeline: Timeline, assets: dict[str, dict], sources: dict[str, Path], output: Path,
    *, timeout: float = 600, staging_bytes: int = 16 * 1024**3,
) -> dict:
    """Explicitly render static cuts in a bounded private directory; deliver only verified MP4s."""
    tracks = _tracks(timeline, assets)
    if output.suffix.lower() != ".mp4" or not 1 <= timeout <= 3600:
        raise ValueError("MLT requires an MP4 output and a render timeout of 1 to 3600 seconds")
    capability = probe_mlt()
    if not capability["available"]:
        raise RuntimeError(f"{capability['reason']}. Select FFmpeg for rendering.")
    used = sorted({clip.asset_id for track in tracks for clip in track.clips})
    references = {identifier: f"source-{index}.mkv" for index, identifier in enumerate(used)}
    graph = build_xml(timeline, assets, references)
    output.parent.mkdir(parents=True, exist_ok=True)
    remaining = staging_bytes
    with TemporaryDirectory(prefix=".mlt-", dir=output.parent) as temporary:
        work = Path(temporary)
        for identifier in used:
            source = sources[identifier]
            normalized = work / references[identifier]
            # Force the reviewed demuxer before MLT sees the media. Strip attachments, data and subtitles.
            if source.stat().st_size > remaining or remaining < 1024 * 1024:
                raise ValueError("Source media exceeds the MLT staging quota. Select FFmpeg for rendering.")
            run_ffmpeg([
                "-nostdin", "-xerror", "-loglevel", "error", *media.safe_input(source), "-i", str(source),
                "-map", "0:V:0?", "-map", "0:a:0?", "-c", "copy", "-map_metadata", "-1", "-map_chapters", "-1",
                "-fs", str(remaining), "-f", "matroska", str(normalized),
            ], timeout=min(timeout, 120))
            normalized_info = media.inspect(normalized)
            source_duration = assets[identifier]["duration_ms"]
            if abs(normalized_info["duration_ms"] - source_duration) > 100:
                raise ValueError("MLT staging changed source timing. Select FFmpeg for rendering.")
            remaining -= normalized.stat().st_size
        graph_path = work / "timeline.mlt"
        graph_path.write_bytes(graph)
        stage = work / "render.mp4"
        audio = any(assets[clip.asset_id]["has_audio"] for track in tracks for clip in track.clips)
        if remaining < 1024 * 1024:
            raise ValueError("MLT staging left insufficient space for output")
        try:
            result = run_process([
                capability["executable"], str(graph_path), "-consumer", f"avformat:{stage}", "real_time=-1",
                "vcodec=libx264", "acodec=aac", "pix_fmt=yuv420p", "threads=2", f"fs={remaining}",
                f"an={int(not audio)}", "-silent",
            ], cwd=work, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("MLT render exceeded the time limit. Select FFmpeg for rendering.") from exc
        if result.returncode or not stage.exists() or stage.stat().st_size > remaining:
            raise RuntimeError("MLT could not render the verified graph within quota. Select FFmpeg for rendering.")
        inspected = probe(stage, input_options=media.safe_input(stage), timeout=20)
        streams = inspected.get("streams", [])
        video = next((stream for stream in streams if stream.get("codec_type") == "video"), {})
        duration = media.stream_duration(video, inspected.get("format", {}).get("duration", ""))
        if (not video or not math.isclose(duration, timeline.duration_ms, abs_tol=1000 / timeline.profile.fps + 1)
                or video.get("width") != timeline.profile.width or video.get("height") != timeline.profile.height
                or Fraction(video.get("avg_frame_rate", "0/1")) != timeline.profile.fps
                or any(stream.get("codec_type") == "audio" for stream in streams) != audio):
            raise RuntimeError("MLT output failed timeline duration, resolution, frame rate or stream checks")
        run_ffmpeg([
            "-nostdin", "-xerror", "-loglevel", "error", *media.safe_input(stage), "-i", str(stage),
            "-map", "0:v:0", "-map", "0:a:0?", "-f", "null", "-",
        ], timeout=min(timeout, 120))
        digest = media.sha256(stage)
        checkpoint()
        stage.replace(output)
    return {"backend": "mlt", "duration_ms": duration, "bytes": output.stat().st_size, "sha256": digest,
            "has_audio": audio, "version": capability["version"]}

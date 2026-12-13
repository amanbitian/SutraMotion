"""Local translation-only stabilization with the optional FFmpeg vid.stab filters."""

from __future__ import annotations

import re
from collections.abc import Callable
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from shutil import disk_usage
from tempfile import TemporaryDirectory
from typing import Literal

from sutramotion.jobs.cancellation import checkpoint
from sutramotion.media.ffmpeg import _binary, run_ffmpeg
from sutramotion.media.probe import probe
from sutramotion.services.ai_editor.media import inspect, safe_input, sha256

Strength = Literal["light", "medium", "strong"]
MAX_DURATION_MS = 600_000
MAX_FRAMES = 36_000
MAX_MOTION_BYTES = 512 * 1024**2
PRESETS = {"light": (3, 6), "medium": (5, 12), "strong": (7, 24)}
COPY_AUDIO = {"aac", "ac3", "alac", "eac3", "mp3"}
SDR_8BIT = {"gray", "yuv420p", "yuv422p", "yuv444p", "yuvj420p", "yuvj422p", "yuvj444p"}


@lru_cache(maxsize=4)
def _filters(binary: str) -> tuple[bool, str]:
    try:
        result = run_ffmpeg(["-filters"], timeout=10)
        supported = result.stdout + result.stderr
    except (OSError, RuntimeError):
        return False, "FFmpeg could not list its stabilization filters."
    required = {"vidstabdetect", "vidstabtransform"}
    available = set(re.findall(r"(?m)^\s*[TSC.]+\s+(\w+)\s+", supported))
    if missing := required - available:
        return False, "This FFmpeg build lacks " + ", ".join(sorted(missing)) + "."
    try:
        version = run_ffmpeg(["-version"], timeout=10).stdout.splitlines()[0]
    except (OSError, RuntimeError, IndexError):
        version = Path(binary).name
    return True, version


def capabilities() -> dict:
    try:
        available, detail = _filters(_binary("ffmpeg"))
    except RuntimeError as exc:
        available, detail = False, str(exc)
    return {"available": available, "mode": "optical-translation", "reason": None if available else detail,
            "ffmpeg": detail if available else None, "preserve_roll": True,
            "max_duration_ms": MAX_DURATION_MS, "strengths": list(PRESETS), "crop_percent": [2, 16]}


def _audio_mapping(streams: list[dict]) -> tuple[list[str], list[dict]]:
    options, evidence = [], []
    for ordinal, stream in enumerate(item for item in streams if item.get("codec_type") == "audio"):
        codec = stream.get("codec_name")
        options += ["-map", f"0:{stream['index']}"]
        if codec in COPY_AUDIO:
            options += [f"-c:a:{ordinal}", "copy"]
            mode = "copy"
        else:
            bitrate = "160k" if stream.get("channels", 1) == 1 else "256k"
            options += [f"-c:a:{ordinal}", "aac", f"-b:a:{ordinal}", bitrate]
            mode = "aac-transcode"
        evidence.append({"source_index": stream["index"], "source_codec": codec, "mode": mode})
    return options, evidence


def _relative_audio_starts(streams: list[dict], video_index: int) -> list[int | None]:
    def timestamp(stream: dict) -> Fraction | None:
        try:
            return Fraction(str(stream.get("start_time", "N/A")))
        except (ValueError, ZeroDivisionError):
            return None

    anchor = timestamp(next(stream for stream in streams if stream["index"] == video_index))
    audio = [timestamp(stream) for stream in streams if stream.get("codec_type") == "audio"]
    return [round((start - anchor) * 1000) if start is not None and anchor is not None else None for start in audio]


def stabilize(source: Path, output: Path, *, strength: Strength = "light", crop_percent: int = 4,
              max_bytes: int = 8 * 1024**3, allow_8bit: bool = False,
              progress: Callable[[float], None] | None = None) -> dict:
    """Produce a private derivative by smoothing global translation without correcting roll."""
    if strength not in PRESETS or type(crop_percent) is not int or not 2 <= crop_percent <= 16:
        raise ValueError("Choose light, medium or strong stabilization and 2–16 percent crop")
    if output.suffix.lower() != ".mp4" or source.is_symlink() or output.is_symlink():
        raise ValueError("Stabilization requires a local original and a regular MP4 destination")
    source, output = source.resolve(strict=True), output.resolve()
    if source == output or (output.exists() and source.samefile(output)):
        raise ValueError("Stabilization requires a distinct derived output")
    if not source.is_file() or not output.parent.is_dir():
        raise ValueError("Stabilization input or output directory is unavailable")
    if max_bytes <= 0 or min(max_bytes, 32 * 1024**2) >= disk_usage(output.parent).free:
        raise ValueError("Insufficient disk space or invalid output quota for stabilization")
    capability = capabilities()
    if not capability["available"]:
        raise RuntimeError(capability["reason"])

    metadata = inspect(source)
    duration = metadata["duration_ms"]
    if metadata["kind"] != "video" or not 200 <= duration <= MAX_DURATION_MS:
        raise ValueError("Optical stabilization requires a video from 0.2 seconds to 10 minutes")
    width, height = metadata["width"], metadata["height"]
    if min(width, height) < 128 or width % 2 or height % 2 or width * height > 4096 * 2160:
        raise ValueError("Optical stabilization requires even dimensions of at least 128 pixels and up to DCI 4K")
    try:
        fps = Fraction(metadata["fps"] or "0")
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError("Video has no usable frame rate for optical stabilization") from exc
    if not 0 < fps <= 60 or metadata["rotation"] not in {0, 90, 180, 270}:
        raise ValueError("Optical stabilization requires up to 60 fps and a standard display rotation")
    if metadata["color_transfer"] in {"smpte2084", "arib-std-b67"}:
        raise ValueError("Prepare a color-managed SDR derivative before optical stabilization of HDR footage")

    streams = probe(source, input_options=safe_input(source), timeout=30)["streams"]
    video = next(stream for stream in streams if stream["index"] == metadata["video_index"])
    frame_count = str(video.get("nb_frames", ""))
    if frame_count.isdecimal() and int(frame_count) > MAX_FRAMES:
        raise ValueError("Source exceeds the 36,000-frame optical stabilization limit")
    source_pixels = video.get("pix_fmt")
    if source_pixels not in SDR_8BIT and not allow_8bit:
        raise ValueError("This source needs explicit permission for an 8-bit YUV stabilization derivative")
    try:
        sar = Fraction(str(video.get("sample_aspect_ratio", "1:1")).replace(":", "/"))
    except (ValueError, ZeroDivisionError):
        sar = Fraction(1)
    if sar <= 0:
        sar = Fraction(1)
    if metadata["rotation"] in {90, 270}:
        sar = 1 / sar
    audio_options, preserved_audio = _audio_mapping(streams)
    source_checksum = sha256(source)
    shakiness, horizon = PRESETS[strength]
    # Keep a fixed crop through the whole take. Restrict translation to a smaller
    # margin so interpolation has valid source pixels at the cropped edges.
    margin_x, margin_y = (size * crop_percent // 400 * 2 for size in (width, height))
    if min(margin_x, margin_y) < 4:
        raise ValueError("Increase the crop percentage for a source of this size")
    shift = min(margin_x, margin_y) - 2
    smoothing = max(3, round(horizon * fps / 30))
    common = ["-v", "error", "-nostdin", "-xerror", "-filter_threads", "2", *safe_input(source), "-threads", "2",
              "-i", str(source), "-map", f"0:{metadata['video_index']}"]
    detection = f"format=yuv420p,vidstabdetect=result=motion.trf:shakiness={shakiness}:accuracy=12:mincontrast=0.15"
    correction = (f"format=yuv420p,vidstabtransform=input=motion.trf:smoothing={smoothing}:optalgo=gauss:"
                  f"maxshift={shift}:maxangle=0:crop=black:optzoom=0:zoom=0:interpol=bilinear,"
                  f"crop={width - 2 * margin_x}:{height - 2 * margin_y}:{margin_x}:{margin_y},"
                  f"scale={width}:{height}:flags=bicubic,setsar={sar}")

    with TemporaryDirectory(prefix="editor-stabilize-", dir=output.parent) as scratch:
        workspace = Path(scratch)
        motion, candidate = workspace / "motion.trf", workspace / "derived.mp4"
        if progress:
            progress(.15)
        run_ffmpeg([*common, "-frames:v", str(MAX_FRAMES), "-vf", detection, "-an", "-f", "null", "-"],
                   cwd=workspace, timeout=300)
        if not motion.is_file() or not 16 < motion.stat().st_size <= MAX_MOTION_BYTES:
            raise RuntimeError("Motion analysis did not produce a bounded transform file")
        if progress:
            progress(.55)
        run_ffmpeg([*common, *audio_options, "-vf", correction, "-c:v", "libx264", "-preset", "veryfast",
                    "-crf", "18", "-threads", "2", "-pix_fmt", "yuv420p", "-fps_mode", "passthrough",
                    "-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1",
                    "-movflags", "+faststart", "-fs", str(max_bytes),
                    str(candidate)], cwd=workspace, timeout=600)
        if not candidate.is_file() or not 0 < candidate.stat().st_size <= max_bytes:
            raise RuntimeError("Stabilized output exceeded its size limit")
        observed = inspect(candidate)
        tolerance = max(40, round(2000 / fps))
        if abs(observed["duration_ms"] - duration) > tolerance:
            raise RuntimeError("Stabilized output changed the video duration")
        if (observed["width"], observed["height"], observed["audio_streams"]) != (width, height, len(preserved_audio)):
            raise RuntimeError("Stabilized output changed its dimensions or audio stream count")
        if any(abs(before - after) > tolerance for before, after in
               zip(metadata["audio_durations_ms"], observed["audio_durations_ms"], strict=True)):
            raise RuntimeError("Stabilized output changed the audio duration")
        if preserved_audio:
            observed_streams = probe(candidate, input_options=safe_input(candidate), timeout=30)["streams"]
            source_starts = _relative_audio_starts(streams, metadata["video_index"])
            observed_starts = _relative_audio_starts(observed_streams, observed["video_index"])
            for stream, before, after in zip(preserved_audio, source_starts, observed_starts, strict=True):
                if before is not None and (after is None or abs(before - after) > tolerance):
                    raise RuntimeError("Stabilized output changed the audio sync offset")
                stream.update(source_offset_ms=before, offset_ms=after)
        run_ffmpeg(["-v", "error", "-nostdin", "-xerror", *safe_input(candidate), "-threads", "2", "-i", str(candidate),
                    "-map", "0:V:0", "-map", "0:a?", "-f", "null", "-"], timeout=240)
        if sha256(source) != source_checksum:
            raise RuntimeError("Source media changed while stabilization was running")
        checksum = sha256(candidate)
        size = candidate.stat().st_size
        checkpoint()
        candidate.replace(output)
    if progress:
        progress(1.0)
    return {"mode": "optical-translation", "ffmpeg": capability["ffmpeg"], "preserve_roll": True,
            "strength": strength, "smoothing_radius_frames": smoothing,
            "crop_percent": crop_percent, "crop_x_per_edge_px": margin_x, "crop_y_per_edge_px": margin_y,
            "max_translation_px": shift,
            "source_sha256": source_checksum, "sha256": checksum, "bytes": size, "full_decode": True,
            "audio": preserved_audio, "source_pixel_format": source_pixels, "pixel_format": "yuv420p", "codec": observed["codec"],
            "duration_ms": observed["duration_ms"], "width": width, "height": height}

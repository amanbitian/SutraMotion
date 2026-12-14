"""Bounded local-media probing with explicit demuxer and protocol selection."""
from __future__ import annotations

import hashlib
import math
from fractions import Fraction
from pathlib import Path, PurePath

from sutramotion.jobs.cancellation import checkpoint
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.media.probe import probe
from sutramotion.services.ai_editor.timeline import MAX_TIME_MS

FORMATS = {
    ".mp4": "mov", ".mov": "mov", ".m4v": "mov", ".m4a": "mov",
    ".mkv": "matroska", ".webm": "matroska", ".wav": "wav", ".mp3": "mp3",
    ".flac": "flac", ".aac": "aac", ".ogg": "ogg", ".opus": "ogg",
    ".png": "png_pipe", ".jpg": "jpeg_pipe", ".jpeg": "jpeg_pipe", ".webp": "webp_pipe",
}
STILL_FORMATS = {"png_pipe", "jpeg_pipe", "webp_pipe"}
DJI_TRACKS = {"dji meta", "dji dbgi"}


def safe_input(path: PurePath) -> list[str]:
    demuxer = FORMATS.get(path.suffix.lower())
    if demuxer is None:
        raise ValueError("Unsupported local media extension")
    options = ["-protocol_whitelist", "file", "-f", demuxer, "-probesize", "8000000", "-analyzeduration", "8000000"]
    if demuxer == "mov":
        options += ["-enable_drefs", "0", "-use_absolute_path", "0"]
    return options


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            checkpoint()
            digest.update(chunk)
    return digest.hexdigest()


def stream_duration(stream: dict, seconds: str) -> int:
    try:
        return round(int(stream["duration_ts"]) * Fraction(stream["time_base"]) * 1000)
    except (KeyError, ValueError, TypeError, ZeroDivisionError):
        for value in (stream.get("duration"), seconds):
            try:
                return round(Fraction(value) * 1000)
            except (ValueError, TypeError, ZeroDivisionError):
                continue
    return 0


def inspect(path: Path) -> dict:
    try:
        document = probe(path, input_options=safe_input(path), timeout=30)
    except RuntimeError as exc:
        raise ValueError("Media could not be read by the selected local demuxer") from exc
    streams = document.get("streams", [])
    if len(streams) > 32:
        raise ValueError("Media contains more than 32 streams")
    video = next((stream for stream in streams if stream.get("codec_type") == "video"
                  and not stream.get("disposition", {}).get("attached_pic")), None)
    audio = [stream for stream in streams if stream.get("codec_type") == "audio"]
    image = FORMATS[path.suffix.lower()] in STILL_FORMATS
    if (not video and not audio) or (image and not video) or len(audio) > 16:
        raise ValueError("Expected a supported still image, video or audio file with at most 16 audio streams")
    if video:
        width, height = int(video.get("width", 0)), int(video.get("height", 0))
        if min(width, height) <= 0 or max(width, height) > 8192 or width * height > 34_000_000:
            raise ValueError("Source frame dimensions exceed the editor limit")
    else:
        width = height = None
    for stream in audio:
        if int(stream.get("channels", 0)) not in range(1, 9) or int(stream.get("sample_rate", 0)) not in range(1, 192001):
            raise ValueError("Audio layout exceeds the editor limit")
    raw_duration = document.get("format", {}).get("duration", "")
    main = video or audio[0]
    duration = 0 if image else stream_duration(main, raw_duration)
    if not image and not 0 < duration <= MAX_TIME_MS:
        raise ValueError("Source duration is unavailable or exceeds four hours")
    raw_rotation = next((value["rotation"] for value in main.get("side_data_list", []) if "rotation" in value), 0)
    rotation = round(raw_rotation) % 360 if isinstance(raw_rotation, (int, float)) and math.isfinite(raw_rotation) else 0
    if rotation in (90, 270):
        width, height = height, width
    dji_tracks = sorted({label for stream in streams if stream.get("codec_type") == "data"
                         if (label := stream.get("tags", {}).get("handler_name", "").lower()) in DJI_TRACKS})
    return {
        "kind": "image" if image else "video" if video else "audio",
        "duration_ms": duration, "width": width, "height": height,
        "has_audio": bool(audio), "audio_streams": len(audio), "rotation": rotation,
        "video_index": video["index"] if video else None,
        "fps": main.get("avg_frame_rate"), "time_base": main.get("time_base"),
        "color_transfer": main.get("color_transfer"),
        "audio_durations_ms": [stream_duration(stream, raw_duration) for stream in audio],
        "codec": main.get("codec_name"), "subtitle_streams": sum(s.get("codec_type") == "subtitle" for s in streams),
        "camera_evidence": {"vendor_hint": "DJI" if dji_tracks else None, "data_tracks": dji_tracks,
                            "decoded_gyro": False},
    }


def thumbnail(source: Path, output: Path, metadata: dict) -> bool:
    if metadata["kind"] != "video":
        return False
    moment = min(2.0, metadata["duration_ms"] / 4000)
    try:
        run_ffmpeg(["-v", "error", *safe_input(source), "-threads", "1", "-ss", str(moment), "-i", str(source),
                    "-map", f"0:{metadata['video_index']}", "-frames:v", "1", "-filter_threads", "1",
                    "-vf", "scale=160:90:force_original_aspect_ratio=decrease:force_divisible_by=2", "-q:v", "6", str(output)],
                   timeout=20)
    except RuntimeError:
        return False
    return output.is_file() and output.stat().st_size > 0

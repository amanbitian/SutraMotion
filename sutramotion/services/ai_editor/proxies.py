"""Owned, timestamp-verified editing proxies. Original asset IDs stay canonical."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from sutramotion.engine.hashing import stable_hash
from sutramotion.engine.locking import file_lock
from sutramotion.jobs.cancellation import checkpoint, run_process
from sutramotion.media.ffmpeg import _binary, run_ffmpeg
from sutramotion.media.probe import probe
from sutramotion.services.ai_editor import media
from sutramotion.services.ai_editor.store import Store, write_json

SIZES = (360, 540, 720, 1080)
VERSION = 1
MAX_BYTES = 512 * 1024**2


def _identity(path: Path) -> list[int]:
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino]


def _paths(store: Store, asset: dict, size: int) -> tuple[Path, Path, Path]:
    if size not in SIZES:
        raise ValueError("Choose an available proxy resolution")
    # Asset IDs are validated by Store; the cache name only contains a digest.
    key = stable_hash([VERSION, asset["id"], asset["sha256"], size])
    video = store.path(f"proxies/{key}.mp4")
    return video, video.with_suffix(".json"), video.with_suffix(".jpg")


def lookup(store: Store, asset: dict, size: int) -> tuple[Path, Path, dict] | None:
    video, marker, thumbnail = _paths(store, asset, size)
    try:
        if not video.is_file() or not marker.is_file():
            return None
        info = json.loads(marker.read_text(encoding="utf-8"))
        if (info["source"] == _identity(store.asset_path(asset)) and info["bytes"] == video.stat().st_size
                and info["asset_id"] == asset["id"] and info["size"] == size):
            return video, thumbnail, info
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def available(store: Store, asset: dict) -> list[int]:
    return [size for size in SIZES if lookup(store, asset, size)]


def _timestamps(path: Path, stream: int, origin: float) -> list[float]:
    result = run_process([_binary("ffprobe"), "-v", "error", *media.safe_input(path), "-select_streams", str(stream),
                          "-show_entries", "frame=best_effort_timestamp_time", "-of", "csv=p=0", str(path)], timeout=180)
    if result.returncode:
        raise ValueError("Could not verify proxy frame timestamps")
    return [float(value) - origin for line in result.stdout.splitlines()
            if (value := line.split(",", 1)[0].strip()) and value != "N/A"]


def _verify(source: Path, output: Path, asset: dict) -> dict:
    original = probe(source, input_options=media.safe_input(source), timeout=30)
    encoded = probe(output, input_options=media.safe_input(output), timeout=30)
    descriptor = media.inspect(output)
    offsets = [float(info["format"].get("start_time", 0)) for info in (original, encoded)]
    original_pts = _timestamps(source, asset["video_index"], offsets[0])
    proxy_pts = _timestamps(output, descriptor["video_index"], offsets[1])
    if not original_pts or len(original_pts) != len(proxy_pts):
        raise ValueError("Proxy frame count differs from the original")
    drift = max(abs(a - b) for a, b in zip(original_pts, proxy_pts, strict=True))
    if drift > .003:
        raise ValueError("Proxy timestamps drift from the original source clock")
    if descriptor["has_audio"] != asset["has_audio"]:
        raise ValueError("Proxy audio could not be preserved")
    if descriptor["has_audio"]:
        def audio_clock(info, offset):
            stream = next(stream for stream in info["streams"] if stream["codec_type"] == "audio")
            return float(stream.get("start_time", offset)) - offset, media.stream_duration(
                stream, info["format"].get("duration", ""))

        a, b = (audio_clock(info, offset) for info, offset in zip((original, encoded), offsets, strict=True))
        if abs(a[0] - b[0]) > .055 or abs(a[1] - b[1]) > 55:
            raise ValueError("Proxy audio differs from the original source clock")
    run_ffmpeg(["-v", "error", "-xerror", "-nostdin", *media.safe_input(output), "-threads", "2",
                "-i", str(output), "-map", "0:v", "-map", "0:a?", "-f", "null", "-"], timeout=180)
    return {"frames": len(proxy_pts), "max_drift_ms": round(drift * 1000, 3),
            "width": descriptor["width"], "height": descriptor["height"], "audio": descriptor["has_audio"],
            "mapping": "container-relative identity, preserves presentation timestamps"}


def generate(store: Store, asset: dict, size: int, progress) -> dict:
    if asset["kind"] != "video" or not 0 < asset["duration_ms"] <= 30 * 60_000:
        raise ValueError("Editing proxies support video sources up to 30 minutes")
    orig = store.asset_path(asset)
    before = _identity(orig)
    if media.sha256(orig) != asset["sha256"]:
        raise ValueError("Original changed on disk. Reimport the changed file.")
    video, marker, thumbnail = _paths(store, asset, size)
    video.parent.mkdir(exist_ok=True)
    with file_lock(video.parent / "generation.lock"):
        if (cached := lookup(store, asset, size)) and media.sha256(video) == cached[2]["sha256"]:
            return {**cached[2], "cache_hit": True}
        if shutil.disk_usage(video.parent).free < MAX_BYTES + 64 * 1024**2:
            raise ValueError("Free disk space is too low to create a proxy")
        with TemporaryDirectory(prefix="proxy-", dir=video.parent) as temp:
            work = Path(temp) / "proxy.mp4"
            progress(.1)
            run_ffmpeg(["-v", "error", "-nostdin", "-copyts", "-start_at_zero", *media.safe_input(orig),
                        "-threads", "2", "-i", str(orig), "-map", f"0:{asset['video_index']}", "-map", "0:a:0?",
                        "-filter_threads", "2", "-vf", (f"scale={size}:{size}:force_original_aspect_ratio=decrease:"
                        "force_divisible_by=2,setsar=1"), "-fps_mode", "passthrough", "-enc_time_base:v", "1:90000",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "23",
                        "-g", "30", "-threads", "2", "-c:a", "aac", "-b:a", "160k", "-map_metadata", "-1",
                        "-movflags", "+faststart", "-fs", str(MAX_BYTES), str(work)], timeout=900)
            progress(.7)
            report = _verify(orig, work, asset)
            if before != _identity(orig) or media.sha256(orig) != asset["sha256"]:
                raise ValueError("Original changed during proxy generation")
            still = work.with_suffix(".jpg")
            has_thumbnail = media.thumbnail(work, still, media.inspect(work))
            report.update(asset_id=asset["id"], size=size, source=before, bytes=work.stat().st_size,
                          sha256=media.sha256(work), thumbnail=has_thumbnail)
            checkpoint()
            cached = sorted((item for item in video.parent.glob("*.mp4") if item != video),
                            key=lambda item: item.stat().st_mtime)
            for stale in cached[:-11]:
                for file in (stale, stale.with_suffix(".json"), stale.with_suffix(".jpg")):
                    file.unlink(missing_ok=True)
            if has_thumbnail:
                still.replace(thumbnail)
            work.replace(video)
            write_json(marker, report)
        progress(1.)
        return {**report, "cache_hit": False}

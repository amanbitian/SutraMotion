from __future__ import annotations

import shutil
import subprocess
import os
from collections.abc import Iterable
from pathlib import Path
from tempfile import TemporaryFile

from sutramotion.jobs.cancellation import checkpoint, run_process


def _binary(name: str) -> str:
    override = {"ffmpeg":"SUTRAMOTION_FFMPEG", "ffprobe":"SUTRAMOTION_FFPROBE"}.get(name)
    binary = os.environ.get(override) if override else None
    binary = binary or shutil.which(name)
    if binary is None and name == "ffmpeg":
        try:
            import imageio_ffmpeg
            binary = imageio_ffmpeg.get_ffmpeg_exe()
        except (ImportError, RuntimeError):
            pass
    if binary is None:
        raise RuntimeError(f"{name} executable was not found on PATH")
    return binary


def run_ffmpeg(args: list[str], *, cwd: Path | None = None, timeout: float | None = None) -> subprocess.CompletedProcess[str]:
    """Run FFmpeg without a shell and include a useful stderr tail on failure."""
    command = [_binary("ffmpeg"), "-hide_banner", "-y", *map(str, args)]
    try:
        result = run_process(command, cwd=cwd, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("FFmpeg exceeded the requested time limit") from exc
    if result.returncode:
        tail = result.stderr[-2000:].strip()
        raise RuntimeError(f"FFmpeg failed ({result.returncode}): {tail}")
    return result


def stream_rgb_frames(frames: Iterable[bytes], width: int, height: int, args: list[str], *, fps: int = 30) -> None:
    """Feed full-rate RGB frames to FFmpeg without a per-frame image file."""
    command = [
        _binary("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{width}x{height}",
        "-framerate", str(fps), "-i", "pipe:0", *args,
    ]
    with TemporaryFile() as errors, subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors,
    ) as process:
        assert process.stdin is not None
        try:
            try:
                with process.stdin as stream:
                    for frame in frames:
                        checkpoint()
                        stream.write(frame)
            except BrokenPipeError:
                # Use the encoder's stderr to explain why it closed the pipe.
                pass
            while process.poll() is None:
                checkpoint()
                try:
                    process.wait(timeout=.2)
                except subprocess.TimeoutExpired:
                    continue
            if process.returncode:
                end = errors.seek(0, 2)
                errors.seek(max(0, end - 2000))
                detail = errors.read().decode("utf-8", errors="replace").strip()
                raise RuntimeError(f"FFmpeg failed ({process.returncode}): {detail}")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def open_rawvideo_writer(out: Path, width: int, height: int) -> subprocess.Popen[bytes]:
    """Open an FFV1 writer consuming 30 fps BGRA raw video on stdin."""
    out.parent.mkdir(parents=True, exist_ok=True)
    args = [
        _binary("ffmpeg"), "-hide_banner", "-y", "-f", "rawvideo", "-pixel_format", "bgra",
        "-video_size", f"{width}x{height}", "-framerate", "30", "-i", "-", "-an",
        "-c:v", "ffv1", "-level", "3", str(out),
    ]
    return subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

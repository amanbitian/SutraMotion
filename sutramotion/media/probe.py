from __future__ import annotations

import json
import subprocess
from pathlib import Path

from sutramotion.jobs.cancellation import run_process
from sutramotion.media.ffmpeg import _binary


def probe(path: Path, *, input_options: list[str] | None = None, timeout: float | None = None) -> dict:
    """Return ffprobe's JSON metadata for a media file."""
    command = [_binary("ffprobe"), "-v", "error", "-show_format", "-show_streams", "-show_chapters", "-of", "json",
               *(input_options or []), str(path)]
    try:
        if input_options is None and timeout is None:
            result = subprocess.run(command, capture_output=True, text=True, check=False)
        else:
            result = run_process(command, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("ffprobe exceeded the requested time limit") from exc
    if result.returncode:
        raise RuntimeError(f"ffprobe failed ({result.returncode}): {result.stderr[-2000:].strip()}")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("ffprobe returned invalid JSON") from exc

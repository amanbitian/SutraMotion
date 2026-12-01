from __future__ import annotations

import json
import subprocess
from pathlib import Path

from sutramotion.media.ffmpeg import _binary


def probe(path: Path) -> dict:
    """Return ffprobe's JSON metadata for a media file."""
    result = subprocess.run(
        [_binary("ffprobe"), "-v", "error", "-show_format", "-show_streams", "-show_chapters", "-of", "json", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"ffprobe failed ({result.returncode}): {result.stderr[-2000:].strip()}")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("ffprobe returned invalid JSON") from exc

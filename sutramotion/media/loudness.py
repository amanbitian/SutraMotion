from __future__ import annotations

import json
import math
import re
from pathlib import Path

from sutramotion.media.ffmpeg import run_ffmpeg


def measure(path: Path, lufs: float = -14, peak: float = -1, *, timeout: float | None = None) -> dict[str, float]:
    result = run_ffmpeg([
        "-nostats", "-i", str(path), "-vn", "-af",
        f"loudnorm=I={lufs}:TP={peak}:LRA=11:print_format=json", "-f", "null", "-",
    ], timeout=timeout)
    match = re.search(r'\{\s*"input_i".*?\}', result.stderr, re.DOTALL)
    if match is None:
        raise RuntimeError("FFmpeg did not report loudness measurements")
    return {key: float(value) for key, value in json.loads(match.group()).items()
            if key != "normalization_type"}


def normalize_master(source: Path, target: Path, samples: int, lufs: float, peak: float) -> None:
    # AAC encoding can raise true peak slightly. Normalizing with headroom keeps
    # the decoded export within the requested limit.
    headroom_peak = peak - 1.0
    measurements = measure(source, lufs, headroom_peak)
    if not all(math.isfinite(value) for value in measurements.values()):
        raise ValueError("cannot normalize silent or invalid narration")
    gain = lufs - measurements["input_i"]
    if measurements["input_tp"] + gain > headroom_peak:
        # Short, high-crest-factor narration can hit the true peak limit
        # several LU below target. Limit isolated peaks before the main pass.
        limit = 10 ** (headroom_peak / 20)
        limited = target.with_name("limited.wav")
        for _ in range(4):
            run_ffmpeg([
                "-i", str(source), "-af",
                f"aresample=192000,volume={gain}dB,alimiter=limit={limit}:level=false:latency=true,"
                "aresample=48000", "-c:a", "pcm_f32le", str(limited),
            ])
            measurements = measure(limited, lufs, headroom_peak)
            shift = lufs - measurements["input_i"]
            if abs(shift) <= 0.3:
                break
            gain += shift
        source = limited
    options = {
        "I": lufs, "TP": headroom_peak, "LRA": 11,
        "measured_I": measurements["input_i"], "measured_TP": measurements["input_tp"],
        "measured_LRA": measurements["input_lra"], "measured_thresh": measurements["input_thresh"],
        "offset": measurements["target_offset"], "linear": "true",
    }
    filters = "loudnorm=" + ":".join(f"{key}={value}" for key, value in options.items())
    filters += f",aresample=48000,apad,atrim=end_sample={samples}"
    run_ffmpeg([
        "-i", str(source), "-af", filters, "-ac", "1", "-ar", "48000",
        "-c:a", "pcm_f32le", str(target),
    ])

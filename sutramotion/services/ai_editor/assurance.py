"""Bounded sampling of decoded exports for human-visible quality risks."""
from __future__ import annotations

import re
from pathlib import Path

from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services.ai_editor.media import safe_input
from sutramotion.services.ai_editor.timeline import Timeline

WINDOW_MS = 1600
SIGNALS = re.compile(r"\b(black_start|black_end|silence_start|silence_end):\s*(-?\d+(?:\.\d+)?(?:e[+-]?\d+)?)", re.IGNORECASE)


def uncovered_video(timeline: Timeline) -> list[tuple[int, int]]:
    visible = sorted((clip.start_ms, clip.end_ms) for track in timeline.active_tracks() if track.kind == "video"
                     for clip in track.clips if clip.opacity > 0)
    gaps, cursor = [], 0
    for start, end in visible:
        if cursor < start:
            gaps.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < timeline.duration_ms:
        gaps.append((cursor, timeline.duration_ms))
    return gaps


def _sample_windows(duration_ms: int, gaps: list[tuple[int, int]], review_points: tuple[int, ...]) -> list[tuple[int, int]]:
    last = max(0, duration_ms - WINDOW_MS)
    offsets = {0, last // 2, last}
    centers = review_points[:4] or tuple((start + end) // 2 for start, end in sorted(gaps, key=lambda gap: gap[0] - gap[1])[:2])
    for center in centers:
        offsets.add(min(last, max(0, center - WINDOW_MS // 2)))
    windows: list[tuple[int, int]] = []
    for start in sorted(offsets):
        end = min(duration_ms, start + WINDOW_MS)
        if windows and start <= windows[-1][1]:
            windows[-1] = (windows[-1][0], end)
        else:
            windows.append((start, end))
    return windows


def _read_signals(log: str, left: int, right: int) -> list[dict]:
    present: dict[str, int] = {}
    found = []
    for item, value in SIGNALS.findall(log):
        kind, boundary = item.lower().split("_")
        moment = left + max(0, min(right - left, round(float(value) * 1000)))
        if boundary == "start":
            present[kind] = moment
        elif kind in present:
            start = present.pop(kind)
            if moment > start:
                found.append({"kind": kind, "start_ms": start, "end_ms": moment, "clipped_by_sample": moment == right})
    found.extend({"kind": kind, "start_ms": start, "end_ms": right, "clipped_by_sample": True}
                 for kind, start in present.items() if start < right)
    return sorted(found, key=lambda row: (row["start_ms"], row["kind"]))


def inspect_output(path: Path, timeline: Timeline, *, duration_ms: int, has_audio: bool,
                   review_points: tuple[int, ...] = (), background_threshold: float = .05) -> dict:
    """Sample the opening, middle, ending and up to two visual gaps. Report evidence without changing the edit."""
    gaps = uncovered_video(timeline)
    samples, findings = [], []
    failed = 0
    for left, right in _sample_windows(duration_ms, gaps, review_points):
        args = ["-nostdin", "-v", "info", "-nostats", "-xerror", *safe_input(path), "-threads", "2",
                "-ss", f"{left / 1000:.3f}", "-t", f"{(right - left) / 1000:.3f}", "-i", str(path),
                "-map", "0:v:0", "-vf", f"scale=160:-2,fps=10,blackdetect=d=0.30:pic_th=0.98:pix_th={background_threshold:.3f}"]
        if has_audio:
            args += ["-map", "0:a:0", "-af", "silencedetect=n=-55dB:d=0.35"]
        try:
            run = run_ffmpeg([*args, "-f", "null", "-"], timeout=15)
        except RuntimeError:
            failed += 1
            continue
        samples.append({"start_ms": left, "end_ms": right})
        findings.extend(_read_signals(run.stderr, left, right))
    return {"state": "partial" if failed and samples else "unavailable" if failed else "sampled",
            "sample_windows": samples, "failed_windows": failed, "observations": findings,
            "uncovered_video": [{"start_ms": left, "end_ms": right} for left, right in gaps],
            "audio_checked": has_audio and bool(samples), "scan_type": "sampled-black-and-silence",
            "black_pixel_threshold": background_threshold}

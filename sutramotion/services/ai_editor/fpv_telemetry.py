"""Bounded optical motion evidence for correlating locally recorded telemetry."""

from __future__ import annotations

from itertools import pairwise
from math import hypot
from pathlib import Path

from sutramotion.jobs.cancellation import checkpoint
from sutramotion.services.ai_editor import analysis
from sutramotion.services.ai_editor.media import safe_input


def measure_optical_motion(source: Path, *, start_ms: int, end_ms: int) -> list[tuple[int, float]]:
    """Measure global image motion at decoded timestamps using at most 600 frames."""
    if not 0 <= start_ms < end_ms or not 2000 <= end_ms - start_ms <= 120_000:
        raise ValueError("Choose a motion sync window between two seconds and two minutes")
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError("Optical telemetry sync requires OpenCV. Use manual anchors.") from exc

    step_ms = max(80, (end_ms - start_ms + 598) // 599)
    decoded = analysis._sample_frames(source, safe_input(source), start_ms=start_ms, end_ms=end_ms,
                                      step_ms=step_ms, max_frames=600, timeout=45)
    observed = []
    for (left, prior), (right, following) in pairwise(decoded):
        checkpoint()
        delta_ms = right - left
        if not 0 < delta_ms <= 2 * step_ms:
            continue
        measured = analysis._optical_motion(cv2, prior, following)
        if measured is None:
            continue
        translation, roll, confidence = measured
        if confidence >= .65:
            # Roll and normalized image translation form a relative proxy. It has no physical units.
            magnitude = hypot(translation / 80, roll / 90) * 1000 / delta_ms
            observed.append(((left + right) // 2, round(magnitude, 6)))
    return observed

"""Bounded, local visual and audio evidence for footage with or without speech."""

from __future__ import annotations

import re
from collections.abc import Callable
from importlib import import_module
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

import numpy as np

from sutramotion.jobs.cancellation import checkpoint
from sutramotion.media.ffmpeg import run_ffmpeg

_FRAME_WIDTH = 160
_FRAME_HEIGHT = 90
_MAX_SAMPLES = 480
_MAX_SEGMENTS = 160
_MAX_DENSE_WINDOWS = 8
_PTS = re.compile(r"\bn:\s*\d+\s+pts:\s*-?\d+\s+pts_time:([-+.0-9eE]+)")

_WEIGHTS = {
    "cinematic": (0.26, 0.23, 0.23, 0.28),
    "freestyle": (0.44, 0.13, 0.12, 0.31),
    "travel": (0.20, 0.26, 0.21, 0.33),
    "reel": (0.37, 0.16, 0.16, 0.31),
    "raw-highlight": (0.46, 0.10, 0.14, 0.30),
}


def _sample_frames(
    source: Path, input_args: list[str], *, start_ms: int, end_ms: int,
    step_ms: int, max_frames: int, timeout: float,
) -> list[tuple[int, np.ndarray]]:
    """Read bounded small grayscale frames and their decoded presentation timestamps."""
    if timeout <= 0:
        raise RuntimeError("Visual analysis exceeded the time limit")
    with TemporaryDirectory(prefix="sutramotion-samples-") as directory:
        raw = Path(directory) / "frames.gray"
        span = (end_ms - start_ms) / 1000
        window = ["-ss", f"{start_ms / 1000:.3f}"] if start_ms else []
        filters = (
            f"select=isnan(prev_selected_t)+gte(t-prev_selected_t\\,{step_ms / 1000:.3f}),"
            f"scale={_FRAME_WIDTH}:{_FRAME_HEIGHT}:flags=area,format=gray,showinfo"
        )
        result = run_ffmpeg([
            "-nostdin", "-xerror", "-loglevel", "info", "-filter_threads", "1",
            *window, *input_args, "-threads", "2", "-t", f"{span:.3f}", "-i", str(source),
            "-map", "0:V:0", "-an", "-sn", "-dn", "-vf", filters,
            "-t", f"{span:.3f}", "-fps_mode", "passthrough", "-frames:v", str(max_frames),
            "-threads", "1", "-pix_fmt", "gray", "-f", "rawvideo", str(raw),
        ], timeout=timeout)
        pixels = np.fromfile(raw, dtype=np.uint8)
    frame_size = _FRAME_WIDTH * _FRAME_HEIGHT
    timestamps = [round(float(value) * 1000) + start_ms for value in _PTS.findall(result.stderr)]
    frame_count, partial = divmod(len(pixels), frame_size)
    if partial or frame_count > max_frames or len(timestamps) < frame_count:
        raise RuntimeError("FFmpeg produced incomplete visual samples or sample timestamps")
    frames = pixels.reshape((-1, _FRAME_HEIGHT, _FRAME_WIDTH))
    return [
        (timestamp, frame) for timestamp, frame in zip(timestamps, frames)
        if start_ms <= timestamp < end_ms
    ]


def _optical_motion(cv2, before: np.ndarray, after: np.ndarray) -> tuple[float, float, float] | None:
    if cv2 is None:
        return None
    corners = cv2.goodFeaturesToTrack(before, maxCorners=60, qualityLevel=.02, minDistance=5)
    if corners is None or len(corners) < 8:
        return None
    tracked, status, _ = cv2.calcOpticalFlowPyrLK(before, after, corners, None)
    if tracked is None or status is None:
        return None
    mask = status[:, 0].astype(bool)
    if np.count_nonzero(mask) < 8:
        return None
    matrix, inliers = cv2.estimateAffinePartial2D(
        corners[mask, 0], tracked[mask, 0], maxIters=100, refineIters=5,
    )
    if matrix is None or inliers is None or not np.isfinite(matrix).all():
        return None
    confidence = float(np.count_nonzero(inliers) / len(corners))
    if confidence < .40:
        return None
    center = np.array([_FRAME_WIDTH / 2, _FRAME_HEIGHT / 2])
    translation = float(np.linalg.norm(matrix[:, :2] @ center + matrix[:, 2] - center))
    roll = abs(float(np.degrees(np.arctan2(matrix[1, 0], matrix[0, 0]))))
    return translation, roll, confidence


def _measure(frames: list[tuple[int, np.ndarray]], cv2) -> list[dict]:
    observations = []
    previous = None
    for timestamp, frame in frames:
        checkpoint()
        pixels = frame.astype(np.float32) / 255
        histogram = np.bincount(frame.ravel() // 16, minlength=16) / frame.size
        exposure = 1 - float(np.mean((frame < 16) | (frame > 242)))
        sharpness = np.mean(np.abs(
            4 * pixels[1:-1, 1:-1] - pixels[1:-1, :-2] - pixels[1:-1, 2:]
            - pixels[:-2, 1:-1] - pixels[2:, 1:-1]
        ))
        thumbnail = pixels[:88, :153].reshape(8, 11, 9, 17).mean(axis=(1, 3))
        bits = np.packbits(thumbnail[:, 1:] > thumbnail[:, :-1])
        difference = scene_change = 0.0
        optical = None
        interval = 0.0
        if previous is not None:
            last_timestamp, last_frame, last_pixels, last_histogram = previous
            interval = (timestamp - last_timestamp) / 1000
            difference = float(np.mean(np.abs(pixels - last_pixels)))
            scene_change = float(np.abs(histogram - last_histogram).sum() / 2)
            if 0 < interval <= 2.5 and scene_change < .45 and difference > .007:
                optical = _optical_motion(cv2, last_frame, frame)
        observations.append({
            "time_ms": timestamp, "exposure": exposure, "sharpness": float(sharpness),
            "difference": difference, "histogram_change": scene_change,
            "interval_s": interval, "optical": optical,
            "fingerprint": int.from_bytes(bits.tobytes(), "big"), "average_light": float(pixels.mean()),
        })
        previous = timestamp, frame, pixels, histogram
    return observations


def _windows(observations: list[dict], duration_ms: int, step_ms: int) -> list[tuple[int, int]]:
    """Prefer visual changes and cover continuous takes with overlapping windows."""
    shortest = max(2400, step_ms * 3, (duration_ms + _MAX_SEGMENTS - 1) // _MAX_SEGMENTS)
    longest = shortest * 3
    boundaries = [0]
    previous_motion = 0.0
    for sample in observations:
        position = sample["time_ms"]
        elapsed = position - boundaries[-1]
        motion = sample["difference"]
        change = (sample["histogram_change"] > .23 and motion > .08
                  or abs(motion - previous_motion) > .12)
        if elapsed >= longest or (elapsed >= shortest and change):
            boundaries.append(position)
        previous_motion = motion
    if len(boundaries) > 1 and duration_ms - boundaries[-1] < shortest // 2:
        boundaries.pop()
    boundaries.append(duration_ms)
    overlap = min(shortest // 4, 550)
    return [
        (max(0, start - overlap), min(duration_ms, end + overlap))
        for start, end in pairwise(boundaries)
    ]


def _segment(start: int, end: int, samples: list[dict], weights: tuple[float, ...]) -> dict:
    exposure = sum(sample["exposure"] for sample in samples) / len(samples)
    sharpness = min(1.0, sum(sample["sharpness"] for sample in samples) / len(samples) / .12)
    differences = [sample["difference"] for sample in samples if sample["interval_s"] > 0]
    motion = float(np.percentile(differences, 75)) if differences else 0.0
    novelty = max(sample["histogram_change"] for sample in samples)
    similarity = float(np.mean(np.asarray(differences) < .012)) if differences else 1.0
    tracked_motion = [
        sample["optical"] for sample in samples
        if sample["optical"] is not None and sample["optical"][2] >= .55
    ]
    roll = max((motion[1] for motion in tracked_motion), default=0.0)
    translation = max((motion[0] for motion in tracked_motion), default=0.0)
    evidence = {
        "samples": len(samples), "exposure": round(exposure, 4), "edge_sharpness": round(sharpness, 4),
        "frame_change": round(motion, 4), "histogram_change": round(novelty, 4),
        "similar_frame_fraction": round(similarity, 4), "max_estimated_roll_deg": round(roll, 2),
        "estimated_max_translation_proxy_px": round(translation, 2),
        "observed_at_ms": max(samples, key=lambda sample: sample["difference"])["time_ms"],
    }
    if len(samples) >= 3:
        three = (samples[0], samples[len(samples) // 2], samples[-1])
        evidence["comparison_signature"] = {
            "hashes": [f"{item['fingerprint']:016x}" for item in three],
            "light": [round(item["average_light"], 3) for item in three],
            "sample_range_ms": [start, end],
        }
    scores = (min(1.0, motion / .22), exposure, sharpness, min(1.0, novelty / .38))
    score = sum(weight * value for weight, value in zip(weights, scores)) * (1 - .58 * similarity)
    if len(samples) < 2:
        label, rationale = "sparse_sample", "Only one frame was sampled in this range."
    elif roll >= 9:
        label, rationale = "roll_candidate", "Tracked image features show global rotation."
    elif novelty > .30 and motion > .10:
        label, rationale = "scenery_change_candidate", "Brightness distribution and image features changed."
    elif similarity >= .65:
        label, rationale = "stationary_or_repetitive", "Several adjacent samples look similar."
    elif motion >= .12:
        label, rationale = "high_motion", "Image features changed rapidly between samples."
    else:
        label, rationale = "steady_footage", "Sampled frames changed gradually."
    return {
        "source_start_ms": start, "source_end_ms": end, "score": round(score * 100, 2),
        "confidence": round(min(.80, .20 + .065 * len(samples)), 2), "label": label,
        "rationale": rationale, "evidence": evidence,
    }


def _validated_ranges(ranges: list[tuple[int, int]] | None, duration_ms: int) -> list[tuple[int, int]]:
    selected = sorted(ranges or [])
    if len(selected) > 50:
        raise ValueError("A highlight request may include up to 50 ranges of each kind")
    previous_end = 0
    for start, end in selected:
        if (type(start) is not int or type(end) is not int
                or not previous_end <= start < end <= duration_ms):
            raise ValueError("Highlight ranges must be ordered, non-overlapping and within the media")
        previous_end = end
    return selected


def _subtract(start: int, end: int, blocked: list[tuple[int, int]]) -> list[tuple[int, int]]:
    available = []
    for left, right in sorted(blocked):
        if start >= end or left >= end:
            break
        if right <= start:
            continue
        if left > start:
            available.append((start, left))
        start = max(start, right)
    if start < end:
        available.append((start, end))
    return available


def _choose_highlights(
    segments: list[dict], target_ms: int, must_keep: list[tuple[int, int]],
    reject: list[tuple[int, int]], chronological: bool,
) -> list[dict]:
    """Resolve overlap and exclusions in source time before laying out clean output ranges."""
    remaining = target_ms - sum(end - start for start, end in must_keep)
    selected = [
        {
            "source_start_ms": start, "source_end_ms": end, "score": None, "confidence": None,
            "label": "must_keep", "rationale": "Kept at the user's request.", "evidence": {},
        }
        for start, end in must_keep
    ]
    blocked = [*must_keep, *reject]
    candidates = sorted(
        (segment for segment in segments if "near_duplicate_of_ms" not in segment["evidence"]),
        key=lambda candidate: (-candidate["score"], candidate["source_start_ms"]),
    )
    for candidate in candidates:
        checkpoint()
        if remaining <= 0:
            break
        start, end = candidate["source_start_ms"], candidate["source_end_ms"]
        intervals = _subtract(start, end, blocked)
        pivot = candidate["evidence"]["observed_at_ms"]
        for left, right in sorted(intervals, key=lambda interval: (-interval[1] + interval[0], interval[0])):
            length = min(right - left, remaining)
            if length < min(remaining, 750):
                continue
            clip_start = min(max(left, pivot - length // 2), right - length)
            clip_end = clip_start + length
            selected.append({**candidate, "candidate_id": candidate_id(candidate),
                             "source_start_ms": clip_start, "source_end_ms": clip_end})
            blocked.append((clip_start, clip_end))
            remaining -= length
            if remaining <= 0:
                break
    if chronological:
        selected.sort(key=lambda item: item["source_start_ms"])
    next_start = 0
    for item in selected:
        item["output_start_ms"] = next_start
        next_start += item["source_end_ms"] - item["source_start_ms"]
        item["output_end_ms"] = next_start
    return selected


def candidate_id(segment: dict) -> str:
    """Stable identifier for an analyzed source range, independent of its rank."""
    return f"segment-{segment['source_start_ms']}-{segment['source_end_ms']}"


def apply_vision(report: dict, review: dict) -> dict:
    """Re-run source range selection using bounded, confidence-weighted visual evidence."""
    result = {**report, "vision": review}
    if review.get("state") != "observed":
        return result

    by_id = {candidate_id(segment): segment for segment in report["segments"]}
    measured = {}
    for item in review["observations"]:
        key = item.get("candidate_id")
        if key not in by_id or key in measured:
            return {**report, "vision": {"state": "unavailable", "reason": "Visual review returned invalid candidate IDs."}}
        candidate = by_id[key]
        values = [item.get(field) for field in ("salience", "visual_quality", "confidence")]
        timestamps = item.get("sampled_source_ms") or []
        if (any(type(value) not in {int, float} or not 0 <= value <= 1 for value in values)
                or not timestamps or any(type(moment) is not int or not
                    candidate["source_start_ms"] <= moment < candidate["source_end_ms"] for moment in timestamps)):
            return {**report, "vision": {"state": "unavailable", "reason": "Visual review returned invalid sample evidence."}}
        measured[key] = item

    adjustments = []
    ranked = []
    for key, candidate in by_id.items():
        item = measured.get(key)
        if item is None or item["confidence"] < .55:
            ranked.append(candidate)
            continue
        visual_score = 100 * (.75 * item["salience"] + .25 * item["visual_quality"])
        weight = .45 * item["confidence"]
        score = round(candidate["score"] * (1 - weight) + visual_score * weight, 2)
        evidence = {**item, "rule_score": candidate["score"], "visual_weight": round(weight, 4), "combined_score": score}
        adjustments.append(evidence)
        ranked.append({**candidate, "score": score, "evidence": {**candidate["evidence"], "vision": evidence}})

    if not adjustments:
        return {**result, "vision": {**review, "selection": {"state": "below_confidence_threshold", "adjustments": []}}}

    settings = report.get("selection_constraints", {})
    selected = _choose_highlights(ranked, report["target_ms"],
                                  [tuple(item) for item in settings.get("must_keep", [])],
                                  [tuple(item) for item in settings.get("reject", [])],
                                  settings.get("chronological", True))
    previous = report["highlights"]
    previous_ranges = [(row["source_start_ms"], row["source_end_ms"]) for row in previous]
    selected_ranges = [(row["source_start_ms"], row["source_end_ms"]) for row in selected]
    return {**result, "segments": ranked, "highlights": selected, "rule_highlights": previous,
            "vision": {**review, "selection": {"state": "reranked", "changed": selected_ranges != previous_ranges,
                                               "adjustments": adjustments}}}


def _near_duplicate(before: list[dict], after: list[dict]) -> bool:
    if len(before) < 3 or len(after) < 3:
        return False
    left = (before[0], before[len(before) // 2], before[-1])
    right = (after[0], after[len(after) // 2], after[-1])
    return all(
        (a["fingerprint"] ^ b["fingerprint"]).bit_count() <= 5
        and abs(a["average_light"] - b["average_light"]) <= .035
        for a, b in zip(left, right)
    )


def analyze(
    source: Path, duration_ms: int, *, input_args: list[str], style: str = "cinematic",
    target_ms: int = 30_000, must_keep: list[tuple[int, int]] | None = None,
    reject: list[tuple[int, int]] | None = None, chronological: bool = True,
    progress: Callable[[float], None] | None = None, weights: dict[str, float] | None = None,
) -> dict:
    """Rank silent or audible video ranges using decoded visual evidence and optional CPU optical flow."""
    if not 0 < duration_ms <= 7 * 24 * 60 * 60 * 1000 or not 0 < target_ms <= 60 * 60 * 1000:
        raise ValueError("Visual analysis requires a valid duration and highlight budget")
    if style not in _WEIGHTS:
        raise ValueError("Unknown visual analysis style")
    scoring_weights = _WEIGHTS[style]
    if weights is not None:
        axes = ("motion", "exposure", "sharpness", "novelty")
        if (set(weights) != set(axes) or any(not 0 <= value <= 100 for value in weights.values())
                or sum(weights.values()) == 0):
            raise ValueError("Supply non-negative motion, exposure, sharpness and novelty weights")
        scoring_weights = tuple(weights[axis] / sum(weights.values()) for axis in axes)
    keep = _validated_ranges(must_keep, duration_ms)
    excluded = _validated_ranges(reject, duration_ms)
    if sum(end - start for start, end in keep) > target_ms:
        raise ValueError("Must-keep ranges exceed the output duration budget")
    if any(left < end and right > start for start, end in keep for left, right in excluded):
        raise ValueError("Must-keep and rejected ranges overlap")

    try:
        cv2 = import_module("cv2")
    except ImportError:
        cv2 = None
    began = monotonic()
    step_ms = max(800, (duration_ms + _MAX_SAMPLES - 1) // _MAX_SAMPLES)
    frames = _sample_frames(
        source, input_args, start_ms=0, end_ms=duration_ms, step_ms=step_ms,
        max_frames=_MAX_SAMPLES, timeout=180,
    )
    if not frames:
        raise ValueError("Visual analysis requires a decodable video stream")
    observations = _measure(frames, cv2)
    if progress:
        progress(.50)
    segments = []
    last_samples: list[dict] = []
    last_unique: dict | None = None
    for start, end in _windows(observations, duration_ms, step_ms):
        samples = [item for item in observations if start <= item["time_ms"] < end]
        if not samples:
            continue
        segment = _segment(start, end, samples, scoring_weights)
        stationary = segment["label"] == "stationary_or_repetitive"
        if stationary and last_unique is not None and _near_duplicate(last_samples, samples):
            segment["evidence"]["near_duplicate_of_ms"] = last_unique["source_start_ms"]
            segment["rationale"] = "A previous adjacent range has similar stationary frames."
        else:
            last_unique = segment if stationary else None
            last_samples = samples
        segments.append(segment)

    dense_count = 0
    dense_samples = 0
    dense_order = sorted(
        (index for index, item in enumerate(segments) if "near_duplicate_of_ms" not in item["evidence"]),
        key=lambda index: -segments[index]["score"],
    )[:_MAX_DENSE_WINDOWS]
    dense_errors = 0
    for completed, index in enumerate(dense_order, start=1):
        checkpoint()
        segment = segments[index]
        pivot = segment["evidence"]["observed_at_ms"]
        start = max(segment["source_start_ms"], pivot - 1350)
        end = min(segment["source_end_ms"], pivot + 1350)
        time_left = 210 - (monotonic() - began)
        if time_left <= 0:
            break
        try:
            detail = _sample_frames(
                source, input_args, start_ms=start, end_ms=end, step_ms=200,
                max_frames=16, timeout=min(time_left, 12),
            )
        except RuntimeError:
            dense_errors += 1
            continue
        if len(detail) >= 3:
            refined = _segment(start, end, _measure(detail, cv2), scoring_weights)
            segment["evidence"]["dense_window"] = {
                "start_ms": start, "end_ms": end, **refined["evidence"],
            }
            if refined["label"] == "roll_candidate":
                for key in ("label", "rationale", "confidence"):
                    segment[key] = refined[key]
            dense_count += 1
            dense_samples += len(detail)
        if progress:
            progress(.50 + .45 * (completed / len(dense_order)))

    highlights = _choose_highlights(segments, target_ms, keep, excluded, chronological)
    if progress:
        progress(1.0)
    return {
        "duration_ms": duration_ms, "style": style, "target_ms": target_ms,
        "segments": segments, "highlights": highlights,
        "selection_constraints": {"must_keep": keep, "reject": excluded, "chronological": chronological},
        "sampling": {
            "frame_count": len(frames), "coarse_min_interval_ms": step_ms,
            "dense_windows": dense_count, "dense_frame_count": dense_samples,
            "dense_windows_unavailable": dense_errors,
            "dense_min_interval_ms": 200, "optical_flow": cv2 is not None,
            "elapsed_seconds": round(monotonic() - began, 3),
        },
        "limitations": [
            "Rule-based estimates use sampled image changes. Semantic maneuver labels require vision or telemetry.",
            "Stationary near-duplicates are suppressed using local image fingerprints. Cross-flight deduplication is unavailable.",
            "Scores rank this footage. They do not measure human editorial quality or physical flight data.",
        ],
    }


def analyze_beats(
    source: Path, duration_ms: int, *, input_args: list[str],
    progress: Callable[[float], None] | None = None,
) -> dict:
    """Measure onset candidates and a rough periodic tempo from local audio."""
    if not 0 < duration_ms <= 30 * 60 * 1000:
        raise ValueError("Beat analysis supports up to 30 minutes per audio asset")
    began = monotonic()
    sample_rate = 8000
    with TemporaryDirectory(prefix="sutramotion-audio-") as directory:
        raw = Path(directory) / "mono.f32"
        run_ffmpeg([
            "-nostdin", "-xerror", "-loglevel", "error", *input_args, "-threads", "2", "-i", str(source),
            "-map", "0:a:0", "-sn", "-dn", "-vn", "-t", f"{duration_ms / 1000:.3f}",
            "-ac", "1", "-ar", str(sample_rate), "-c:a", "pcm_f32le", "-f", "f32le", str(raw),
        ], timeout=90)
        if raw.stat().st_size > (duration_ms * sample_rate // 1000 + sample_rate) * 4:
            raise RuntimeError("FFmpeg returned more audio samples than requested")
        samples = np.fromfile(raw, dtype="<f4")
    if progress:
        progress(.45)

    width, hop = 512, 80
    window = np.hanning(width)
    previous = np.zeros(width // 2 + 1)
    count = max(0, (len(samples) - width) // hop + 1)
    flux = np.zeros(count)
    if count:
        blocks = np.lib.stride_tricks.sliding_window_view(samples, width)[::hop]
        for start in range(0, count, 512):
            checkpoint()
            end = min(count, start + 512)
            spectra = np.log1p(np.abs(np.fft.rfft(blocks[start:end] * window)))
            changes = np.diff(spectra, axis=0, prepend=previous[None, :])
            flux[start:end] = np.mean(np.maximum(changes, 0), axis=1)
            previous = spectra[-1]
    candidates: list[dict] = []
    tempo_bpm = None
    tempo_confidence = None
    if len(flux) > 2 and np.max(flux) > 1e-5:
        threshold = max(np.percentile(flux, 90), np.max(flux) * .055)
        peaks = np.flatnonzero((flux[1:-1] > flux[:-2]) & (flux[1:-1] >= flux[2:]) & (flux[1:-1] > threshold)) + 1
        kept: list[int] = []
        for peak in peaks:
            if kept and peak - kept[-1] < 14:
                if flux[peak] > flux[kept[-1]]:
                    kept[-1] = int(peak)
                continue
            kept.append(int(peak))
        peak_strength = float(np.max(flux))
        candidates = [
            {
                "time_ms": round((index * hop + width / 2) * 1000 / sample_rate),
                "strength": round(float(flux[index] / peak_strength), 4),
            }
            for index in kept[:5000]
        ]
        if len(kept) >= 4 and len(flux) >= 400:
            signal = np.zeros(len(flux))
            signal[kept] = flux[kept]
            # Correlate a softly quantized peak train to tolerate natural timing variations.
            signal = np.convolve(signal, np.array([.2, .65, 1.0, .65, .2]), mode="same")
            norm = float(signal @ signal)
            lags = range(30, 121)
            transform_size = 1 << (2 * len(signal) - 1).bit_length()
            spectrum = np.fft.rfft(signal, n=transform_size)
            correlations = np.fft.irfft(spectrum * spectrum.conj(), n=transform_size)
            periodicity = correlations[lags.start:lags.stop] / norm
            best = max(periodicity)
            if best >= .22:
                lag = next(lag for lag, score in zip(lags, periodicity) if score >= best * .90)
                tempo_bpm = round(60 * sample_rate / (lag * hop), 1)
                tempo_confidence = round(best, 3)
    if progress:
        progress(1.0)
    return {
        "duration_ms": round(len(samples) * 1000 / sample_rate), "onsets": candidates,
        "estimated_bpm": tempo_bpm, "periodicity": tempo_confidence,
        "elapsed_seconds": round(monotonic() - began, 3),
        "method": "spectral_flux", "sample_rate_hz": sample_rate,
    }

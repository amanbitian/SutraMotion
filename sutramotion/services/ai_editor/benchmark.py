"""Reproducible CPU motion baseline with optional hand-labeled intervals."""
from __future__ import annotations

from pathlib import Path
from time import perf_counter

from sutramotion.services.ai_editor.analysis import analyze
from sutramotion.services.ai_editor.media import inspect, safe_input, sha256


def union(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for left, right in sorted(intervals):
        if merged and left <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], right))
        else:
            merged.append((left, right))
    return merged


def measure(source: Path, *, target_ms: int, style: str, labels: list[list[int]] | None = None) -> dict:
    start = perf_counter()
    metadata = inspect(source)
    if metadata["kind"] != "video":
        raise ValueError("Benchmark requires a video source")
    duration = metadata["duration_ms"]
    if labels is not None and (not isinstance(labels, list) or len(labels) > 500 or any(
        not isinstance(pair, list) or len(pair) != 2 or any(type(value) is not int for value in pair)
        or not 0 <= pair[0] < pair[1] <= duration for pair in labels
    )):
        raise ValueError("Labels must be up to 500 ordered source intervals in milliseconds")
    probed = perf_counter()
    report = analyze(source, duration, input_args=safe_input(source), style=style, target_ms=min(duration, target_ms))
    analyzed = perf_counter()
    result = {"backend": "cpu-rule-analysis", "source_sha256": sha256(source), "duration_ms": duration,
              "style": style, "target_ms": target_ms, "sampling": report["sampling"], "highlights": report["highlights"],
              "timing_seconds": {"probe": round(probed - start, 4), "analyze": round(analyzed - probed, 4)}}
    if labels is not None:
        truth = union([tuple(pair) for pair in labels])
        selected = union([(item["source_start_ms"], item["source_end_ms"]) for item in report["highlights"]])
        hits = sum(max(0, min(end, right) - max(start, left)) for start, end in selected for left, right in truth)
        expected, chosen = (sum(right - left for left, right in ranges) for ranges in (truth, selected))
        result["label_metrics"] = {"overlap_ms": hits, "labeled_ms": expected, "selected_ms": chosen,
                                   "time_precision": round(hits / chosen, 4) if chosen else None,
                                   "time_recall": round(hits / expected, 4) if expected else None}
    return result

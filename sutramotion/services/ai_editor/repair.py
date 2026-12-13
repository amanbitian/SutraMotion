"""Review a verified FFmpeg export and try one explicit gap repair on an isolated draft."""
from __future__ import annotations

from collections.abc import Callable
from math import ceil
from pathlib import Path

from pydantic import Field, model_validator

from sutramotion.jobs.cancellation import checkpoint
from sutramotion.jobs.worker import JobRejected
from sutramotion.services.ai_editor.assurance import inspect_output, uncovered_video
from sutramotion.services.ai_editor.media import sha256
from sutramotion.services.ai_editor.operations import Move, apply
from sutramotion.services.ai_editor.timeline import Strict, Timeline

MAX_REPAIR_TIMELINE_MS = 30 * 60 * 1000
# The renderer's dark slate background sits just above the generic black flag.
BACKGROUND_THRESHOLD = .09


class RepairPolicy(Strict):
    close_uncovered_video_gaps: bool = Field(False, strict=True)
    min_gap_ms: int = Field(400, strict=True, ge=350, le=2000)
    max_gap_ms: int = Field(2500, strict=True, ge=400, le=5000)
    max_total_gap_ms: int = Field(5000, strict=True, ge=400, le=10000)
    max_gaps: int = Field(2, strict=True, ge=1, le=4)

    @model_validator(mode="after")
    def bounds(self):
        if self.min_gap_ms > min(self.max_gap_ms, self.max_total_gap_ms):
            raise ValueError("The minimum gap must fit within both repair size limits")
        return self


def _checked_output(timeline: Timeline, path: Path, report: dict) -> None:
    tolerance = ceil(1000 / timeline.profile.fps) + 28
    media_duration = report.get("duration_ms")
    if (report.get("full_decode") is not True or type(report.get("has_audio")) is not bool
            or type(media_duration) is not int or abs(media_duration - timeline.duration_ms) > tolerance
            or report.get("range") != {"start_ms": 0, "end_ms": timeline.duration_ms}
            or (report.get("width"), report.get("height"), report.get("fps"))
            != (timeline.profile.width, timeline.profile.height, timeline.profile.fps)
            or not isinstance(report.get("source_checksums"), dict)
            or not path.is_file() or sha256(path) != report.get("sha256")):
        raise ValueError("Review requires a complete verified export that matches this timeline and checksum")


def _ineligible(timeline: Timeline, start: int, end: int, policy: RepairPolicy) -> str | None:
    if not 0 < start < end < timeline.duration_ms:
        return "Keeps the opening and ending as authored"
    if not policy.min_gap_ms <= end - start <= policy.max_gap_ms:
        return "Outside the permitted gap length"
    if any(start < marker.time_ms < end for marker in timeline.markers):
        return "Contains a timeline marker"
    for track in timeline.tracks:
        items = [*track.clips, *track.cues]
        if track.locked and any(item.end_ms > start for item in items):
            return f"Would shift items on locked track {track.name}"
        if any(item.start_ms < end and item.end_ms > start for item in items):
            return f"Intersects authored media or captions on {track.name}"
    return None


def _dark_evidence(report: dict, start: int, end: int) -> dict | None:
    middle = (start + end) // 2
    for entry in report.get("observations", []):
        if (entry["kind"] == "black" and entry["start_ms"] <= middle < entry["end_ms"]
                and min(end, entry["end_ms"]) - max(start, entry["start_ms"]) >= min(300, (end - start) // 2)):
            return entry
    return None


def _close_gaps(timeline: Timeline, assets: dict, gaps: list[tuple[int, int]]) -> Timeline:
    document = timeline.model_copy(deep=True)

    def shift(time_ms: int) -> int:
        return time_ms - sum(end - start for start, end in gaps if end <= time_ms)

    moves = []
    for track in document.tracks:
        track.cues = [cue.model_copy(update={"start_ms": shift(cue.start_ms), "end_ms": shift(cue.end_ms)})
                      for cue in track.cues]
        moves.extend(Move(op="move", clip_id=clip.id, start_ms=shift(clip.start_ms)) for clip in track.clips
                     if shift(clip.start_ms) != clip.start_ms)
    document.markers = [marker.model_copy(update={"time_ms": shift(marker.time_ms)}) for marker in document.markers]
    return apply(document, assets, moves)


def review_and_repair(timeline: Timeline, assets: dict, baseline_output: Path, baseline_manifest: dict,
                      render_draft: Callable[[Timeline], tuple[Path, dict]], *, policy: RepairPolicy) -> dict:
    """Return evidence and, after successful re-verification, an unsaved candidate timeline."""
    _checked_output(timeline, baseline_output, baseline_manifest)
    baseline_options = {"duration_ms": baseline_manifest["duration_ms"], "has_audio": baseline_manifest["has_audio"]}
    before = baseline_manifest.get("inspection") or inspect_output(baseline_output, timeline, **baseline_options)
    result = {"state": "review_only", "before": before, "after": None, "actions": [], "skipped": [], "attempts": 0,
              "reason": "Review only. Gap repair was not selected."}
    if not policy.close_uncovered_video_gaps:
        return result
    result.update(state="no_repair", reason="No internal video gap with confirmed dark output met the repair policy.")
    if timeline.duration_ms > MAX_REPAIR_TIMELINE_MS:
        return {**result, "reason": "Automatic gap repair supports timelines up to 30 minutes."}

    candidates: list[tuple[int, int]] = []
    skipped = result["skipped"]
    for start, end in uncovered_video(timeline):
        reason = _ineligible(timeline, start, end, policy)
        if reason:
            skipped.append({"start_ms": start, "end_ms": end, "reason": reason})
        else:
            candidates.append((start, end))
    if not candidates:
        return result

    # Prioritize timeline order and inspect no more than the configured repair count.
    reviewable = candidates[:policy.max_gaps]
    for start, end in candidates[policy.max_gaps:]:
        skipped.append({"start_ms": start, "end_ms": end, "reason": "Outside the bounded review count"})
    before = inspect_output(baseline_output, timeline, **baseline_options,
                            review_points=tuple((start + end) // 2 for start, end in reviewable),
                            background_threshold=BACKGROUND_THRESHOLD)
    result["before"] = before
    gaps, removed = [], 0
    for start, end in reviewable:
        evidence = _dark_evidence(before, start, end)
        if not evidence or removed + end - start > policy.max_total_gap_ms:
            reason = "No sampled dark output at the gap" if not evidence else "Exceeds the total repair time budget"
            skipped.append({"start_ms": start, "end_ms": end, "reason": reason})
            continue
        gaps.append((start, end))
        result["actions"].append({"kind": "close_uncovered_video_gap", "start_ms": start, "end_ms": end,
                                  "removed_ms": end - start, "candidate_join_ms": start - removed, "evidence": evidence})
        removed += end - start
    if not gaps:
        return result

    checkpoint()
    result["attempts"] = 1
    try:
        repaired = _close_gaps(timeline, assets, gaps)
        if (timeline.duration_ms - repaired.duration_ms != removed
                or sum(end - start for start, end in uncovered_video(repaired))
                != sum(end - start for start, end in uncovered_video(timeline)) - removed):
            raise ValueError("The proposed gap closure has an unexpected timing change")
        checkpoint()
        candidate_output, candidate_manifest = render_draft(repaired)
        checkpoint()
        if candidate_output.samefile(baseline_output):
            raise ValueError("Repair output must use a separate draft file")
        _checked_output(repaired, candidate_output, candidate_manifest)
        if (candidate_manifest["has_audio"] != baseline_manifest["has_audio"]
                or candidate_manifest["source_checksums"] != baseline_manifest["source_checksums"]):
            raise ValueError("Repair changed the delivered audio or source media")
        joins = tuple(action["candidate_join_ms"] for action in result["actions"])
        after = inspect_output(candidate_output, repaired, duration_ms=candidate_manifest["duration_ms"],
                               has_audio=candidate_manifest["has_audio"], review_points=joins,
                               background_threshold=BACKGROUND_THRESHOLD)
        result["after"] = after
        if not all(any(window["start_ms"] <= join < window["end_ms"] for window in after["sample_windows"]) for join in joins):
            raise ValueError("The repaired cut could not be sampled")
        if any(item["kind"] == "black" and item["start_ms"] < join - 100 and item["end_ms"] > join + 100
               for item in after["observations"] for join in joins):
            raise ValueError("A sampled dark interval still crosses a repaired cut")
    except (JobRejected, OSError, RuntimeError, ValueError) as exc:
        return {**result, "state": "rejected", "reason": f"The candidate did not pass verification: {exc}"}
    return {**result, "state": "repair_ready", "reason": "The candidate closed the selected gaps and passed verification.",
            "draft_timeline": repaired.model_dump(), "candidate_manifest": candidate_manifest}

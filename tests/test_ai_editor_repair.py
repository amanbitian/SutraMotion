from __future__ import annotations

import pytest

from sutramotion.jobs.cancellation import JobCancelled, cancellable
from sutramotion.jobs.worker import JobRejected
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services.ai_editor import media
from sutramotion.services.ai_editor.render import render
from sutramotion.services.ai_editor.repair import RepairPolicy, review_and_repair
from sutramotion.services.ai_editor.timeline import Clip, Cue, Marker, Profile, Timeline


@pytest.fixture(scope="module")
def review_assets(tmp_path_factory):
    folder = tmp_path_factory.mktemp("gap-repair")
    sources = {name: folder / name for name in ("red.mp4", "blue.mp4", "tone.wav")}
    for color in ("red", "blue"):
        run_ffmpeg(["-v", "error", "-f", "lavfi", "-i", f"color={color}:s=160x160:r=25:d=2",
                    "-c:v", "libx264", "-threads", "2", str(sources[f"{color}.mp4"])], timeout=25)
    run_ffmpeg(["-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
                str(sources["tone.wav"])], timeout=25)
    assets = {name.split(".")[0]: {**media.inspect(path), "filename": name, "sha256": media.sha256(path)}
              for name, path in sources.items()}
    return assets, sources


@pytest.fixture
def review_project(tmp_path, review_assets):
    assets, sources = review_assets
    timeline = Timeline(profile=Profile(width=160, height=160, fps=25))
    timeline.tracks[0].clips = [Clip(id="opening", asset_id="red", start_ms=0, source_out_ms=1000),
                               Clip(id="ending", asset_id="blue", start_ms=2000, source_out_ms=1000)]
    timeline.tracks[1].clips = [Clip(id="audio-after-cut", asset_id="tone", start_ms=2100, source_out_ms=700)]
    timeline.tracks[2].cues = [Cue(id="caption-after-cut", start_ms=2100, end_ms=2600, text="Next shot")]
    timeline.markers = [Marker(id="note-after-cut", time_ms=2500, label="Next shot")]

    def encode(edit, filename):
        path = tmp_path / filename
        report = render(edit, assets, lambda entry: sources[entry["filename"]], path, tmp_path / "cache", preview=False)
        return path, report

    return timeline, assets, encode


@pytest.mark.slow
def test_explicit_gap_repair_moves_synced_items_and_verifies_real_second_render(review_project):
    timeline, assets, encode = review_project
    baseline, manifest = encode(timeline, "original.mp4")
    first_checksum = media.sha256(baseline)
    calls = []

    def encode_candidate(candidate):
        calls.append(candidate)
        return encode(candidate, "repair.mp4")

    result = review_and_repair(timeline, assets, baseline, manifest, encode_candidate,
                               policy=RepairPolicy(close_uncovered_video_gaps=True))
    assert result["state"] == "repair_ready", result
    assert len(calls) == result["attempts"] == 1
    assert result["before"]["uncovered_video"] == [{"start_ms": 1000, "end_ms": 2000}]
    assert result["after"]["uncovered_video"] == []
    assert [(item["removed_ms"], item["candidate_join_ms"]) for item in result["actions"]] == [(1000, 1000)]
    assert result["candidate_manifest"]["full_decode"] and result["candidate_manifest"]["duration_ms"] == 2000
    draft = Timeline.model_validate(result["draft_timeline"])
    assert draft.tracks[0].clips[1].start_ms == 1000
    assert draft.tracks[1].clips[0].start_ms == 1100
    assert (draft.tracks[2].cues[0].start_ms, draft.tracks[2].cues[0].end_ms) == (1100, 1600)
    assert draft.markers[0].time_ms == 1500
    assert media.sha256(baseline) == first_checksum and timeline.duration_ms == 3000


@pytest.mark.slow
def test_review_default_and_locked_track_never_render_a_candidate(review_project):
    timeline, assets, encode = review_project
    baseline, manifest = encode(timeline, "original.mp4")

    def must_not_render(_candidate):
        pytest.fail("The review should finish without rendering a candidate")

    before = review_and_repair(timeline, assets, baseline, manifest, must_not_render, policy=RepairPolicy())
    assert before["state"] == "review_only" and before["attempts"] == 0
    timeline.tracks[1].locked = True
    locked = review_and_repair(timeline, assets, baseline, manifest, must_not_render,
                               policy=RepairPolicy(close_uncovered_video_gaps=True))
    assert locked["state"] == "no_repair" and "locked track" in locked["skipped"][0]["reason"]


@pytest.mark.slow
def test_gap_with_authored_audio_survives_explicit_video_repair(review_project):
    timeline, assets, encode = review_project
    timeline.tracks[1].clips = [Clip(id="soundtrack", asset_id="tone", start_ms=500, source_out_ms=2000)]
    baseline, manifest = encode(timeline, "original.mp4")

    def must_not_render(_candidate):
        pytest.fail("The repair would remove authored audio")

    result = review_and_repair(timeline, assets, baseline, manifest, must_not_render,
                               policy=RepairPolicy(close_uncovered_video_gaps=True))
    assert result["state"] == "no_repair" and result["attempts"] == 0
    assert "Intersects authored media" in result["skipped"][0]["reason"]


@pytest.mark.slow
def test_bad_candidate_is_rejected_once_and_cancel_is_propagated(review_project):
    timeline, assets, encode = review_project
    baseline, manifest = encode(timeline, "original.mp4")
    policy = RepairPolicy(close_uncovered_video_gaps=True)
    calls = []

    def bad_candidate(candidate):
        calls.append(candidate)
        raise JobRejected("synthetic QC failure")

    rejected = review_and_repair(timeline, assets, baseline, manifest, bad_candidate, policy=policy)
    assert len(calls) == 1 and rejected["state"] == "rejected" and "draft_timeline" not in rejected
    assert "synthetic QC failure" in rejected["reason"]

    def cancel_render(candidate):
        calls.append(candidate)
        return baseline, manifest

    with cancellable(lambda: len(calls) == 2), pytest.raises(JobCancelled):
        review_and_repair(timeline, assets, baseline, manifest, cancel_render, policy=policy)


def test_export_provenance_is_required_before_review(review_project):
    timeline, assets, encode = review_project
    baseline, manifest = encode(timeline, "original.mp4")
    manifest["sha256"] = "0123456789"
    with pytest.raises(ValueError, match="checksum"):
        review_and_repair(timeline, assets, baseline, manifest, lambda edit: encode(edit, "unused.mp4"),
                          policy=RepairPolicy(close_uncovered_video_gaps=True))


def test_repair_policy_requires_boolean_opt_in_and_coherent_bounds():
    with pytest.raises(ValueError, match="valid boolean"):
        RepairPolicy.model_validate({"close_uncovered_video_gaps": "yes"})
    with pytest.raises(ValueError, match="minimum gap"):
        RepairPolicy(min_gap_ms=800, max_gap_ms=700)

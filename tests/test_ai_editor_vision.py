import base64
import json
import shutil
from io import BytesIO

import pytest
from PIL import Image

from sutramotion.jobs.cancellation import JobCancelled, cancellable
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services.ai_editor import analysis, vision


def _segment(start, end, score):
    return {"source_start_ms": start, "source_end_ms": end, "score": score,
            "label": "steady_footage", "confidence": .8,
            "evidence": {"observed_at_ms": (start + end) // 2}}


def _report(*, keep=(), reject=(), chronological=True):
    segments = [_segment(0, 4000, 70), _segment(4000, 8000, 60)]
    # Round-trip through JSON as worker snapshots do.
    return json.loads(json.dumps({"duration_ms": 8000, "target_ms": 3000, "style": "cinematic", "segments": segments,
                                  "selection_constraints": {"must_keep": keep, "reject": reject, "chronological": chronological},
                                  "highlights": analysis._choose_highlights(segments, 3000, keep, reject, chronological)}))


def _observe(segment, salience, confidence=.95):
    return {"candidate_id": analysis.candidate_id(segment), "sampled_source_ms": [vision._center(segment)],
            "salience": salience, "visual_quality": salience, "confidence": confidence,
            "observation": "Synthetic editorial score."}


@pytest.mark.slow
def test_vision_reads_real_frames_and_replaces_a_rule_only_highlight(tmp_path, monkeypatch):
    if shutil.which("ffmpeg") is None:
        pytest.skip("Requires FFmpeg to generate and decode the two-shot vision fixture")
    source = tmp_path / "flight.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "color=c=red:s=192x108:r=24:d=4",
                "-f", "lavfi", "-i", "color=c=blue:s=192x108:r=24:d=4",
                "-filter_complex", "concat=n=2:v=1:a=0", "-c:v", "libx264", "-threads", "2", str(source)], timeout=20)
    monkeypatch.setenv("SUTRAMOTION_EDITOR_VISION_MODEL", "fake-local-vision")
    monkeypatch.setattr(vision.gateway, "status", lambda: {"connected": True, "models": [{"id": "fake-local-vision"}]})
    sampled = {}

    def rate(provider, messages, schema, **kwargs):
        assert provider.model == "fake-local-vision" and kwargs["role"] == "editor-vision"
        content = messages[-1]["content"]
        for annotation, image in zip(content[1::2], content[2::2], strict=True):
            label = json.loads(annotation["text"])
            jpeg = base64.b64decode(image["image_url"]["url"].split(",", 1)[1])
            with Image.open(BytesIO(jpeg)) as frame:
                red, _, blue = frame.convert("RGB").getpixel((0, 0))
            assert (red > blue) == (label["source_ms"] < 4000)
            sampled.setdefault(label["candidate_id"], []).append(label["frame_id"])
        return json.dumps({"observations": [{"candidate_id": key, "frame_ids": labels,
                            "observation": "A clean blue frame" if key.startswith("segment-4000-") else "Flat red frame",
                            "salience": .98 if key.startswith("segment-4000-") else .05,
                            "visual_quality": .75, "confidence": .95} for key, labels in sampled.items()]})

    monkeypatch.setattr(vision, "request_structured", rate)
    report = _report()
    review = vision.observe(source, tmp_path, report, limit=2, brief="Choose the more visually interesting shot.")
    revised = analysis.apply_vision(report, review)
    assert {key: len(frames) for key, frames in sampled.items()} == {"segment-0-4000": 2, "segment-4000-8000": 2}
    assert revised["vision"]["selection"]["changed"]
    assert revised["rule_highlights"][0]["source_end_ms"] <= 4000
    assert revised["highlights"][0]["source_start_ms"] >= 4000
    assert revised["highlights"][0]["output_end_ms"] == 3000
    assert revised["highlights"][0]["evidence"]["vision"]["rule_score"] == 60


def test_reranking_preserves_manual_ranges_and_edit_order():
    report = _report(keep=[(400, 900)], reject=[(5400, 7400)], chronological=False)
    revision = analysis.apply_vision(report, {"state": "observed", "observations": [_observe(report["segments"][1], 1)]})
    assert revision["highlights"][0]["label"] == "must_keep"
    assert revision["highlights"][1]["source_start_ms"] >= 4000
    assert all(item["source_end_ms"] <= 5400 or item["source_start_ms"] >= 7400 for item in revision["highlights"])
    assert revision["highlights"][-1]["output_end_ms"] == 3000


def test_low_confidence_and_implausible_evidence_preserve_rules():
    report = _report()
    second = report["segments"][1]
    uncertain = analysis.apply_vision(report, {"state": "observed", "observations": [_observe(second, 1, .2)]})
    assert uncertain["highlights"] == report["highlights"]
    assert uncertain["vision"]["selection"]["state"] == "below_confidence_threshold"
    impossible = analysis.apply_vision(report, {"state": "observed",
                                               "observations": [{**_observe(second, 1), "sampled_source_ms": [2000]}]})
    assert impossible["highlights"] == report["highlights"]
    assert impossible["vision"]["state"] == "unavailable"


def test_cross_candidate_frame_reference_rejects_provider_response(tmp_path, monkeypatch):
    monkeypatch.setenv("SUTRAMOTION_EDITOR_VISION_MODEL", "test-vision")
    monkeypatch.setattr(vision.gateway, "status", lambda: {"connected": True, "models": [{"id": "test-vision"}]})
    monkeypatch.setattr(vision, "sample_frame", lambda path, image, start, end, moment, timeout: (moment, "sample"))
    monkeypatch.setattr(vision, "request_structured", lambda *args, **kwargs: json.dumps({"observations": [
        {"candidate_id": "segment-0-4000", "frame_ids": ["segment-4000-8000-f1"], "observation": "Invalid evidence",
         "salience": 1, "visual_quality": 1, "confidence": 1}
    ]}))
    report = _report()
    revision = analysis.apply_vision(report, vision.observe(tmp_path / "fixture.mp4", tmp_path, report))
    assert revision["vision"]["state"] == "unavailable"
    assert revision["highlights"] == report["highlights"]


def test_failed_frame_decode_preserves_rules_and_does_not_call_model(tmp_path, monkeypatch):
    monkeypatch.setenv("SUTRAMOTION_EDITOR_VISION_MODEL", "test-vision")
    monkeypatch.setattr(vision.gateway, "status", lambda: {"connected": True, "models": [{"id": "test-vision"}]})
    monkeypatch.setattr(vision, "request_structured", lambda *args, **kwargs: pytest.fail("No images were decoded"))
    report = _report()
    missing = tmp_path / "missing.mp4"
    revision = analysis.apply_vision(report, vision.observe(missing, tmp_path, report))
    assert revision["vision"]["state"] == "unavailable"
    assert "no decodable frames" in revision["vision"]["reason"]
    assert revision["highlights"] == report["highlights"]
    with cancellable(lambda: True), pytest.raises(JobCancelled):
        vision.observe(missing, tmp_path, report)

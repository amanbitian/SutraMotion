import shutil
from itertools import pairwise
from pathlib import Path

import pytest

from sutramotion.jobs.cancellation import JobCancelled, cancellable
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services.ai_editor import analysis
from sutramotion.services.ai_editor.analysis import analyze, analyze_beats
from sutramotion.services.ai_editor.telemetry import align_telemetry, read_telemetry

_MP4_INPUT = ["-protocol_whitelist", "file", "-f", "mov", "-enable_drefs", "0"]


@pytest.fixture(scope="module")
def silent_motion(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if shutil.which("ffmpeg") is None:
        pytest.skip("FFmpeg is required for the real visual analysis fixture")
    path = tmp_path_factory.mktemp("silent-motion") / "flight.mp4"
    run_ffmpeg([
        "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24:duration=12",
        "-vf", "rotate=0.4*sin(t):ow=iw:oh=ih", "-an", "-c:v", "libx264", "-threads", "2", str(path),
    ], timeout=20)
    return path


def test_silent_motion_analysis_has_decoded_evidence_and_bounded_timeline(silent_motion):
    progress = []
    report = analyze(
        silent_motion, 12_000, input_args=_MP4_INPUT, style="freestyle", target_ms=5_000,
        must_keep=[(100, 800)], reject=[(3200, 4400)], progress=progress.append,
    )
    assert report["sampling"]["frame_count"] > 6
    assert 1 <= report["sampling"]["dense_windows"] <= 8
    assert all(0 <= row["score"] <= 100 for row in report["segments"])
    assert all(row["evidence"]["samples"] for row in report["segments"])
    selected = report["highlights"]
    assert any(row["label"] == "must_keep" for row in selected)
    assert all(row["source_end_ms"] <= 3200 or row["source_start_ms"] >= 4400 for row in selected)
    assert selected[0]["output_start_ms"] == 0
    assert selected[-1]["output_end_ms"] == 5000
    for current, following in pairwise(selected):
        assert current["source_end_ms"] <= following["source_start_ms"]
        assert current["output_end_ms"] == following["output_start_ms"]
    assert sorted(progress) == progress and progress[-1] == 1


def test_analysis_rejects_conflicting_ranges_before_decode(tmp_path):
    with pytest.raises(ValueError, match="overlap"):
        analyze(
            tmp_path / "missing.mp4", 3000, input_args=_MP4_INPUT,
            must_keep=[(0, 1500)], reject=[(1499, 3000)],
        )


def test_analysis_observes_queue_cancellation(silent_motion):
    with cancellable(lambda: True), pytest.raises(JobCancelled):
        analyze(silent_motion, 12_000, input_args=_MP4_INPUT)


def test_silent_analysis_works_without_opencv(silent_motion, monkeypatch):
    def unavailable(module):
        raise ImportError(module)

    monkeypatch.setattr(analysis, "import_module", unavailable)
    report = analyze(silent_motion, 12_000, input_args=_MP4_INPUT, target_ms=3_000)
    assert not report["sampling"]["optical_flow"]
    assert report["highlights"]
    assert all(segment["label"] != "roll_candidate" for segment in report["segments"])


def test_repeated_stationary_windows_are_excluded_from_automatic_highlights(tmp_path, silent_motion):
    path = tmp_path / "stationary.mp4"
    run_ffmpeg([
        "-f", "lavfi", "-i", "color=blue:size=160x90:rate=5:duration=31",
        "-c:v", "libx264", "-threads", "2", str(path),
    ], timeout=15)
    report = analyze(path, 31_000, input_args=_MP4_INPUT, target_ms=25_000)
    assert len(report["segments"]) > 1
    assert any("near_duplicate_of_ms" in segment["evidence"] for segment in report["segments"])
    assert all("near_duplicate_of_ms" not in item["evidence"] for item in report["highlights"])


def test_beat_analysis_finds_synthetic_onsets(tmp_path, silent_motion):
    path = tmp_path / "beats.wav"
    run_ffmpeg([
        "-f", "lavfi", "-i", "aevalsrc=if(lt(mod(t\\,0.5)\\,0.07)\\,sin(2*PI*660*t)*0.4\\,0):s=8000:d=7",
        "-c:a", "pcm_s16le", str(path),
    ], timeout=20)
    report = analyze_beats(path, 7000, input_args=["-protocol_whitelist", "file", "-f", "wav"])
    assert report["duration_ms"] == 7000
    assert report["estimated_bpm"] == pytest.approx(120, abs=5)
    assert all(
        any(abs(event["time_ms"] - expected) < 60 for event in report["onsets"])
        for expected in range(500, 7000, 500)
    )


def test_csv_telemetry_alignment_preserves_measurements_and_hides_location(tmp_path):
    log = tmp_path / "flight.csv"
    log.write_text(
        '"time (us)",gyro_z_dps,latitude,longitude\n'
        '501000,5,12.3312,67.8811\n1501000,10,12.3315,67.8815\n2501000,20,12.3318,67.8819\n',
        encoding="utf-8",
    )
    report = read_telemetry(log)
    assert not report["precise_location_included"]
    assert report["records"][0] == {"time_ms": 0, "gyro_z_dps": 5}
    aligned = align_telemetry(report, video_duration_ms=3100, anchors=((0, 750), (2000, 2770)))
    assert [row["source_time_ms"] for row in aligned["records"]] == [750, 1760, 2770]
    assert aligned["alignment"]["estimated_drift_ppm"] == 10_000
    assert read_telemetry(log, include_location=True)["records"][0]["longitude"] == 67.8811


def test_gpx_telemetry_privacy_and_external_entities(tmp_path):
    log = tmp_path / "flight.gpx"
    log.write_text(
        '<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>'
        '<trkpt lat="12.3" lon="67.8"><ele>10.2</ele><time>2026-01-01T12:00:00Z</time></trkpt>'
        '<trkpt lat="12.4" lon="67.9"><ele>20.2</ele><time>2026-01-01T12:00:01Z</time></trkpt>'
        '</trkseg></trk></gpx>', encoding="utf-8",
    )
    assert read_telemetry(log)["records"] == [
        {"time_ms": 0, "altitude_m": 10.2}, {"time_ms": 1000, "altitude_m": 20.2},
    ]
    log.write_text('<!DOCTYPE gpx SYSTEM "file:///secrets"><gpx/>', encoding="utf-8")
    with pytest.raises(ValueError, match="DTD"):
        read_telemetry(log)

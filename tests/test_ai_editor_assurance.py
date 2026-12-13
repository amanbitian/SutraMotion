from __future__ import annotations

from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services.ai_editor.assurance import inspect_output
from sutramotion.services.ai_editor.timeline import Clip, Timeline


def test_export_sampling_reports_real_black_and_quiet_ranges(tmp_path):
    target = tmp_path / "black-and-quiet.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "color=c=black:s=160x160:r=25:d=1.8", "-f", "lavfi", "-i",
                "anullsrc=r=48000:cl=stereo", "-t", "1.8", "-c:a", "aac", "-c:v", "libx264",
                "-threads", "2", str(target)], timeout=25)
    timeline = Timeline()
    timeline.tracks[0].clips = [Clip(id="shot", asset_id="video", start_ms=500, source_out_ms=1300)]
    report = inspect_output(target, timeline, duration_ms=1800, has_audio=True)
    assert report["state"] == "sampled" and report["audio_checked"]
    assert [(item["kind"], item["start_ms"]) for item in report["observations"]] == [("black", 0), ("silence", 0)]
    assert all(observation["end_ms"] >= 1650 for observation in report["observations"])
    assert report["uncovered_video"] == [{"start_ms": 0, "end_ms": 500}]

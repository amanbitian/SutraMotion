from __future__ import annotations

import shutil

import pytest

from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.nodes.qc import check_video


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg tools unavailable")
def test_cpu_video_encode_probe_and_decode_qc(tmp_path) -> None:
    video = tmp_path / "cpu-smoke.mp4"
    run_ffmpeg(
        [
            "-f", "lavfi", "-i", "color=c=black:s=160x90:r=30:d=0.3",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-shortest",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", str(video),
        ]
    )
    report = check_video(video, 160, 90)
    assert report["passed"]
    assert all(report["checks"].values())

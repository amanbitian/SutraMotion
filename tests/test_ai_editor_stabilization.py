from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from sutramotion.jobs.cancellation import JobCancelled, cancellable
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services.ai_editor.media import inspect, safe_input, sha256
from sutramotion.services.ai_editor.stabilization import capabilities, stabilize


@pytest.fixture
def stabilized_source(tmp_path):
    if not capabilities()["available"]:
        pytest.skip("FFmpeg vidstabdetect and vidstabtransform are required")
    texture = tmp_path / "texture.png"
    source = tmp_path / "synthetic-flight.mp4"
    # Static textured field and two colored points make translation and roll measurable.
    rng = np.random.default_rng(924)
    luminance = rng.integers(45, 210, (75, 100), dtype=np.uint8)
    image = Image.fromarray(luminance).resize((400, 300), Image.Resampling.NEAREST).convert("RGB")
    draw = ImageDraw.Draw(image)
    draw.ellipse((143, 140, 157, 154), fill=(242, 15, 15))
    draw.ellipse((240, 140, 254, 154), fill=(15, 240, 15))
    image.save(texture)
    run_ffmpeg(["-v", "error", "-loop", "1", "-framerate", "20", "-i", str(texture), "-f", "lavfi", "-i",
                "sine=frequency=440:sample_rate=48000:duration=3", "-t", "3", "-vf",
                "rotate=.18*sin(2*PI*t/3),crop=320:240:40+8*sin(2*PI*n/5):30+7*cos(2*PI*n/6)",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-threads", "2", str(source)], timeout=30)
    return source


def _positions(path: Path, scratch: Path) -> np.ndarray:
    staged = scratch / "decoded.rgb"
    run_ffmpeg(["-v", "error", *safe_input(path), "-i", str(path), "-an", "-c:v", "rawvideo", "-threads", "1",
                "-pix_fmt", "rgb24", "-f", "rawvideo", str(staged)], timeout=25)
    frames = np.fromfile(staged, np.uint8).reshape(-1, 240, 320, 3)
    coordinates = []
    for frame in frames:
        red = (frame[:, :, 0] > 180) & (frame[:, :, 1] < 75) & (frame[:, :, 2] < 75)
        green = (frame[:, :, 1] > 180) & (frame[:, :, 0] < 75) & (frame[:, :, 2] < 75)
        points = [np.argwhere(mask).mean(axis=0) for mask in (red, green)]
        coordinates.append(points)
    return np.asarray(coordinates)


def _audio_packets(path: Path) -> str:
    return run_ffmpeg(["-v", "error", *safe_input(path), "-i", str(path), "-map", "0:a:0", "-c:a", "copy",
                       "-f", "hash", "-hash", "sha256", "-"], timeout=15).stdout


def test_optical_stabilization_reduces_translation_and_preserves_roll_and_audio(tmp_path, stabilized_source):
    original_sha = sha256(stabilized_source)
    output = tmp_path / "stabilized.mp4"
    progress = []
    result = stabilize(stabilized_source, output, strength="medium", crop_percent=12, progress=progress.append)
    original, changed = (_positions(path, tmp_path) for path in (stabilized_source, output))
    assert original.shape == changed.shape == (60, 2, 2)
    # Inter-frame midpoint changes measure camera shake separate from the slow roll.
    expected_motion = np.linalg.norm(np.diff(original.mean(axis=1), axis=0), axis=1).mean()
    observed_motion = np.linalg.norm(np.diff(changed.mean(axis=1), axis=0), axis=1).mean()
    assert observed_motion < expected_motion * .75
    ratios = [(points[:, 1, :] - points[:, 0, :]).T for points in (original, changed)]
    angles = [np.degrees(np.arctan2(dy, dx)) for dy, dx in ratios]
    assert np.ptp(angles[0]) > 15
    assert np.max(np.abs(angles[0] - angles[1])) < 2
    assert _audio_packets(stabilized_source) == _audio_packets(output)
    assert result["audio"][0]["mode"] == "copy" and result["full_decode"]
    assert result["duration_ms"] == 3_000 and result["max_translation_px"] < result["crop_y_per_edge_px"]
    assert sha256(stabilized_source) == original_sha == result["source_sha256"]
    assert result["sha256"] == sha256(output) and progress == [.15, .55, 1.0]


def test_stabilization_keeps_source_and_removes_scratch_on_cancel(tmp_path, stabilized_source):
    output = tmp_path / "cancelled.mp4"
    before = sha256(stabilized_source)
    cancelled = False

    def cancel_after_detect(part: float) -> None:
        nonlocal cancelled
        cancelled = part >= .55

    with cancellable(lambda: cancelled), pytest.raises(JobCancelled):
        stabilize(stabilized_source, output, crop_percent=12, progress=cancel_after_detect)
    assert sha256(stabilized_source) == before
    assert not output.exists()
    assert not list(tmp_path.glob("editor-stabilize-*"))
    with pytest.raises(ValueError, match="distinct derived output"):
        stabilize(stabilized_source, stabilized_source)


@pytest.mark.parametrize("keep_audio", [False, True])
def test_stabilization_carries_silence_or_transcodes_unsupported_audio(tmp_path, stabilized_source, keep_audio):
    source, result_path = tmp_path / "source.mov", tmp_path / "result.mp4"
    audio = ["-map", "0:a:0", "-c:a", "pcm_s16le"] if keep_audio else ["-an"]
    run_ffmpeg(["-v", "error", "-i", str(stabilized_source), "-map", "0:v:0", "-c:v", "copy", *audio,
                str(source)], timeout=20)
    report = stabilize(source, result_path, crop_percent=12)
    observed = inspect(result_path)
    assert observed["has_audio"] == keep_audio and observed["duration_ms"] == 3_000
    if keep_audio:
        assert report["audio"][0]["mode"] == "aac-transcode"
        assert abs(observed["audio_durations_ms"][0] - 3_000) < 40
    else:
        assert not report["audio"]

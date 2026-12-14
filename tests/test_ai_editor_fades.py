import os
import subprocess
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from sutramotion.media.ffmpeg import _binary, run_ffmpeg
from sutramotion.services.ai_editor.hyperframes.composition import (
    Extension,
    compile_project,
)
from sutramotion.services.ai_editor.media import inspect, sha256
from sutramotion.services.ai_editor.operations import Grade, apply
from sutramotion.services.ai_editor.render import render
from sutramotion.services.ai_editor.timeline import (
    Clip,
    ColorGrade,
    Profile,
    Timeline,
    Track,
)


def _frame(path: Path, moment: int, directory: Path) -> tuple[int, int, int]:
    destination = directory / f"{path.stem}-{moment}.rgb"
    run_ffmpeg(["-v", "error", "-ss", f"{moment / 1000:.3f}", "-i", str(path), "-frames:v", "1",
                "-vf", "scale=1:1", "-threads", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", str(destination)], timeout=15)
    return tuple(destination.read_bytes())


def _samples(path: Path, directory: Path) -> tuple[np.ndarray, int]:
    destination = directory / f"{path.stem}.wav"
    run_ffmpeg(["-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-c:a", "pcm_f32le", str(destination)], timeout=15)
    return sf.read(destination, dtype="float32")


def _rms(decoded: tuple[np.ndarray, int], time_ms: int) -> float:
    samples, rate = decoded
    center, radius = round(rate * time_ms / 1000), round(rate * 20 / 1000)
    return float(np.sqrt(np.mean(samples[center - radius:center + radius] ** 2)))


@pytest.fixture(scope="module")
def media_sources(tmp_path_factory):
    try:
        _binary("ffmpeg")
        _binary("ffprobe")
    except RuntimeError:
        pytest.skip("Requires FFmpeg and ffprobe for real fade fixtures")
    folder = tmp_path_factory.mktemp("fade-assets")
    sources = {name: folder / f"{name}.mp4" for name in ("blue", "red")}
    run_ffmpeg(["-v", "error", "-f", "lavfi", "-i", "color=blue:s=160x160:r=25:d=4.5",
                "-c:v", "libx264", "-threads", "2", str(sources["blue"])], timeout=20)
    run_ffmpeg(["-v", "error", "-f", "lavfi", "-i", "color=red:s=160x160:r=25:d=8",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=8", "-ac", "2",
                "-c:v", "libx264", "-threads", "2", "-c:a", "aac", str(sources["red"])], timeout=20)
    assets = {name: {**inspect(path), "id": name, "sha256": sha256(path)} for name, path in sources.items()}
    return sources, assets


def test_fade_bounds_are_output_time_and_backwards_compatible():
    args = {"id": "clip", "asset_id": "generated", "start_ms": 0, "source_out_ms": 1000, "speed": 2}
    assert Clip(**args).fade_in_ms == Clip(**args).fade_out_ms == 0
    assert Clip(**args, fade_in_ms=100, fade_out_ms=400).duration_ms == 500
    with pytest.raises(ValueError, match="output duration"):
        Clip(**args, fade_in_ms=250, fade_out_ms=251)
    with pytest.raises(ValueError):
        Clip(**args, fade_in_ms=1.5)


@pytest.mark.slow
@pytest.mark.parametrize("backend", [
    "ffmpeg",
    pytest.param("hyperframes", marks=[
        pytest.mark.provider,
        pytest.mark.skipif(os.environ.get("SUTRAMOTION_TEST_HYPERFRAMES") != "1",
                           reason="Requires the verified local HyperFrames image"),
    ]),
])
def test_fpv_hud_cleanup_preserves_original_until_enabled(tmp_path, backend):
    original = tmp_path / "dvr.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "color=0x294f62:s=640x360:r=30:d=1",
                "-vf", ("drawbox=x=353:y=168:w=14:h=8:color=white:t=fill,"
                        "drawbox=x=72:y=250:w=14:h=8:color=white:t=fill"),
                "-c:v", "libx264", "-threads", "2", str(original)], timeout=20)
    assets = {"dvr": {**inspect(original), "id": "dvr", "sha256": sha256(original), "extension": ".mp4"}}
    clip = Clip(id="flight", asset_id="dvr", start_ms=0, source_out_ms=1000)
    assert "hud_cleanup" not in clip.model_dump()
    timeline = Timeline(profile=Profile(width=640, height=360, fps=30), tracks=[
        Track(id="video", name="Flight", kind="video", clips=[clip]),
    ])
    enabled = timeline.model_dump()
    enabled["tracks"][0]["clips"][0]["hud_cleanup"] = "dji-right"
    processed = Timeline.model_validate(enabled)
    plain_path = tmp_path / "original-hud.mp4"
    clean_path = tmp_path / "cleaned-hud.mp4"
    render_clip = render
    render_options = {"preview": False}
    if backend == "hyperframes":
        from sutramotion.services.ai_editor.hyperframes import runtime

        runtime.smoke_test(tmp_path)
        render_clip = runtime.render
        render_options.update(root=tmp_path, project_id="flight", revision=1)
    for revision, path in ((timeline, plain_path), (processed, clean_path)):
        assert render_clip(revision, assets, lambda _: original, path, tmp_path / "cache",
                           **render_options)["full_decode"]

    def pixel(path, x, y):
        raw = subprocess.check_output([_binary("ffmpeg"), "-v", "error", "-i", str(path),
                                       "-vf", f"crop=2:2:{x}:{y},format=gray", "-frames:v", "1",
                                       "-threads", "1", "-f", "rawvideo", "pipe:1"], timeout=15)
        return max(raw)

    assert pixel(plain_path, 358, 170) > 220
    assert pixel(clean_path, 358, 170) < 125
    assert pixel(clean_path, 76, 252) == pytest.approx(pixel(plain_path, 76, 252), abs=10)
    options = {"project_id": "flight", "revision": 1, "preview": False,
               "start_ms": None, "end_ms": None, "max_bytes": 1024**2}
    export = compile_project(processed, assets, Extension(), **options)
    assert "delogo=" in str(export.plan["prepare"])
    browser = compile_project(processed, assets, Extension(), browser=True, **options)
    assert any("FPV HUD cleanup" in warning for warning in browser.document["warnings"])


@pytest.mark.slow
def test_contiguous_cuts_do_not_flash_background_between_frames(tmp_path, media_sources):
    sources, assets = media_sources
    timeline = Timeline(profile=Profile(width=160, height=160, fps=60), tracks=[
        Track(id="video", kind="video", name="Flight", clips=[
            Clip(id="first", asset_id="red", start_ms=0, source_out_ms=1866, gain=0),
            Clip(id="second", asset_id="blue", start_ms=1866, source_out_ms=1884, gain=0),
            Clip(id="third", asset_id="red", start_ms=3750, source_out_ms=1000, gain=0),
        ]),
    ])
    output = tmp_path / "contiguous.mp4"
    render(timeline, assets, lambda item: sources[item["id"]], output, tmp_path / "cache", preview=False)
    pixels = subprocess.check_output([
        _binary("ffmpeg"), "-v", "error", "-i", str(output), "-vf", "scale=2:2,format=gray",
        "-threads", "1", "-f", "rawvideo", "pipe:1",
    ], timeout=15)
    assert len(pixels) == 285 * 4
    assert min(pixels) >= 18


@pytest.mark.slow
def test_video_alpha_and_embedded_audio_fades_match_sliced_previews(tmp_path, media_sources):
    sources, assets = media_sources
    timeline = Timeline(profile=Profile(width=160, height=160, fps=25), tracks=[
        Track(id="background", kind="video", name="Background",
              clips=[Clip(id="base", asset_id="blue", start_ms=0, source_out_ms=4500)]),
        Track(id="foreground", kind="video", name="Foreground",
              clips=[Clip(id="shot", asset_id="red", start_ms=500, source_out_ms=8000, speed=2,
                          fade_in_ms=1000, fade_out_ms=1000)]),
    ])
    full, enter, leave = (tmp_path / f"{name}.mp4" for name in ("full", "enter", "leave"))
    cache = tmp_path / "cache"
    source = lambda item: sources[item["id"]]
    assert render(timeline, assets, source, full, cache, preview=False)["full_decode"]
    assert render(timeline, assets, source, enter, cache, preview=True, start_ms=1000, end_ms=2500)["full_decode"]
    assert render(timeline, assets, source, leave, cache, preview=True, start_ms=3800, end_ms=4500)["full_decode"]

    opening, plateau, ending = (_frame(full, moment, tmp_path) for moment in (640, 2500, 4360))
    assert opening[0] < 80 and opening[2] > 170
    assert plateau[0] > 220 and plateau[2] < 35
    assert ending[0] < 80 and ending[2] > 170
    assert _frame(enter, 160, tmp_path) == pytest.approx(_frame(full, 1160, tmp_path), abs=9)
    assert _frame(leave, 200, tmp_path) == pytest.approx(_frame(full, 4000, tmp_path), abs=9)

    complete = _samples(full, tmp_path)
    assert len(complete[0]) / complete[1] == pytest.approx(4.5, abs=.025)
    settled = _rms(complete, 2500)
    assert settled > .04
    assert .08 < _rms(complete, 640) / settled < .20
    assert .08 < _rms(complete, 4360) / settled < .20
    assert _rms(_samples(enter, tmp_path), 160) == pytest.approx(_rms(complete, 1160), rel=.10)
    assert _rms(_samples(leave, tmp_path), 200) == pytest.approx(_rms(complete, 4000), rel=.10)


@pytest.mark.slow
def test_standalone_audio_track_fades_without_changing_video(tmp_path, media_sources):
    sources, assets = media_sources
    timeline = Timeline(profile=Profile(width=160, height=160, fps=25), tracks=[
        Track(id="video", kind="video", name="Video",
              clips=[Clip(id="visible", asset_id="blue", start_ms=0, source_out_ms=4500)]),
        Track(id="audio", kind="audio", name="Audio",
              clips=[Clip(id="tone", asset_id="red", start_ms=500, source_out_ms=4000,
                          fade_in_ms=1000, fade_out_ms=1000)]),
    ])
    output = tmp_path / "audio-only-envelope.mp4"
    report = render(timeline, assets, lambda item: sources[item["id"]], output, tmp_path / "cache", preview=False)
    assert report["has_audio"] and report["full_decode"]
    assert _frame(output, 640, tmp_path) == _frame(output, 2500, tmp_path)
    audio = _samples(output, tmp_path)
    settled = _rms(audio, 2500)
    assert .08 < _rms(audio, 640) / settled < .20
    assert .08 < _rms(audio, 4360) / settled < .20


@pytest.mark.slow
def test_clip_color_grade_changes_decoded_preview_and_export(tmp_path, media_sources):
    sources, assets = media_sources
    timeline = Timeline(profile=Profile(width=160, height=160, fps=25), tracks=[
        Track(id="base", kind="video", name="Base",
              clips=[Clip(id="background", asset_id="blue", start_ms=0, source_out_ms=1000)]),
        Track(id="top", kind="video", name="Top",
              clips=[Clip(id="shot", asset_id="red", start_ms=0, source_out_ms=1000, gain=0,
                          fade_in_ms=500)]),
    ])
    graded = apply(timeline, assets, [Grade(op="set_grade", clip_id="shot", grade={"brightness": .10, "saturation": 0})])
    assert timeline.tracks[1].clips[0].grade is None
    with pytest.raises(ValueError):
        Grade(op="set_grade", clip_id="shot", grade={"saturation": 2.1})
    with pytest.raises(ValueError, match="require a video track"):
        Track(id="audio", kind="audio", name="Audio", clips=[
            Clip(id="graded-audio", asset_id="red", start_ms=0, source_out_ms=1000, grade=ColorGrade(contrast=1.1)),
        ])
    baseline, result, preview = (tmp_path / f"{name}.mp4" for name in ("baseline", "graded", "preview"))
    cache = tmp_path / "cache"

    def source(item):
        return sources[item["id"]]

    before = render(timeline, assets, source, baseline, cache, preview=False)
    after = render(graded, assets, source, result, cache, preview=False)
    assert after["full_decode"] and after["duration_ms"] == before["duration_ms"]
    assert after["sha256"] != before["sha256"]
    assert render(graded, assets, source, preview, cache, preview=True, start_ms=400)["full_decode"]
    red = _frame(baseline, 800, tmp_path)
    gray = _frame(result, 800, tmp_path)
    assert red[0] > 220 and red[2] < 35
    assert max(gray) - min(gray) < 5 and 80 < gray[0] < 120
    assert _frame(preview, 400, tmp_path) == pytest.approx(gray, abs=5)
    assert _frame(result, 80, tmp_path)[2] > 180
    reset = apply(graded, assets, [Grade(op="set_grade", clip_id="shot", grade={})])
    assert reset == timeline

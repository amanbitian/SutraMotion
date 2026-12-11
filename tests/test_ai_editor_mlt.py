import shutil
from xml.etree import ElementTree

import pytest

from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services.ai_editor import media
from sutramotion.services.ai_editor.mlt import build_xml, probe_mlt, render_mlt
from sutramotion.services.ai_editor.timeline import Clip, Profile, Timeline, Track


def _timeline(*, speed=1):
    return Timeline(profile=Profile(width=320, height=180, fps=25), tracks=[
        Track(id="video", kind="video", name="Picture", clips=[
            Clip(id="picture", asset_id="film", start_ms=200, source_in_ms=400, source_out_ms=1600, speed=speed),
        ]),
        Track(id="audio", kind="audio", name="Music", clips=[
            Clip(id="sound", asset_id="music", start_ms=0, source_out_ms=1200),
        ]),
    ])


def _assets():
    return {
        "film": {"kind": "video", "duration_ms": 2400, "has_audio": False, "audio_streams": 0},
        "music": {"kind": "audio", "duration_ms": 2400, "has_audio": True, "audio_streams": 1},
    }


def test_mlt_xml_static_edits_and_audio_routing():
    data = build_xml(_timeline(), _assets(), {"film": "media/film.mp4", "music": "media/music.wav"})
    root = ElementTree.fromstring(data)
    assert root.find("profile").attrib["frame_rate_num"] == "25"
    source = root.find("./producer[@id='asset0']/property[@name='resource']")
    assert source.text == "media/film.mp4"
    assert root.find("./playlist[@id='track1']/blank").attrib == {"length": "5"}
    assert root.find("./playlist[@id='track1']/entry").attrib == {"producer": "asset0", "in": "10", "out": "39"}
    audio = root.find("./tractor/multitrack/track[@producer='track2']")
    assert audio.attrib["hide"] == "video"
    assert root.find("./tractor/transition/property[@name='mlt_service']").text == "mix"


def test_mlt_rejects_unrepresentable_effect_and_unsafe_media():
    with pytest.raises(ValueError, match="requires FFmpeg"):
        build_xml(_timeline(speed=2), _assets(), {"film": "film.mp4", "music": "music.wav"})
    with pytest.raises(ValueError, match="relative local media"):
        build_xml(_timeline(), _assets(), {"film": "../film.mp4", "music": "music.wav"})


@pytest.mark.provider
def test_real_mlt_render(tmp_path):
    capability = probe_mlt()
    if not capability["available"]:
        pytest.skip(capability["reason"])
    if shutil.which("ffmpeg") is None:
        pytest.skip("FFmpeg is required for the MLT fixture and output verification")
    sources = {"film": tmp_path / "motion.mp4", "music": tmp_path / "music.wav"}
    run_ffmpeg([
        "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25:duration=2.4",
        "-c:v", "libx264", "-threads", "2", str(sources["film"]),
    ], timeout=15)
    run_ffmpeg([
        "-f", "lavfi", "-i", "sine=frequency=740:duration=2.4", "-c:a", "pcm_s16le", str(sources["music"]),
    ], timeout=15)
    assets = {identifier: media.inspect(source) for identifier, source in sources.items()}
    output = tmp_path / "result.mp4"
    result = render_mlt(_timeline(), assets, sources, output, timeout=30)
    assert result["has_audio"]
    assert result["duration_ms"] == pytest.approx(1400, abs=40)
    assert output.exists()

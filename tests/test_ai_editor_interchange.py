import hashlib
import json
from zipfile import ZipFile

import pytest

from sutramotion.services.ai_editor.interchange import export_package, import_otio
from sutramotion.services.ai_editor.timeline import (
    Clip,
    ColorGrade,
    Cue,
    Marker,
    Timeline,
    Track,
)


@pytest.fixture
def interchange_package(tmp_path):
    video = tmp_path / "camera.mov"
    sound = tmp_path / "voice.wav"
    video.write_bytes(b"original motion source bytes")
    sound.write_bytes(b"original voice source bytes")
    paths = {"camera": video, "voice": sound}
    assets = {
        identifier: {
            "kind": kind, "duration_ms": 9000, "has_audio": True, "audio_streams": 1,
            "sha256": hashlib.sha256(paths[identifier].read_bytes()).hexdigest(),
            "name": paths[identifier].name, "license": "fixture",
        }
        for identifier, kind in [("camera", "video"), ("voice", "audio")]
    }
    timeline = Timeline(
        markers=[Marker(id="intro", time_ms=900, label="Intro")],
        tracks=[
            Track(id="v", name="Camera", kind="video", clips=[
                Clip(id="main", asset_id="camera", start_ms=800, source_in_ms=1400,
                     source_out_ms=4100, speed=1.5, fit="cover", grade=ColorGrade(saturation=1.15)),
            ]),
            Track(id="captions", name="Captions", kind="caption", cues=[
                Cue(id="hello", start_ms=1100, end_ms=2100, text="Hello, SutraMotion"),
            ]),
            Track(id="a", name="Voice", kind="audio", clips=[
                Clip(id="narration", asset_id="voice", start_ms=200, source_in_ms=500,
                     source_out_ms=2800, gain=.8),
            ]),
        ],
    )
    output = tmp_path / "portable.zip"
    result = export_package(timeline, assets, paths, output)
    return timeline, assets, paths, output, result


def test_portable_project_checksums_and_editable_round_trip(interchange_package):
    timeline, assets, paths, output, result = interchange_package
    assert result["sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    assert {row["feature"] for row in result["portability_notes"]} >= {"captions", "speed", "clip_effects"}
    with ZipFile(output) as package:
        assert package.testzip() is None
        manifest = json.loads(package.read("sutramotion-manifest.json"))
        data = package.read("timeline.otio")
        assert b"00:00:01,100 --> 00:00:02,100" in package.read("captions/captions.srt")
        assert b"00:00:01.100 --> 00:00:02.100" in package.read("captions/captions.vtt")
        for entry in manifest["media"]:
            copied = package.read(entry["path"])
            assert copied == paths[entry["asset_id"]].read_bytes()
            assert entry["sha256"] == hashlib.sha256(copied).hexdigest()
    restored, warnings = import_otio(data, assets, {item["path"]: item["asset_id"] for item in manifest["media"]})
    assert warnings == []
    assert restored.model_dump() == timeline.model_dump()


@pytest.mark.parametrize("target", ["../outside.mov", "file:///outside.mov", "C:/outside.mov", "//host/outside.mov",
                                    "media/%2e%2e/outside.mov", "media/CON.mp4", "media/..\\outside.mov"])
def test_otio_rejects_unsafe_media_references(interchange_package, target):
    _, assets, _, output, _ = interchange_package
    with ZipFile(output) as package:
        data = json.loads(package.read("timeline.otio"))
    clip = data["tracks"]["children"][0]["children"][1]
    clip["media_references"]["DEFAULT_MEDIA"]["target_url"] = target
    with pytest.raises(ValueError, match="relative paths"):
        import_otio(json.dumps(data), assets, {target: "camera", "media/voice.wav": "voice"})


def test_unsupported_otio_transition_diagnosed(interchange_package):
    _, assets, _, output, _ = interchange_package
    with ZipFile(output) as package:
        data = json.loads(package.read("timeline.otio"))
    data["tracks"]["children"][0]["children"].insert(1, {"OTIO_SCHEMA": "Transition.1"})
    with pytest.raises(ValueError, match="Unsupported OTIO schema"):
        import_otio(json.dumps(data), assets, {"media/camera.mov": "camera", "media/voice.wav": "voice"})


def test_changed_original_aborts_atomic_delivery(interchange_package, tmp_path):
    timeline, assets, paths, _, _ = interchange_package
    paths["camera"].write_bytes(b"source changed")
    target = tmp_path / "changed.zip"
    with pytest.raises(ValueError, match="changed since ingestion"):
        export_package(timeline, assets, paths, target)
    assert not target.exists()
    assert not list(tmp_path.glob(".interchange-*"))


@pytest.mark.provider
def test_real_otio_parser_reads_portable_timeline(interchange_package):
    otio = pytest.importorskip("opentimelineio", reason="OpenTimelineIO parser package is optional")
    _, _, _, output, _ = interchange_package
    with ZipFile(output) as package:
        timeline = otio.core.deserialize_json_from_string(package.read("timeline.otio").decode("utf-8"))
    assert [track.kind for track in timeline.tracks] == ["Video", "Audio", "Audio"]
    assert timeline.tracks.markers[0].name == "Intro"
    assert timeline.tracks[0][1].source_range.start_time.to_seconds() == pytest.approx(1.4)
    assert timeline.tracks[0][1].media_reference.target_url == "media/camera.mov"

from __future__ import annotations

import json
import os
import shutil
import subprocess
from contextlib import closing
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from pydantic import ValidationError
from test_ai_editor import create, job, studio, upload, work  # noqa: F401

from sutramotion.jobs.cancellation import JobCancelled, cancellable
from sutramotion.media.ffmpeg import _binary, run_ffmpeg
from sutramotion.services.ai_editor.hyperframes import runtime
from sutramotion.services.ai_editor.hyperframes.composition import (
    Extension,
    compile_project,
    frame_at,
)
from sutramotion.services.ai_editor.timeline import Timeline

EXTENSION = {
    "id": "signal-diagram", "caption_animation": "rise",
    "overlays": [
        {"id": "title", "kind": "text", "start_ms": 0, "end_ms": 600, "animation": "rise",
         "text": "Signal and response", "transform": {"y": -.27}},
        {"id": "diagram", "kind": "composition", "start_ms": 1000, "end_ms": 1800, "children": [
            {"id": "node", "kind": "shape", "start_ms": 0, "end_ms": 800,
             "color": "#ef9660", "width": .25, "transform": {"x": -.23}},
            {"id": "arrow", "kind": "svg", "shape": "arrow", "start_ms": 0, "end_ms": 800,
             "width": .22, "height": .14, "color": "#9ae4d0", "animation": "rise"},
            {"id": "target", "kind": "shape", "shape": "ellipse", "start_ms": 0, "end_ms": 800,
             "color": "#ef9660", "width": .18, "transform": {"x": .22}},
        ]},
    ],
}


def source_track(asset_id):
    return {"id": "base", "name": "Video", "kind": "video", "clips": [
        {"id": "source", "asset_id": asset_id, "start_ms": 200, "source_in_ms": 200,
         "source_out_ms": 2200, "speed": 1.25},
    ]}


def test_compiler_is_deterministic_safe_and_frame_addressed():
    timeline = Timeline.model_validate({"profile": {"width": 320, "height": 180, "fps": 25},
                                        "tracks": [source_track("asset")]})
    assets = {"asset": {"id": "asset", "kind": "video", "extension": ".mp4", "sha256": "a" * 64, "width": 320,
                        "height": 180, "duration_ms": 2400, "has_audio": False, "audio_streams": 0, "video_index": 0}}
    extension = Extension.model_validate({"overlays": [{"id": "text", "kind": "text", "start_ms": 205, "end_ms": 400,
                                                       "text": "</script><img src=https://untrusted.invalid>"}]})
    args = {"project_id": "fixture", "revision": 4, "preview": True, "start_ms": 201, "end_ms": 601, "max_bytes": 10000}
    compiled = compile_project(timeline, assets, extension, **args)
    assert compiled == compile_project(timeline, assets, extension, **args)
    assert compiled.document["frame_range"] == [6, 16]
    assert frame_at(201, 25) == 6
    assert "&lt;/script&gt;" in compiled.html and "<img src=https://" not in compiled.html
    assert "/input/source-0.mp4" in compiled.plan["prepare"][0]
    assert compiled.document["layers"][0]["source_ms"] == "250"
    with pytest.raises(ValidationError):
        Extension.model_validate({"script": "process.exit()"})
    with pytest.raises(ValueError, match="existing picture clips"):
        compile_project(timeline, assets, Extension.model_validate({"transforms": {"foreign": {}}}), **args)
    with pytest.raises(ValueError, match="Unknown asset"):
        compile_project(timeline, {}, extension, **args)
    with pytest.raises(ValueError, match="Unsupported local media extension"):
        compile_project(timeline, {"asset": {**assets["asset"], "extension": ".m3u8"}}, extension, **args)
    with pytest.raises(ValueError, match="commas"):
        runtime._mount(Path("dir,readonly=false"), "/input")


def test_backend_disabled_until_verified_and_rejects_cross_project_assets(studio, tmp_path):  # noqa: F811
    client, store = studio
    assert not runtime.capabilities(store.root)["available"]
    project, url = create(client)
    _, other = create(client, "Source project")
    image = tmp_path / "art.png"
    Image.new("RGB", (320, 180), "#3c6054").save(image)
    asset = upload(client, store, other, image)
    project["timeline"]["tracks"][0]["clips"] = [{"id": "still", "asset_id": asset, "start_ms": 0, "source_out_ms": 500}]
    response = client.post(f"{url}/revisions", json={"expected_revision": 0, "timeline": project["timeline"]})
    assert response.status_code == 422
    owned = upload(client, store, url, image)
    project["timeline"]["tracks"][0]["clips"][0]["asset_id"] = owned
    assert client.post(f"{url}/revisions", json={"expected_revision": 0, "timeline": project["timeline"]}).status_code == 201
    response = client.post(f"{url}/jobs", json={"kind": "render", "expected_revision": 1, "backend": "hyperframes"})
    assert response.status_code == 422 and "HyperFrames unavailable" in response.text


def _fixture(path: Path) -> None:
    run_ffmpeg(["-f", "lavfi", "-i", "color=c=0x163452:s=320x180:r=25:d=2.4",
                "-f", "lavfi", "-i", "aevalsrc='0.24*sin(2*PI*600*t)*between(t,0.8,1.1)':s=48000:d=2.4",
                "-vf", "drawbox=x=8:y=12:w=60:h=44:color=white:t=fill:enable='between(t,0.8,1.1)'",
                "-c:v", "libx264", "-threads", "2", "-c:a", "aac", str(path)], timeout=30)


def _av_onsets(path: Path) -> tuple[int, int]:
    ffmpeg = _binary("ffmpeg")
    common = [ffmpeg, "-v", "error", "-i", str(path)]
    audio = subprocess.check_output([*common, "-vn", "-ac", "1", "-ar", "48000", "-f", "f32le", "pipe:1"])
    audio_first = int(np.flatnonzero(np.abs(np.frombuffer(audio, dtype="<f4")) > .1)[0]) // 48
    pixels = subprocess.check_output([*common, "-an", "-vf", "crop=2:2:26:30,format=gray", "-f", "rawvideo", "pipe:1"])
    video_first = int(np.flatnonzero(np.frombuffer(pixels, dtype="u1")[::4] > 205)[0]) * 40
    return audio_first, video_first


@pytest.mark.provider
@pytest.mark.slow
@pytest.mark.skipif(os.environ.get("SUTRAMOTION_TEST_HYPERFRAMES") != "1", reason="Requires the optional HyperFrames image")
def test_real_isolated_renders_from_editor_revision(studio, tmp_path):  # noqa: F811
    client, store = studio
    proof = runtime.smoke_test(store.root)
    assert runtime.capabilities(store.root)["available"]
    source = tmp_path / "sync.mp4"
    _fixture(source)
    project, url = create(client)
    asset_id = upload(client, store, url, source)
    timeline = project["timeline"]
    timeline["profile"] = {"width": 320, "height": 180, "fps": 25}
    timeline["tracks"] = [source_track(asset_id), {"id": "captions", "name": "Caption", "kind": "caption",
        "cues": [{"id": "cue", "start_ms": 520, "end_ms": 1360, "text": "A tone marks the pulse"}]}]
    assert client.post(f"{url}/revisions", json={"expected_revision": 0, "timeline": timeline}).status_code == 201
    request = {"backend": "hyperframes", "composition": EXTENSION}
    pending = client.post(f"{url}/jobs", json={"kind": "render", "expected_revision": 1, **request})
    assert pending.status_code == 202, pending.text
    queued = pending.json()["id"]
    # Finish the previously queued landscape revision after saving a portrait revision.
    timeline["profile"] = {"width": 180, "height": 320, "fps": 25}
    assert client.post(f"{url}/revisions", json={"expected_revision": 1, "timeline": timeline}).status_code == 201
    finished = work(store, queued)
    assert finished["state"] == "completed", finished["error"]
    landscape = client.get(f"{url}/jobs/{queued}").json()["result"]
    landscape_path = store.path(f"job-{queued}.mp4")
    assert (landscape["width"], landscape["height"], landscape["fps"], landscape["duration_ms"]) == (320, 180, 25, 1800)
    assert landscape["has_audio"] and landscape["full_decode"] and landscape["captions"]
    assert client.get(f"{url}/jobs/{queued}/media", headers={"Range": "bytes=0-63"}).status_code == 206
    audio_onset, video_onset = _av_onsets(landscape_path)
    assert abs(audio_onset - video_onset) <= 40 and abs(video_onset - 680) <= 40
    preview = job(client, store, url, "preview", 2, start_ms=440, end_ms=1440, **request)
    assert (preview["result"]["height"], preview["result"]["duration_ms"]) == (320, 1000)
    hit = job(client, store, url, "preview", 2, start_ms=440, end_ms=1440, **request)["result"]
    assert hit["cache_hit"] and hit["sha256"] == preview["result"]["sha256"]
    stopped = client.post(f"{url}/jobs", json={"kind": "preview", "expected_revision": 2,
                                              "start_ms": 440, "end_ms": 1440, **request}).json()["id"]
    assert client.post(f"{url}/jobs/{stopped}/cancel").status_code == 200
    restarted = client.post(f"{url}/jobs/{stopped}/retry")
    assert restarted.status_code == 202, restarted.text
    assert work(store, restarted.json()["id"])["payload"] == store.queue.get(stopped)["payload"]
    assert store.result(restarted.json()["id"])["cache_hit"]

    with closing(store.queue.connect()) as db:
        assets = store.assets(db, project["id"])
    graphics = Timeline.model_validate(timeline)
    graphics.tracks[0].muted = graphics.tracks[1].muted = True
    context = {"root": store.root, "project_id": project["id"], "revision": 2, "preview": False,
               "extension": Extension.model_validate(EXTENSION)}
    alpha = tmp_path / "transparent.mov"
    alpha_report = runtime.render(graphics, assets, store.asset_path, alpha, tmp_path / "alpha-cache", format="mov", **context)
    frames = []
    for index in range(2):
        frame = tmp_path / f"diagram-{index}.png"
        frames.append(runtime.capture_frame(graphics, assets, store.asset_path, frame, tmp_path / f"frame-cache-{index}",
                                            frame=37, **context))
        with Image.open(frame) as captured:
            coverage = captured.convert("RGBA").getchannel("A")
            assert coverage.getpixel((0, 0)) == 0 and coverage.getextrema()[1] == 255
    assert frames[0]["sha256"] == frames[1]["sha256"]

    cancel = False

    def stop(progress):
        nonlocal cancel
        cancel = progress >= .2

    with cancellable(lambda: cancel), pytest.raises(JobCancelled):
        runtime.render(graphics, assets, store.asset_path, tmp_path / "cancelled.mp4", tmp_path / "cancel-cache",
                       progress=stop, **context)
    assert not (tmp_path / "cancelled.mp4").exists()
    listed = subprocess.check_output([*runtime._docker(), "ps", "--filter", "name=sutramotion-hf-", "-q"], text=True)
    assert not listed.strip()
    if destination := os.environ.get("SUTRAMOTION_HYPERFRAMES_EVIDENCE"):
        folder = Path(destination)
        folder.mkdir(parents=True, exist_ok=True)
        for file, name in [(landscape_path, "landscape-titles-captions-sync.mp4"),
                           (store.path(f"job-{preview['id']}.mp4"), "portrait-range-preview.mp4"),
                           (alpha, "transparent-diagram.mov"), (frame, "diagram-frame.png")]:
            shutil.copyfile(file, folder / name)
        (folder / "verification.json").write_text(json.dumps(
            {"runtime": proof, "landscape": landscape, "portrait_preview": preview["result"], "cache_hit": hit,
             "audio_onset_ms": audio_onset, "video_onset_ms": video_onset, "alpha": alpha_report,
             "captures": frames}, indent=2), encoding="utf-8")

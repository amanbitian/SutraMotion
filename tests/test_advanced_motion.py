from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import threading
from pathlib import Path

import pytest
from test_ai_editor import create, job, studio, upload  # noqa: F401
from test_live_composition import save

from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services.ai_editor.hyperframes.composition import Extension
from sutramotion.services.ai_editor.hyperframes.runtime import render, smoke_test
from sutramotion.services.ai_editor.motion import KeyframeTrack
from sutramotion.services.ai_editor.motion_components import example, registry, svg
from sutramotion.services.ai_editor.timeline import Timeline


def key(time, value, ease="linear"):
    return {"time_ms": time, "value": value, "ease": ease}


def track(target, name, *keys):
    return {"target": target, "property": name, "keys": list(keys)}


def graphic(identifier, template, start, end, x, y, **params):
    return {"id": identifier, "kind": "component", "start_ms": start, "end_ms": end,
            "width": .48, "height": .48, "transform": {"x": x, "y": y},
            "component": {"template": template, **params}}


def fixture(client, store, tmp_path):
    opening, ending = tmp_path / "opening.mp4", tmp_path / "ending.mp4"
    for path, color, origin in [(opening, "0x193c56", 440), (ending, "0x523650", 660)]:
        run_ffmpeg(["-f", "lavfi", "-i", f"color={color}:s=320x180:r=25:d=2.4",
                    "-f", "lavfi", "-i", f"sine=frequency={origin}:sample_rate=48000:duration=2.4",
                    "-c:v", "libx264", "-threads", "2", "-c:a", "aac", "-movflags", "+faststart", str(path)])
    _, url = create(client, "Motion study")
    first, second = (upload(client, store, url, source) for source in (opening, ending))
    timeline = {"profile": {"width": 320, "height": 180, "fps": 25}, "tracks": [
        {"id": "plate-a", "kind": "video", "name": "Opening", "clips": [
            {"id": "opening", "asset_id": first, "start_ms": 0, "source_out_ms": 1200, "gain": .7}]},
        {"id": "plate-b", "kind": "video", "name": "Closing", "clips": [
            {"id": "closing", "asset_id": second, "start_ms": 800, "source_out_ms": 1200, "gain": .4}]},
    ], "composition": {
        "background": "#21162d",
        "overlays": [
            graphic("title", "animated-title", 0, 800, 0, -.29, text="Motion composition"),
            graphic("words", "kinetic-type", 0, 1150, -.22, .04, words=[
                {"text": "Frame", "time_ms": 160}, {"text": "by", "time_ms": 440}, {"text": "frame", "time_ms": 680}]),
            graphic("financial", "bars", 160, 1160, .20, .14,
                    labels=["Q1", "Q2", "Q3"], values=[12, 21, 16], color="#4fe4bf"),
            graphic("architecture", "architecture", 1000, 2000, 0, -.12,
                    labels=["Request", "Worker", "Render"], edges=[[0, 1], [1, 2]], color="#f4af66"),
            graphic("steps", "word-reveal", 1080, 2000, 0, .2, words=[
                {"text": "Validate", "time_ms": 1200}, {"text": "Queue", "time_ms": 1440},
                {"text": "Render", "time_ms": 1680}]),
            graphic("overlay", "animated-frame", 0, 2000, -.26, .26),
        ],
        "motion": {"tracks": [
            track("title", "x", key(0, -.12, "ease-out"), key(520, .08)),
            track("title", "scale", key(0, .7, "spring"), key(480, 1)),
            track("financial", "progress", key(160, 0), key(960, 1)),
            track("architecture", "progress", key(1000, 0), key(1600, 1)),
            track("overlay", "opacity", key(0, .2), key(800, 1), key(1800, .4)),
            track("__camera", "scale", key(0, 1), key(880, 1.08, "ease-in-out"), key(1680, 1)),
            track("opening", "gain", key(0, .25, "hold"), key(600, 1)),
        ], "effects": {"overlay": {"shadow": True, "parallax": .5}},
            "transitions": [{"id": "plates", "kind": "dissolve", "outgoing": "opening", "incoming": "closing",
                             "start_ms": 800, "duration_ms": 400}],
            "cues": [{"id": "word-frame", "kind": "word", "label": "Frame", "time_ms": 160},
                     {"id": "word-render", "kind": "word", "label": "Render", "time_ms": 1680}],
            "ducks": [{"target": "closing", "start_ms": 1240, "end_ms": 1600, "gain": .2}],
        },
    }}
    saved = save(client, url, timeline, 0)
    return url, saved, {first: opening, second: ending}


def patch(client, url, edits, *, revision=1, action="preview_patch", scope=None):
    return client.post(url + "/object-patch", json={"expected_revision": revision, "action": action,
                                                     "scope": scope or {"kind": "project"}, "edits": edits})


def test_keyframes_registry_and_invalid_inputs():
    with pytest.raises(ValueError, match="unique"):
        KeyframeTrack.model_validate(track("title", "x", key(0, .1), key(0, .2)))
    with pytest.raises(ValueError, match="linear and hold"):
        KeyframeTrack.model_validate(track("track", "gain", key(0, .1, "spring")))
    with pytest.raises(ValueError, match="Invalid keyframe"):
        KeyframeTrack.model_validate(track("title", "crop", key(0, [0, .75, 0, .75])))
    assert len(registry()) >= 39
    for item in registry():
        if item.get("example"):
            assert svg(example(item["id"]), cover=True).startswith("<svg")
    from sutramotion.services.ai_editor.motion_components import Component

    with pytest.raises(ValueError, match="correspond"):
        Component(template="bars", values=[12, 23], labels=["First"])
    with pytest.raises(ValueError, match="native engine"):
        Component(template="rotation")


def test_motion_api_validates_preview_scope_locks_and_legacy(studio, tmp_path):  # noqa: F811
    client, store = studio
    url, saved, _ = fixture(client, store, tmp_path)
    origin = client.get(url + "/live", params={"revision": 1}).json()
    assert origin["motion"]["version"] == 1
    edit = {"op": "add_keyframe", "id": "title", "value": {"property": "x", "time_ms": 720, "key": key(720, .15)}}
    preview = patch(client, url, [edit])
    assert preview.status_code == 200, preview.text
    assert preview.json()["projection"]["motion"] != origin["motion"]
    assert client.get(url).json()["timeline"] == saved["timeline"]
    assert patch(client, url, [edit], scope={"kind": "selection", "ids": ["words"]}).status_code == 422
    assert patch(client, url, [edit], action="commit_revision").status_code == 200
    assert patch(client, url, [edit], action="commit_revision").status_code == 409
    assert patch(client, url, [edit], revision=2).status_code == 422
    lock = {"op": "set_lock", "id": "title", "value": True}
    assert patch(client, url, [lock], revision=2, action="commit_revision").status_code == 200
    assert patch(client, url, [edit], revision=3).status_code == 422
    bad = {"op": "set_animation_cue", "value": {"id": "false-beat", "kind": "beat", "time_ms": 200,
           "provenance": "measured", "label": "Unverified", "job_id": "missing",
           "asset_id": saved["assets"][0]["id"], "clip_id": "opening", "source_ms": 200}}
    assert patch(client, url, [bad], revision=3).status_code == 422
    unsupported = {"op": "add_transition", "value": {"id": "unknown", "kind": "liquid", "outgoing": "opening",
                   "incoming": "closing", "start_ms": 800, "duration_ms": 400}}
    assert patch(client, url, [unsupported], revision=3).status_code == 422
    assert "motion" not in Extension().model_dump()
    assert "composition" not in Timeline().model_dump()
    assert client.post(url + "/jobs", json={"expected_revision": 3, "kind": "render"}).status_code == 422
    preview = client.get("/api/ai-editor/motion-components/bars/preview")
    assert preview.status_code == 200 and "image/svg+xml" in preview.headers["content-type"]
    removed = client.post(url + "/operations", json={"expected_revision": 3, "dry_run": False,
                                                      "edits": [{"op": "remove_clip", "clip_id": "opening"}]})
    assert removed.status_code == 200, removed.text
    cleaned = removed.json()["timeline"]["composition"]["motion"]
    assert not cleaned["transitions"] and all(item["target"] != "opening" for item in cleaned["tracks"])


def test_director_motion_tools_require_approved_component_data(studio, tmp_path, monkeypatch):  # noqa: F811
    from sutramotion.services.ai_editor import director
    from sutramotion.services.ai_editor.objects import ObjectRequest

    client, store = studio
    _, saved, _ = fixture(client, store, tmp_path)
    timeline = Timeline.model_validate(saved["timeline"])
    assets = {item["id"]: item for item in saved["assets"]}
    approved = {"template": "bars", "labels": ["Provided A", "Provided B"], "values": [8, 12]}
    operation = {"op": "create_motion_component", "value": {"id": "approved-chart", "start_ms": 400,
                                                          "end_ms": 1300, "component": approved}}
    request = {"scope": {"kind": "project"}, "feedback": {"timestamp_ms": 400, "frame": 10},
               "instruction": "Add these approved chart inputs", "depth": "fast"}
    monkeypatch.setattr(director, "request_structured",
                        lambda *args, **kwargs: json.dumps({"summary": "Insert chart", "edits": [operation]}))
    with pytest.raises(ValueError, match="valid in-scope"):
        director.object_plan(timeline, assets, ObjectRequest.model_validate(request), project_id=saved["id"], revision=1)
    patch = director.object_plan(timeline, assets, ObjectRequest.model_validate({**request, "approved_components": [approved]}),
                                 project_id=saved["id"], revision=1)
    assert patch["edits"][0]["value"]["component"]["values"] == [8, 12]
    assert "approved-chart" not in timeline.model_dump_json()


def test_measured_beat_can_anchor_gain_through_source_evidence(studio, tmp_path):  # noqa: F811
    client, store = studio
    sound = tmp_path / "pulse.wav"
    run_ffmpeg(["-f", "lavfi", "-i", r"aevalsrc=if(lt(mod(t\,0.5)\,0.07)\,sin(2*PI*660*t)*0.4\,0):s=8000:d=7",
                "-c:a", "pcm_s16le", str(sound)])
    _, url = create(client, "Measured cue")
    asset = upload(client, store, url, sound)
    save(client, url, {"tracks": [{"id": "audio", "name": "Pulse", "kind": "audio",
                                 "clips": [{"id": "bed", "asset_id": asset, "start_ms": 0, "source_out_ms": 7000}]}]}, 0)
    result = job(client, store, url, "beats", 1, asset_id=asset)
    at = next(item["time_ms"] for item in result["result"]["onsets"] if item["time_ms"] > 450)
    cue = {"id": "pulse", "kind": "beat", "label": "Measured pulse", "time_ms": at, "source_ms": at,
           "provenance": "measured", "job_id": result["id"], "asset_id": asset, "clip_id": "bed"}
    misuse = {"op": "set_animation_cue", "value": {**cue, "time_ms": at + 1, "source_ms": at + 1}}
    assert patch(client, url, [misuse]).status_code == 422
    result = patch(client, url, [{"op": "set_animation_cue", "value": cue},
                                 {"op": "synchronize_to_beat", "id": "bed", "value": {
                                     "cue_id": "pulse", "property": "gain", "key": key(0, .7)}}])
    assert result.status_code == 200, result.text
    assert result.json()["projection"]["motion"]["tracks"][0]["keys"][0]["time_ms"] == at


@pytest.mark.provider
@pytest.mark.skipif(os.environ.get("SUTRAMOTION_TEST_HYPERFRAMES") != "1", reason="Optional HyperFrames Docker image")
def test_real_motion_transition_and_alpha_exports(studio, tmp_path):  # noqa: F811
    from PIL import Image

    client, store = studio
    smoke_test(store.root)
    url, saved, sources = fixture(client, store, tmp_path)
    result = job(client, store, url, "render", 1, backend="hyperframes")
    assert result["result"]["has_audio"] and result["result"]["full_decode"]
    output = store.path(f"job-{result['id']}.mp4")
    cached = job(client, store, url, "render", 1, backend="hyperframes")["result"]
    assert cached["cache_hit"] and cached["sha256"] == result["result"]["sha256"]
    still = tmp_path / "dissolve.png"
    run_ffmpeg(["-ss", "1.000", "-i", str(output), "-frames:v", "1", str(still)])
    with Image.open(still) as image:
        red, green, blue = image.getpixel((172, 170))
        assert abs(red - 53) < 14 and abs(green - 57) < 14 and abs(blue - 83) < 14
    import numpy as np

    from sutramotion.media.ffmpeg import _binary

    samples = np.frombuffer(subprocess.check_output([_binary("ffmpeg"), "-v", "error", "-i", str(output),
                            "-vn", "-ac", "1", "-ar", "48000", "-f", "f32le", "-"]), dtype="<f4")

    def rms(begin, end):
        return float(np.sqrt(np.mean(samples[round(begin * 48000):round(end * 48000)] ** 2)))

    gain_ratio = rms(.20, .48) / rms(.65, .74)
    duck_ratio = rms(1.39, 1.46) / rms(1.67, 1.84)
    assert .21 <= gain_ratio <= .29
    assert .16 <= duck_ratio <= .25
    timeline = Timeline.model_validate(saved["timeline"])
    alpha = tmp_path / "overlay.mov"
    extension = Extension.model_validate({"overlays": [timeline.composition["overlays"][-1]],
                                         "motion": {"tracks": [timeline.composition["motion"]["tracks"][4]]}})
    # An authored overlay with timing supplied by an audio bed. The alpha intermediate is silent.
    audio = Timeline.model_validate({"profile": timeline.profile.model_dump(), "tracks": [
        {"id": "timing", "kind": "audio", "name": "Timing bed",
         "clips": [{"id": "bed", "asset_id": next(iter(sources)), "start_ms": 0, "source_out_ms": 2000}]}]})
    verified = render(audio, {asset["id"]: asset for asset in saved["assets"]},
                      lambda item: store.asset_path(item), alpha, tmp_path / "alpha-cache", root=store.root,
                      project_id=saved["id"], revision=1, preview=False, extension=extension, format="mov")
    assert verified["full_decode"]
    rgba = np.frombuffer(subprocess.check_output([_binary("ffmpeg"), "-v", "error", "-i", str(alpha),
                           "-frames:v", "1", "-pix_fmt", "rgba", "-f", "rawvideo", "-"]), dtype=np.uint8).reshape(180, 320, 4)
    assert rgba[0, 0, 3] == 0 and 0 < int(rgba[:, :, 3].max())
    if root := os.environ.get("SUTRAMOTION_MOTION_EVIDENCE"):
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        for source in (output, alpha, still, *sources.values()):
            shutil.copyfile(source, root / ("motion.mp4" if source == output else source.name))
        (root / "projection.json").write_text(json.dumps(client.get(url + "/live", params={"revision": 1}).json()), encoding="utf-8")
        (root / "revision.json").write_text(json.dumps(saved), encoding="utf-8")
        (root / "render.json").write_text(json.dumps(result["result"]), encoding="utf-8")
        (root / "audio-metrics.json").write_text(json.dumps({"gain_ratio": gain_ratio, "duck_ratio": duck_ratio}), encoding="utf-8")
        (root / "cache-metrics.json").write_text(json.dumps({"cold_s": result["result"]["elapsed_seconds"],
                                                            "cached_s": cached["elapsed_seconds"]}), encoding="utf-8")


@pytest.mark.provider
@pytest.mark.skipif(os.environ.get("SUTRAMOTION_MOTION_THREE") != "1", reason="Optional native Three.js renderer")
def test_native_product_intermediate(tmp_path):
    from PIL import Image, ImageChops
    from test_three_film import FORMAT, SCENE

    from sutramotion.models.cuemap import CueMap
    from sutramotion.nodes import three_film
    from sutramotion.services.ai_editor.media import inspect

    output = tmp_path / "product-turntable.mp4"
    cues = CueMap(scene_id="product", total_frames=40, cues={}, segments=[])
    scene = {**SCENE, "title": "Product turntable", "params": {"cards": ["Device"]}}
    device = three_film.render(scene, FORMAT, cues, output, True, device="cpu",
                               product=three_film.ProductShot(shape="device", color="#45bfb7", turns=.75, explode=.7))
    assert device == "cpu" and inspect(output)["duration_ms"] > 1200
    first, last = tmp_path / "product-first.png", tmp_path / "product-last.png"
    for seconds, filename in [("0.100", first), ("0.900", last)]:
        run_ffmpeg(["-ss", seconds, "-i", str(output), "-frames:v", "1", str(filename)])
    with Image.open(first) as a, Image.open(last) as b:
        assert ImageChops.difference(a, b).getbbox()
    if root := os.environ.get("SUTRAMOTION_MOTION_EVIDENCE"):
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        for file in (output, first, last):
            shutil.copyfile(file, root / file.name)


@pytest.mark.provider
@pytest.mark.skipif(os.environ.get("SUTRAMOTION_MOTION_BROWSER") != "1", reason="Optional local Chromium verification")
def test_motion_browser_against_real_editor_api(studio, tmp_path):  # noqa: F811
    import uvicorn

    from sutramotion.api import app as api_app

    client, store = studio
    url, _, _ = fixture(client, store, tmp_path)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(api_app.app, log_level="error", lifespan="off"))
        api = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        api.start()
        try:
            root = Path(__file__).resolve().parents[1]
            environment = {**os.environ, "SUTRAMOTION_MOTION_URL": f"http://127.0.0.1:{port}/web/ai-editor.html",
                           "SUTRAMOTION_MOTION_PROJECT": url.rsplit("/", 1)[-1]}
            result = subprocess.run(["node", "--test", "tests/motion.browser.cjs"], cwd=root, env=environment,
                                    capture_output=True, text=True, timeout=90, check=False)
            assert result.returncode == 0, result.stdout + result.stderr
        finally:
            server.should_exit = True
            api.join(5)

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
from test_ai_editor import create, job, studio, upload  # noqa: F401
from test_hyperframes import EXTENSION

from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services.ai_editor.hyperframes.runtime import smoke_test
from sutramotion.services.ai_editor.media import sha256


def cut(asset, *, large=False):
    return {"profile": {"width": 1920 if large else 320, "height": 1080 if large else 180, "fps": 25}, "tracks": [
        {"id": "picture", "name": "Picture", "kind": "video", "clips": [
            {"id": "first", "asset_id": asset, "start_ms": 0, "source_in_ms": 174, "source_out_ms": 1199, "speed": 1.25,
             "crop": {"x": .1, "y": .1, "width": .8, "height": .8}},
            {"id": "second", "asset_id": asset, "start_ms": 840, "source_in_ms": 420, "source_out_ms": 1380},
        ]},
        {"id": "captions", "name": "Captions", "kind": "caption", "cues": [
            {"id": "cue", "start_ms": 400, "end_ms": 1200, "text": "Shared composition clock"},
        ]},
    ], "composition": EXTENSION}


def make_source(file, *, large=False):
    size = "1920x1080" if large else "320x180"
    run_ffmpeg(["-f", "lavfi", "-i", f"color=c=0x183e58:s={size}:r=25:d=2",
                "-f", "lavfi", "-i", "sine=frequency=480:sample_rate=48000:duration=2",
                "-filter_threads", "2", "-vf", ("select='not(mod(n,3)) + not(mod(n,4))',"
                "drawbox=x=iw/8:y=ih/5:w=iw/4:h=ih/4:color=0xaedbf1:t=fill,"
                "drawbox=x=iw*3/4:y=ih/5:w=iw/8:h=ih/6:color=0xee3d71:t=fill:enable='not(mod(n,2))'"),
                "-af", "volume=volume=0:enable='not(between(t,0.52,0.7)+between(t,1.2,1.34))'",
                "-fps_mode", "vfr", "-c:v", "libx264", "-preset", "ultrafast", "-threads", "2",
                "-c:a", "aac", str(file)], timeout=45)


def save(client, url, timeline, expected):
    response = client.post(url + "/revisions", json={"expected_revision": expected, "timeline": timeline})
    assert response.status_code == 201, response.text
    return response.json()


def test_revision_patch_background_layer_crop_and_stale_rejection(studio, tmp_path):  # noqa: F811
    client, store = studio
    source = tmp_path / "fixture.mp4"
    make_source(source)
    _, url = create(client)
    asset = upload(client, store, url, source)
    saved = save(client, url, cut(asset), 0)
    opened = client.get(url + "/live", params={"revision": 1}).json()
    assert [item["id"] for item in opened["upsert"]] == ["first", "second", "title", "diagram", "node", "arrow", "target", "cue"]
    assert [layer["frames"] for layer in opened["upsert"][:2]] == [[0, 21], [21, 45]]
    assert "clip-path:inset(" in opened["upsert"][0]["style"]
    assert opened["assets"][asset]["proxies"] == []
    timeline = saved["timeline"]
    timeline["composition"]["background"] = "#202028"
    timeline["composition"]["overlays"][0]["text"] = "Changed title"
    save(client, url, timeline, 1)
    patch = client.get(url + "/live", params={"revision": 2, "since": 1}).json()
    assert patch["background"] == "#202028"
    assert [layer["id"] for layer in patch["upsert"]] == ["title"]
    assert patch["remove"] == []
    assert client.get(url + "/live", params={"revision": 1}).status_code == 409
    assert client.post(url + "/revisions", json={"expected_revision": 1, "timeline": timeline}).status_code == 409
    assert client.post(url + "/jobs", json={"kind": "render", "expected_revision": 2}).status_code == 422
    alternate = {**timeline["tracks"][0], "id": "alternate", "solo": True,
                 "clips": [{**timeline["tracks"][0]["clips"][0], "id": "solo-picture"}]}
    timeline["tracks"].append(alternate)
    timeline["tracks"][1]["muted"] = True
    save(client, url, timeline, 2)
    solo = client.get(url + "/live", params={"revision": 3, "since": 2}).json()
    assert set(solo["remove"]) == {"first", "second", "cue"}
    assert solo["upsert"][0]["id"] == "solo-picture"
    store.path(f"asset-{asset}.mp4").unlink()
    assert not client.get(url + "/live", params={"revision": 3}).json()["assets"][asset]["available"]


@pytest.mark.slow
def test_vfr_proxy_range_cache_thumbnail_and_invalidation(studio, tmp_path):  # noqa: F811
    client, store = studio
    source = tmp_path / "large.mp4"
    make_source(source, large=True)
    _, url = create(client)
    asset = upload(client, store, url, source)
    original = store.path(f"asset-{asset}.mp4")
    original_hash = sha256(original)
    save(client, url, cut(asset, large=True), 0)
    created = job(client, store, url, "proxy", 1, proxy_size=540, asset_id=asset)["result"]
    assert created["width"] == 540 and created["audio"] and created["max_drift_ms"] <= 3
    assert created["frames"] < 50
    endpoint = f"{url}/assets/{asset}/proxy/540"
    assert client.get(endpoint + "/video", headers={"Range": "bytes=0-63"}).status_code == 206
    assert client.get(endpoint + "/thumbnail").content.startswith(b"\xff\xd8")
    hit = job(client, store, url, "proxy", 1, proxy_size=540, asset_id=asset)["result"]
    assert hit["cache_hit"] and hit["sha256"] == created["sha256"] and sha256(original) == original_hash
    assert client.get(url + "/live", params={"revision": 1}).json()["assets"][asset]["proxies"] == [540]
    if dest := os.environ.get("SUTRAMOTION_LIVE_EVIDENCE"):
        evidence = Path(dest)
        evidence.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, evidence / "large-original.mp4")
        (evidence / "large-proxy.mp4").write_bytes(client.get(endpoint + "/video").content)
        (evidence / "proxy.json").write_text(json.dumps(created, indent=2), encoding="utf-8")
    with original.open("ab") as stream:
        stream.write(b"changed")
    assert client.get(endpoint + "/video").status_code == 404
    assert client.get(url + "/live", params={"revision": 1}).json()["assets"][asset]["proxies"] == []


@pytest.mark.provider
@pytest.mark.skipif(os.environ.get("SUTRAMOTION_TEST_HYPERFRAMES") != "1", reason="Requires the optional HyperFrames image")
def test_export_from_saved_live_revision(studio, tmp_path):  # noqa: F811
    client, store = studio
    smoke_test(store.root)
    source = tmp_path / "source.mp4"
    make_source(source)
    _, url = create(client)
    asset = upload(client, store, url, source)
    saved = save(client, url, cut(asset), 0)
    projection = client.get(url + "/live", params={"revision": 1}).json()
    rendered = job(client, store, url, "render", 1, backend="hyperframes")
    document = rendered["result"]["composition"]
    assert projection["upsert"] == document["layers"]
    assert rendered["result"]["full_decode"] and rendered["result"]["has_audio"]
    preview = job(client, store, url, "preview", 1, backend="hyperframes", start_ms=160, end_ms=300)
    assert preview["result"]["composition"]["frame_range"] == [4, 8]
    if dest := os.environ.get("SUTRAMOTION_LIVE_EVIDENCE"):
        evidence = Path(dest)
        evidence.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, evidence / "source.mp4")
        shutil.copyfile(store.path(f"job-{rendered['id']}.mp4"), evidence / "export.mp4")
        shutil.copyfile(store.path(f"job-{preview['id']}.mp4"), evidence / "range.mp4")
        for name, value in (("projection", projection), ("render", rendered["result"]), ("timeline", saved["timeline"])):
            (evidence / (name + ".json")).write_text(json.dumps(value, indent=2), encoding="utf-8")

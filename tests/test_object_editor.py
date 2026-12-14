from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import threading
from copy import deepcopy
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from test_ai_editor import create, job, studio, upload, work  # noqa: F401
from test_live_composition import cut, make_source, save

from sutramotion.services.ai_editor import director
from sutramotion.services.ai_editor.hyperframes.runtime import smoke_test


def fixture(client, store, tmp_path):
    source = tmp_path / "source.mp4"
    make_source(source)
    presenter = tmp_path / "presenter.png"
    layer = Image.new("RGBA", (320, 180))
    brush = ImageDraw.Draw(layer)
    brush.ellipse((136, 32, 183, 84), fill="#efae77")
    brush.rounded_rectangle((115, 78, 204, 164), 20, fill="#692dcc")
    layer.save(presenter)
    _, url = create(client)
    picture = upload(client, store, url, source)
    asset = upload(client, store, url, presenter)
    timeline = deepcopy(cut(picture))
    timeline["composition"]["overlays"].extend([
        {"id": "lower", "kind": "shape", "color": "#b35be5", "start_ms": 0, "end_ms": 700,
         "transform": {"x": -.28, "y": .32}},
        {"id": "logo", "kind": "image", "asset_id": asset, "start_ms": 0, "end_ms": 1800,
         "width": .2, "height": .2, "transform": {"x": .3, "y": -.3}},
    ])
    timeline["tracks"].append({"id": "presenter-track", "kind": "video", "name": "Presenter",
                               "clips": [{"id": "presenter", "asset_id": asset, "start_ms": 0, "source_out_ms": 1800}]})
    saved = save(client, url, timeline, 0)
    return url, saved["timeline"], asset, source, presenter


def op(name, key=None, value=None):
    return {"op": name, **({"id": key} if key else {}), "value": value}


def patch(client, url, edits, *, revision=1, action="preview_patch", scope=None, proposal=None):
    body = {"expected_revision": revision, "action": action}
    if proposal:
        body["proposal_id"] = proposal
    else:
        body.update(edits=edits, scope=scope or {"kind": "project"})
    return client.post(url + "/object-patch", json=body)


def layers(project):
    return {item["id"]: item for item in project["upsert"]}


def test_acceptance_edits_preserve_unrelated_objects_and_undo(studio, tmp_path):  # noqa: F811
    client, store = studio
    url, before, _, _, _ = fixture(client, store, tmp_path)
    original = layers(client.get(url + "/live", params={"revision": 1}).json())
    edits = [
        op("set_scale", "title", .8), op("set_color", "title", "#ffce46"),
        op("set_position", "lower", {"x": .28, "y": .32}), op("set_scale", "logo", .6),
        op("update_animation", "cue", {"mode": "rise", "delay_ms": 120}), op("set_background", value="#260e29"),
        op("duplicate_object", "lower", "lowerCopy"), op("set_layer_order", "lowerCopy", 1),
    ]
    response = patch(client, url, edits)
    assert response.status_code == 200, response.text
    projected = response.json()["projection"]
    after = layers(projected)
    assert projected["background"] == "#260e29"
    assert after["title"]["transform"]["scale"] == .8
    assert "color:#ffce46" in after["title"]["art_style"]
    assert after["lower"]["transform"]["x"] == .28
    assert after["logo"]["transform"]["scale"] == .6
    assert after["cue"]["animation_start"] == after["cue"]["frames"][0] + 3
    assert after["lowerCopy"]["z_index"] < after["presenter"]["z_index"]
    assert after["presenter"] == original["presenter"]
    for key in ("first", "second", "diagram", "node", "arrow", "target"):
        assert after[key] == original[key]
    assert client.get(url).json()["timeline"] == before
    assert {item["kind"] for item in client.get(url + "/jobs").json()} == {"ingest"}
    committed = patch(client, url, edits, action="commit_revision")
    assert committed.status_code == 200, committed.text
    assert committed.json()["revision"] == 2
    one_range = {"kind": "range", "interval": [0, 750]}
    assert patch(client, url, [op("set_opacity", "lower", .5)], revision=2, scope=one_range).status_code == 200
    assert patch(client, url, [op("set_opacity", "logo", .5)], revision=2, scope=one_range).status_code == 422
    assert client.post(url + "/restore", json={"expected_revision": 2, "revision": 1}).status_code == 201
    assert client.get(url).json()["timeline"] == before


def test_duplicate_animated_title_and_retime_copy(studio, tmp_path):  # noqa: F811
    client, store = studio
    url, timeline, _, _, _ = fixture(client, store, tmp_path)
    composition = timeline["composition"]
    composition["objects"] = {"title": {"animation_delay_ms": 80}}
    composition["motion"] = {
        "tracks": [{"target": "title", "property": "opacity", "keys": [
            {"time_ms": 0, "value": .2, "ease": "bezier", "bezier": [.2, .4, .6, .8]},
            {"time_ms": 600, "value": 1},
        ]}],
        "effects": {"title": {"shadow": True}},
    }
    before = save(client, url, timeline, 1)["timeline"]
    edits = [op("duplicate_object", "title", "titleCopy"), op("shift_object_timing", "titleCopy", 480)]
    scope = {"kind": "selection", "ids": ["title"]}
    preview = patch(client, url, edits, revision=2, scope=scope)
    assert preview.status_code == 200, preview.text
    projection = preview.json()["projection"]
    assert layers(projection)["titleCopy"]["frames"] == [12, 27]
    motion = projection["motion"]
    original, copied = motion["tracks"]
    assert copied == {**original, "target": "titleCopy", "keys": [
        {**key, "time_ms": key["time_ms"] + 480} for key in original["keys"]
    ]}
    assert motion["effects"]["titleCopy"] == motion["effects"]["title"]
    assert client.get(url).json()["timeline"] == before

    committed = patch(client, url, edits, revision=2, action="commit_revision", scope=scope)
    assert committed.status_code == 200, committed.text
    after = client.get(url).json()["timeline"]
    assert after["composition"]["motion"] == motion
    assert after["composition"]["objects"]["titleCopy"] == before["composition"]["objects"]["title"]
    assert client.post(url + "/restore", json={"expected_revision": 3, "revision": 2}).status_code == 201
    assert client.get(url).json()["timeline"] == before
    assert client.post(url + "/restore", json={"expected_revision": 4, "revision": 3}).status_code == 201
    assert client.get(url).json()["timeline"] == after


def test_shift_group_and_child_with_absolute_animation_times(studio, tmp_path):  # noqa: F811
    client, store = studio
    url, timeline, _, _, _ = fixture(client, store, tmp_path)
    composition = timeline["composition"]
    group = composition["overlays"][1]
    group["children"].append({
        "id": "words", "kind": "component", "start_ms": 80, "end_ms": 640,
        "component": {"template": "word-reveal", "words": [
            {"text": "One", "time_ms": 1120}, {"text": "Two", "time_ms": 1280},
        ]},
    })
    composition["motion"] = {
        "tracks": [{"target": target, "property": prop, "keys": [{"time_ms": time, "value": .5}]}
                   for target, prop, time in [("diagram", "opacity", 1800), ("node", "x", 1720),
                                               ("words", "opacity", 1120), ("__camera", "x", 1200)]],
        "effects": {"node": {"shadow": True}},
        "cues": [{"id": "anchor", "kind": "event", "label": "Beat", "time_ms": 1200}],
    }
    before = save(client, url, timeline, 1)["timeline"]
    edits = [op("shift_object_timing", "diagram", -400), op("shift_object_timing", "words", 80)]
    scope = {"kind": "selection", "ids": ["diagram", "words"]}
    response = patch(client, url, edits, revision=2, action="commit_revision", scope=scope)
    assert response.status_code == 200, response.text
    after = client.get(url).json()["timeline"]["composition"]
    moved = after["overlays"][1]
    word_layer = moved["children"][-1]
    assert (moved["start_ms"], moved["end_ms"]) == (600, 1400)
    assert moved["children"][:-1] == before["composition"]["overlays"][1]["children"][:-1]
    assert (word_layer["start_ms"], word_layer["end_ms"]) == (160, 720)
    assert [word["time_ms"] for word in word_layer["component"]["words"]] == [800, 960]
    assert [track["keys"][0]["time_ms"] for track in after["motion"]["tracks"]] == [1400, 1320, 800, 1200]
    assert after["motion"]["cues"] == before["composition"]["motion"]["cues"]

    for target, amount in [("diagram", 440), ("diagram", -640), ("words", 120)]:
        invalid = patch(client, url, [op("shift_object_timing", target, amount)], revision=3,
                        action="commit_revision", scope=scope)
        assert invalid.status_code == 422, invalid.text
    current = client.get(url).json()
    assert current["revision"] == 3
    assert current["timeline"]["composition"] == after

    duplicate = [op("duplicate_object", "diagram", "diagramCopy")]
    preview = patch(client, url, duplicate, revision=3, scope=scope)
    assert preview.status_code == 200, preview.text
    projection = preview.json()["projection"]
    children = [layer for layer in projection["upsert"] if layer.get("parent_id") == "diagramCopy"]
    copied_ids = {child["id"]: layer["id"] for child, layer in zip(moved["children"], children, strict=True)}
    assert len(set(copied_ids.values()) - copied_ids.keys()) == len(moved["children"])
    assert projection["motion"]["effects"][copied_ids["node"]] == after["motion"]["effects"]["node"]
    committed = patch(client, url, duplicate, revision=3, action="commit_revision", scope=scope)
    assert committed.status_code == 200, committed.text
    composition = client.get(url).json()["timeline"]["composition"]
    group_copy = composition["overlays"][-1]
    assert group_copy == {**moved, "id": "diagramCopy", "children": [
        {**child, "id": copied_ids[child["id"]]} for child in moved["children"]
    ]}
    expected_tracks = [{**track, "target": target} for track, target in zip(
        after["motion"]["tracks"], ["diagramCopy", copied_ids["node"], copied_ids["words"]]
    )]
    assert composition["motion"]["tracks"] == after["motion"]["tracks"] + expected_tracks


def test_scopes_locks_groups_stale_and_overlap(studio, tmp_path):  # noqa: F811
    client, store = studio
    url, _, _, _, _ = fixture(client, store, tmp_path)
    scope = {"kind": "selection", "ids": ["title"]}
    assert patch(client, url, [op("set_scale", "another", .8)], scope=scope).status_code == 422
    assert patch(client, url, [op("set_scale", "lower", .8)], scope=scope).status_code == 422
    assert patch(client, url, [op("set_scale", "title", 999)], scope=scope).status_code == 422
    assert patch(client, url, [op("set_scale", "title", "0.8")], scope=scope).status_code == 422
    assert patch(client, url, [op("set_lock", "title", True)], scope=scope, action="commit_revision").status_code == 200
    assert patch(client, url, [op("set_color", "title", "#ffffff")], scope=scope).status_code == 409
    assert patch(client, url, [op("set_color", "title", "#ffffff")], scope=scope, revision=2).status_code == 422
    locked = client.get(url).json()["timeline"]
    locked["composition"]["overlays"][0]["text"] = "Unauthorized"
    assert client.post(url + "/revisions", json={"expected_revision": 2, "timeline": locked}).status_code == 422
    group = op("group_objects", value={"id": "graphicGroup", "ids": ["lower", "logo"]})
    assert patch(client, url, [group], revision=2, action="commit_revision").status_code == 200
    result = patch(client, url, [op("ungroup_objects", "graphicGroup")], revision=3)
    assert result.status_code == 200, result.text
    assert layers(result.json()["projection"])["logo"]["parent_id"] is None
    query = {"expected_revision": 3, "scope": {"kind": "project"},
             "feedback": {"timestamp_ms": 400, "frame": 10, "region": [.1, .1, .9, .9], "candidates": ["title", "lower"]}}
    assert client.post(url + "/object-inspection", json=query).status_code == 422
    query["scope"] = scope
    result = client.post(url + "/object-inspection", json=query).json()
    assert result["objects"][0]["id"] == "title" and result["objects"][0]["locked"]
    assert result["objects"][0]["editable"] == []
    assert patch(client, url, [op("add_image", value={"id": "x", "asset_id": "foreign", "start_ms": 0,
                                                      "end_ms": 700})], revision=3).status_code == 422


def test_worker_model_contract_scope_and_private_proposal(studio, tmp_path, monkeypatch):  # noqa: F811
    client, store = studio
    url, before, _, _, _ = fixture(client, store, tmp_path)
    checked = []
    responses = iter([
        "{ malformed",
        {"summary": "Invalid first response", "edits": [op("set_scale", "lower", .8)]},
        {"summary": "Shrink title by 20%", "edits": [op("set_scale", "title", .8)]},
    ])

    def completion(provider, messages, schema, **options):
        checked.append((messages, schema, options))
        reply = next(responses)
        return reply if isinstance(reply, str) else json.dumps(reply)

    monkeypatch.setattr(director, "request_structured", completion)
    payload = {"scope": {"kind": "selection", "ids": ["title"]},
               "feedback": {"timestamp_ms": 200, "frame": 5},
               "instruction": "Make the selected title 20% smaller", "depth": "studio"}
    queued = client.post(url + "/object-proposals", json={"expected_revision": 1, "request": payload})
    assert queued.status_code == 202, queued.text
    # Run through the same worker and job results API as the editor.
    finished = work(store, queued.json()["id"])
    assert finished["state"] == "completed", finished["error"]
    assert len(checked) == 3
    assert sum(settings["max_tokens"] for _, _, settings in checked) <= 2300
    assert all(settings["include_load_grace"] is False for _, _, settings in checked)
    result = client.get(url + "/jobs/" + queued.json()["id"]).json()
    assert result["result"]["model_input"] == "object metadata only"
    assert result["result"]["edits"] == [op("set_scale", "title", .8)]
    assert client.get(url).json()["timeline"] == before
    proposal = queued.json()["id"]
    drafted = patch(client, url, [], proposal=proposal)
    assert drafted.status_code == 200, drafted.text
    assert layers(drafted.json()["projection"])["title"]["transform"]["scale"] == .8
    assert patch(client, url, [], action="commit_revision", proposal=proposal).status_code == 200
    assert patch(client, url, [], action="commit_revision", proposal=proposal, revision=2).status_code == 409


@pytest.mark.provider
@pytest.mark.skipif(os.environ.get("SUTRAMOTION_TEST_HYPERFRAMES") != "1", reason="Optional HyperFrames image")
def test_real_object_render(studio, tmp_path):  # noqa: F811
    client, store = studio
    smoke_test(store.root)
    url, _, asset, source, presenter = fixture(client, store, tmp_path)
    changes = [op("set_scale", "title", .8), op("set_color", "title", "#ffce46"),
               op("set_layer_order", "lower", 1), op("set_position", "lower", {"x": 0, "y": .28}),
               op("update_animation", "cue", {"mode": "rise", "delay_ms": 160})]
    assert patch(client, url, changes, action="commit_revision").status_code == 200
    rendered = job(client, store, url, "render", 2, backend="hyperframes")
    result = rendered["result"]
    assert result["full_decode"] and result["has_audio"]
    projection = client.get(url + "/live", params={"revision": 2}).json()
    assert layers(projection)["logo"]["image_asset_id"] == asset
    assert projection["upsert"] == result["composition"]["layers"]
    from sutramotion.media.ffmpeg import run_ffmpeg

    still = tmp_path / "layer-order.png"
    run_ffmpeg(["-ss", "0.320", "-i", str(store.path(f"job-{rendered['id']}.mp4")), "-frames:v", "1", str(still)])
    with Image.open(still) as frame:
        assert max(abs(x - y) for x, y in zip(frame.getpixel((160, 140)), (105, 45, 204), strict=True)) < 20
        assert max(abs(x - y) for x, y in zip(frame.getpixel((85, 140)), (179, 91, 229), strict=True)) < 20
    if target := os.environ.get("SUTRAMOTION_OBJECT_EVIDENCE"):
        target = Path(target)
        target.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(store.path(f"job-{rendered['id']}.mp4"), target / "object-render.mp4")
        shutil.copyfile(source, target / "source.mp4")
        shutil.copyfile(presenter, target / "presenter.png")
        shutil.copyfile(still, target / "layer-order.png")
        (target / "projection.json").write_text(json.dumps(projection, indent=2), encoding="utf-8")


@pytest.mark.provider
@pytest.mark.skipif(os.environ.get("SUTRAMOTION_OBJECT_BROWSER") != "1", reason="Requires Node and Chromium")
def test_object_editor_browser(studio, tmp_path, monkeypatch):  # noqa: F811
    import uvicorn

    from sutramotion.api import app as api_app
    from sutramotion.jobs.worker import run_loop
    from sutramotion.services.ai_editor.jobs import handle

    client, store = studio
    url, _, _, _, _ = fixture(client, store, tmp_path)
    def unexpected(*args, **kwargs):
        raise AssertionError("Offline language rules should never contact the model")

    monkeypatch.setattr(director, "request_structured", unexpected)
    stopped = threading.Event()
    worker = threading.Thread(target=run_loop,
                              args=(store.queue, lambda row: handle(store.root, store.queue, row)),
                              kwargs={"stop": stopped.is_set, "poll_seconds": .02}, daemon=True)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(api_app.app, log_level="error", lifespan="off"))
        # Uvicorn normally installs signal handlers. This server belongs to the test thread.
        api = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        api.start()
        worker.start()
        try:
            root = Path(__file__).resolve().parents[1]
            environment = {**os.environ, "SUTRAMOTION_OBJECT_BROWSER_URL": f"http://127.0.0.1:{port}/web/ai-editor.html",
                           "SUTRAMOTION_OBJECT_PROJECT": url.rsplit("/", 1)[-1], "SUTRAMOTION_OBJECT_BROWSER_PROFILE": "rules"}
            result = subprocess.run(["node", "--test", "tests/object.browser.cjs"], cwd=root,
                                    env=environment, capture_output=True, text=True, timeout=90, check=False)
            assert result.returncode == 0, result.stdout + result.stderr
        finally:
            stopped.set()
            server.should_exit = True
            api.join(5)
            worker.join(5)

"""Opt-in verification using previously approved local DJI originals and a real local gateway."""
from __future__ import annotations

import json
import os
from pathlib import Path
from time import perf_counter

import pytest
from test_ai_editor import create, job, studio, work  # noqa: F401

from sutramotion.gpu import gateway
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services.ai_editor import critic, media
from sutramotion.services.ai_editor.hyperframes.runtime import smoke_test


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def ingest(client, store, url, path):
    data = path.read_bytes()
    ticket = checked(client.post(url + "/uploads", json={"name": path.name, "size": len(data),
                     "license": "Private local verification using previously approved DJI footage"}), 201)
    endpoint = f"{url}/uploads/{ticket['id']}"
    assert checked(client.put(endpoint, params={"offset": 0}, content=data))["received"] == len(data)
    queued = checked(client.post(endpoint + "/finish"), 202)
    final = work(store, queued["id"])
    assert final["state"] == "completed", final["error"]
    return checked(client.get(f"{url}/jobs/{queued['id']}"))["result"]["asset_id"]


def layer_map(projection):
    return {layer["id"]: layer for layer in projection["upsert"]}


@pytest.mark.provider
@pytest.mark.skipif(os.environ.get("SUTRAMOTION_PHASE6_LIVE") != "1", reason="Requires approved footage and an active local gateway")
def test_approved_flight_through_live_qwen_and_visual_review(studio, tmp_path, monkeypatch):  # noqa: F811
    client, store = studio
    monkeypatch.setattr(gateway, "SETTINGS", tmp_path / "phase6-gateway.json")
    gateway.save(os.environ["SUTRAMOTION_PHASE6_GATEWAY"], os.environ["SUTRAMOTION_PHASE6_QWEN"])
    monkeypatch.setenv("SUTRAMOTION_EDITOR_FAST_MODEL", gateway.provider().model)
    monkeypatch.setenv("SUTRAMOTION_EDITOR_CREATIVE_MODEL", gateway.provider().model)
    monkeypatch.setenv("SUTRAMOTION_EDITOR_REVIEW_MODEL", os.environ["SUTRAMOTION_PHASE6_REVIEWER"])
    status = gateway.status()
    assert status["connected"], status["error"]
    assert "qwen" in status["model"].lower()
    assert {status["model"], critic.configured_model()} <= {item["id"] for item in status["models"]}

    source_record = Path(os.environ["SUTRAMOTION_PHASE6_APPROVED_EVIDENCE"]).resolve(strict=True)
    sources = json.loads(source_record.read_text(encoding="utf-8"))["sources"]
    assert len(sources) == 2
    hashes = {row["id"]: row["sha256"] for row in sources}
    originals = {identifier: source_record.parent / "studio/data/ai-editor" / f"asset-{identifier}.mp4" for identifier in hashes}
    assert {key: media.sha256(path) for key, path in originals.items()} == hashes
    smoke_test(store.root)
    _, url = create(client, "Private flight editing verification")
    assets = []
    lineage = []
    for number, (identifier, from_ms) in enumerate(zip(hashes, (650, 9000), strict=True), 1):
        clip = tmp_path / f"approved-flight-{number}.mp4"
        run_ffmpeg(["-ss", str(from_ms / 1000), "-i", str(originals[identifier]), "-t", "4.2",
                    "-map", "0:v:0", "-an", "-vf", "scale=1280:720,fps=30", "-c:v", "libx264",
                    "-threads", "2", "-crf", "22", "-movflags", "+faststart", str(clip)])
        asset = ingest(client, store, url, clip)
        assets.append(asset)
        lineage.append({"original_sha256": hashes[identifier], "source_interval_ms": [from_ms, from_ms + 4200],
                        "asset_id": asset, "asset_sha256": media.sha256(clip)})

    evidence = Path(os.environ["SUTRAMOTION_PHASE6_EVIDENCE"])
    evidence.mkdir(parents=True, exist_ok=True)

    def record(step, result):
        (evidence / f"{step}.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    record("approved-inputs", lineage)
    brief = f"Opening shot ID: {assets[1]}. Following shot ID: {assets[0]}. Use both in exactly that order. Keep the title restrained."
    body = {"expected_revision": 0, "ref": {"id": "fpv-cinematic"}, "asset_ids": assets, "target_ms": 6200,
            "title": "A Coastal Flight", "brief": brief}

    def draft(use_model):
        label = "skill-qwen" if use_model else "skill-rules"
        queued = checked(client.post(url + "/skill-runs", json={**body, "use_model": use_model}), 202)
        start = perf_counter()
        with gateway.counting("phase6", label):
            complete = work(store, queued["id"])
        assert complete["state"] == "completed", complete["error"]
        result = checked(client.get(f"{url}/skill-runs/{queued['id']}"))
        record(label, {"worker_seconds": round(perf_counter() - start, 2), **result["result"]})
        return result

    rules = draft(False)
    proposed = draft(True)
    planned = next(stage["evidence"] for stage in proposed["result"]["evidence"] if stage["stage"].startswith("Plan"))
    assert planned["model"]["state"] == "reviewed"
    assert [cut[0] for cut in planned["shots"]] == assets[::-1]
    skill_live = checked(client.get(f"{url}/skill-runs/{proposed['id']}/live"))
    record("skill-live", skill_live)
    assert skill_live["duration_ms"] > 0 and checked(client.get(url))["revision"] == 0
    assert rules["result"]["technical"]["state"] == "passed"
    committed = checked(client.post(f"{url}/skill-runs/{proposed['id']}/decision",
                        json={"action": "accept", "expected_revision": 0, "note": "Approved scoped test edit"}))
    assert committed["revision"] == 1

    original = layer_map(checked(client.get(url + "/live", params={"revision": 1})))
    title = next(key for key in original if key.endswith("-title"))
    request = {"scope": {"kind": "selection", "ids": [title]}, "feedback": {"timestamp_ms": 500, "frame": 15},
               "instruction": "Change only the selected title's text color to #FFD166.", "depth": "professional",
               "tool_budget": 1}
    queued = checked(client.post(url + "/object-proposals", json={"expected_revision": 1, "request": request}), 202)
    with gateway.counting("phase6", "object-qwen"):
        state = work(store, queued["id"])
    record("model-usage", gateway.request_log())
    assert state["state"] == "completed", state["error"]
    proposal = checked(client.get(f"{url}/jobs/{queued['id']}"))["result"]
    record("object-qwen", proposal)
    assert proposal["model_input"] == "object metadata only"
    assert all(edit["id"] == title for edit in proposal["edits"])
    patch = {"expected_revision": 1, "proposal_id": queued["id"]}
    preview = checked(client.post(url + "/object-patch", json={**patch, "action": "preview_patch"}))["projection"]
    record("object-live", preview)
    updated = layer_map(preview)
    assert "color:#ffd166" in updated[title]["art_style"].lower()
    assert {key: val for key, val in updated.items() if key != title} == {key: val for key, val in original.items() if key != title}
    assert checked(client.get(url))["revision"] == 1
    assert not ({"preview", "render"} & {row["kind"] for row in checked(client.get(url + "/jobs"))})
    styled = checked(client.post(url + "/object-patch", json={**patch, "action": "commit_revision"}))
    assert styled["revision"] == 2

    rendered = job(client, store, url, "render", 2, backend="hyperframes")
    record("export", rendered["result"])
    assert rendered["result"]["full_decode"]
    assert (rendered["result"]["width"], rendered["result"]["height"], rendered["result"]["fps"]) == (1920, 1080, 30)
    out = client.get(f"{url}/jobs/{rendered['id']}/media")
    assert out.status_code == 200 and out.content
    (evidence / "private-export.mp4").write_bytes(out.content)
    with gateway.counting("phase6", "visual-review"):
        review = job(client, store, url, "review", 2, source_job_id=rendered["id"], vision=True,
                     brief="Review three frames of the coastal-flight edit, including title readability and visible artifacts.")
    record("visual-review", review["result"])
    visual = review["result"]["critic"]
    assert visual["state"] == "reviewed", visual
    assert len(visual["sample_frames"]) >= 3
    assert checked(client.get(url))["revision"] == 2
    assert {key: media.sha256(path) for key, path in originals.items()} == hashes
    record("verification", {"revisions": [0, 1, 2], "unchanged_originals": True,
                             "usage": gateway.request_log(), "planning_model": status["model"],
                             "visual_model": visual["model"], "mp4_sha256": media.sha256(evidence / "private-export.mp4")})

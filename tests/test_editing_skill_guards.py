from __future__ import annotations

import json

import pytest
from test_ai_editor import create, studio, upload, work  # noqa: F401
from test_editing_skills import footage, request_run  # noqa: F401

from sutramotion.jobs.worker import JobRejected
from sutramotion.services import drafting
from sutramotion.services.ai_editor import critic, skill_execution, stabilization


def test_script_only_and_scoped_model_request(studio, footage, monkeypatch):  # noqa: F811
    client, store = studio
    _, url = create(client)
    script = request_run(client, store, url, "minimal-editorial", script="Start with the title. Explain the next step.")
    evidence = script["result"]["evidence"]
    planning = next(item["evidence"] for item in evidence if item["stage"].startswith("Plan"))
    assert planning["generated_source"].endswith("-plate") and planning["caption_timing"] == "estimated-script"
    assets = [upload(client, store, url, item) for item in footage]

    def structured(provider, messages, schema, **options):
        scope = json.loads(messages[1]["content"])
        assert provider is None and options["role"] == "editor-director" and options["max_tokens"] == 350
        assert set(scope) == {"brief", "style_instructions", "sources", "approved_preferences", "workflow"}
        assert len(scope["style_instructions"]) <= 3 and scope["approved_preferences"] == []
        assert [item["id"] for item in scope["sources"]] == assets
        options["metrics"]["prompt_tokens"] = 123
        return schema(order=assets if scope["brief"] else assets[::-1], rationale="Mock model order.").model_dump_json()

    monkeypatch.setattr(drafting, "request_structured", structured)
    result = request_run(client, store, url, "minimal-editorial", asset_ids=assets, use_model=True)
    planning = next(item["evidence"] for item in result["result"]["evidence"] if item["stage"].startswith("Plan"))
    assert planning["model"]["prompt_tokens"] == 123 and planning["model"]["milliseconds"] >= 0
    assert [item[0] for item in planning["shots"]] == assets[::-1]

    brief = f"Opening shot ID: {assets[1]}. Following shot ID: {assets[0]}. Use both in exactly that order."
    explicit = request_run(client, store, url, "minimal-editorial", asset_ids=assets, brief=brief, use_model=True)
    planning = next(item["evidence"] for item in explicit["result"]["evidence"] if item["stage"].startswith("Plan"))
    assert [item[0] for item in planning["shots"]] == assets[::-1]
    assert planning["model"]["order_source"] == "explicit-brief"

    exact_cut = [{"asset_id": assets[1], "in_ms": 350, "out_ms": 2150}]
    manual = request_run(client, store, url, "minimal-editorial", mode="manual", manual_cuts=exact_cut)
    clip = next(clip for track in manual["result"]["timeline"]["tracks"] for clip in track["clips"])
    assert (clip["asset_id"], clip["source_in_ms"], clip["source_out_ms"]) == (assets[1], 350, 2150)


def test_missing_dependencies_and_technical_gate(studio, footage, monkeypatch):  # noqa: F811
    client, store = studio
    _, url = create(client)
    asset = upload(client, store, url, footage[0])
    run = {"expected_revision": 0, "ref": {"id": "minimal-editorial"}, "asset_ids": [asset]}
    with monkeypatch.context() as mock:
        mock.setattr(skill_execution, "availability", lambda *_: {"required": {"ffmpeg": False}, "optional": {}})
        pending = client.post(url + "/skill-runs", json=run)
        assert pending.status_code == 202
        outcome = work(store, pending.json()["id"])
        assert outcome["state"] == "failed" and "Missing required local dependencies: ffmpeg" in outcome["error"]

    def fail(*args):
        raise JobRejected("Simulated output failed decode")

    monkeypatch.setattr(skill_execution, "availability", lambda *_: {"required": {"hyperframes": True}, "optional": {}})
    monkeypatch.setattr(skill_execution, "_proof", fail)
    result = request_run(client, store, url, "minimal-editorial", asset_ids=[asset], mode="autonomous", proof=True)
    assert result["result"]["technical"]["output"] == "failed" and result["decision"] is None
    response = client.post(f"{url}/skill-runs/{result['id']}/decision", json={"action": "accept", "expected_revision": 0})
    assert response.status_code == 409 and client.get(url).json()["revision"] == 0


def test_visual_review_checks_real_frames_with_a_simulated_provider(tmp_path, footage, monkeypatch):  # noqa: F811
    monkeypatch.setattr(critic, "configured_model", lambda: "test-vision")
    monkeypatch.setattr(critic.gateway, "status", lambda: {"connected": True, "models": [{"id": "test-vision"}]})

    def structured(provider, prompt, schema, **options):
        assert provider.model == "test-vision" and options["role"] == "editor-critic"
        items = prompt[1]["content"]
        assert len([item for item in items if item["type"] == "image_url" and
                    item["image_url"]["url"].startswith("data:image/jpeg;base64,")]) == 3
        frame = json.loads(items[1]["text"])["frame_id"]
        return schema(findings=[{"frame_id": frame, "category": "composition", "note": "Mock finding",
                                 "confidence": .8}]).model_dump_json()

    monkeypatch.setattr(critic, "request_structured", structured)
    result = critic.review(footage[0], tmp_path, {"duration_ms": 2600})
    assert result["state"] == "reviewed" and len(result["sample_frames"]) == 3
    assert result["findings"][0]["output_ms"] == result["sample_frames"][result["findings"][0]["frame_id"]]

    def model_unavailable(*args, **kwargs):
        raise RuntimeError("This deployment needs its image projector")

    monkeypatch.setattr(critic, "request_structured", model_unavailable)
    unavailable = critic.review(footage[0], tmp_path, {"duration_ms": 2600})
    assert unavailable["state"] == "unavailable" and "image request" in unavailable["reason"]
    assert "image projector" in unavailable["detail"] and len(unavailable["sample_frames"]) == 3


@pytest.mark.parametrize("confidence", [None, .90, .60], ids=["unavailable", "flagged", "passes"])
def test_autonomous_skill_requires_requested_visual_review(studio, footage, monkeypatch, confidence):  # noqa: F811
    client, store = studio
    _, url = create(client)
    asset = upload(client, store, url, footage[0])
    review = {"state": "unavailable"} if confidence is None else {"state": "reviewed", "findings": [
        {"frame_id": "frame-1", "category": "text_legibility", "note": "Text is hard to read.",
         "confidence": confidence, "output_ms": 200},
    ]}
    monkeypatch.setattr(critic, "review", lambda *args, **kwargs: review)

    result = request_run(client, store, url, "fpv-freestyle", asset_ids=[asset], mode="autonomous",
                         proof=True, use_critic=True, target_ms=2500)
    assert result["result"]["technical"]["output"] == "verified", result["result"]["technical"]
    editorial = result["result"]["editorial"]
    assert editorial["visual_review"] == review
    if confidence == .60:
        assert "autonomous_hold" not in editorial
        assert result["decision"]["action"] == "accepted"
        assert client.get(url).json()["revision"] == 1
    else:
        assert editorial["autonomous_hold"]
        assert result["decision"] is None and client.get(url).json()["revision"] == 0
        assert client.get(f"{url}/skill-runs/{result['id']}/proof").status_code == 200
        accepted = client.post(f"{url}/skill-runs/{result['id']}/decision",
                               json={"action": "accept", "expected_revision": 0})
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["revision"] == 1


def test_reviewed_upgrade_rollback_and_builder_preview(studio, footage):  # noqa: F811
    client, store = studio
    _, url = create(client)
    asset = upload(client, store, url, footage[0])
    ref = {"id": "minimal-editorial", "version": "1.0.0"}
    library = "/api/ai-editor/editing-skills"
    assert client.post(url + "/skill-pin", json={"expected_revision": 0, "ref": ref}).status_code == 200
    original = client.get(f"{library}/{ref['id']}/{ref['version']}/package").json()
    upgrade = {**ref, "version": "1.1.0"}
    response = client.post(library + "/reviewed", json={"manifest": {**original, "ref": upgrade}, "reviewed": True})
    assert response.status_code == 201, response.text
    assert client.get(url + "/skill-pin").json()["pin"]["ref"] == ref
    for version in (upgrade, ref):
        assert client.post(url + "/skill-pin", json={"expected_revision": 0, "ref": version}).json()["ref"] == version
    body = {"expected_revision": 0, "asset_id": asset, "ref": ref}
    assert client.post(url + "/skill-builder", json=body).status_code == 422
    response = client.post(url + "/skill-builder", json={**body, "authorized": True})
    assert response.status_code == 202, response.text
    builder = response.json()["id"]
    assert work(store, builder)["state"] == "completed"
    specification = client.get(f"{url}/jobs/{builder}").json()["result"]["manifest"]
    specification["name"] = "Refined sample title"
    response = client.post(url + "/skill-runs", json={"expected_revision": 0, "asset_ids": [asset],
                                                     "specification_job": builder,
                                                     "specification_override": specification})
    assert response.status_code == 202, response.text
    preview = response.json()["id"]
    result = work(store, preview)
    assert result["state"] == "completed", result["error"]
    receipt = client.get(f"{url}/skill-runs/{preview}").json()["result"]
    assert receipt["timeline"]["composition"]["overlays"][0]["text"] == "Refined sample title"
    assert client.get(f"{url}/skill-runs/{preview}/live").status_code == 200
    assert client.get(url + "/skill-pin").json()["pin"]["ref"] == ref


def test_fpv_stabilization_uses_a_derived_asset(studio, footage):  # noqa: F811
    if not stabilization.capabilities()["available"]:
        pytest.skip("Local FFmpeg lacks vid.stab filters")
    client, store = studio
    _, url = create(client)
    asset = upload(client, store, url, footage[0])
    draft = request_run(client, store, url, "fpv-cinematic", asset_ids=[asset], stabilize_video=True)
    planning = next(item["evidence"] for item in draft["result"]["evidence"] if item["stage"].startswith("Plan"))
    treatment = planning["stabilization"]
    assert treatment["original"] == asset and treatment["derived"] != asset
    assert treatment["treatment"]["preserve_roll"] is True
    assert planning["shots"][0][0] == treatment["derived"]

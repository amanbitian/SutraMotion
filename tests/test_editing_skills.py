from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import threading
from contextlib import closing
from pathlib import Path

import pytest
from test_ai_editor import create, studio, upload, work  # noqa: F401
from test_live_composition import save

from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services.ai_editor.skill_contracts import builtins

BASE = "/api/ai-editor"
EVIDENCE = os.environ.get("SUTRAMOTION_SKILL_EVIDENCE")
FIXTURE_KIND = {
    "minimal-editorial": "portrait", "cinematic-dark": "anime", "paper-physics": "paper",
    "scientific-explainer": "paper", "financial-story": "software", "software-demo": "software",
    "podcast": "portrait", "fpv-cinematic": "aerial", "fpv-freestyle": "aerial", "whiteboard": "paper",
    "anime-story": "anime",
}
EXAMPLES = {
    "scientific-explainer": {"template": "science", "labels": ["Observe", "Hypothesize", "Test"], "edges": [[0, 1], [1, 2]]},
    "financial-story": {"template": "bars", "labels": ["Fixture A", "Fixture B", "Fixture C"], "values": [18, 29, 23]},
    "software-demo": {"template": "architecture", "labels": ["Client", "API", "Queue"], "edges": [[0, 1], [1, 2]]},
    "whiteboard": {"template": "flowchart", "labels": ["Draw", "Check", "Repeat"], "edges": [[0, 1], [1, 2]]},
}


@pytest.fixture
def footage(tmp_path):
    clips = []
    for index, color in enumerate(["0x265074", "0x544a75"]):
        clip = tmp_path / f"take-{index}.mp4"
        x = 16 + index * 120
        run_ffmpeg(["-f", "lavfi", "-i", f"color={color}:s=320x180:r=25:d=2.6",
                    "-f", "lavfi", "-i", f"sine=frequency={310+index*70}:sample_rate=48000:duration=2.6",
                    "-vf", f"drawbox=x={x}:y=56:w=54:h=60:color=0x96dedb:t=fill",
                    "-c:v", "libx264", "-threads", "2", "-c:a", "aac", "-movflags", "+faststart", str(clip)])
        clips.append(clip)
    return clips


def request_run(client, store, url, identifier, *, revision=0, proof=False, **values):
    body = {"expected_revision": revision, "ref": {"id": identifier}, "mode": "assisted",
            "target_ms": 3300, "verify_output": proof, **values}
    response = client.post(url + "/skill-runs", json=body)
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    finished = work(store, job_id)
    assert finished["state"] == "completed", finished["error"]
    result = client.get(url + f"/skill-runs/{job_id}")
    assert result.status_code == 200, result.text
    return result.json()


def spec_response(client, url, job_id):
    response = client.get(f"{url}/jobs/{job_id}")
    assert response.status_code == 200, response.text
    return response.json()["result"]


@pytest.mark.parametrize("identifier", sorted(ref[0] for ref in builtins()))
def test_bundled_skill_projects(studio, footage, identifier):  # noqa: F811
    client, store = studio
    _, url = create(client, identifier)
    assets = [upload(client, store, url, item) for item in footage]
    values = {"title": "Original fixture", "asset_ids": assets}
    if identifier in EXAMPLES:
        values["components"] = [EXAMPLES[identifier]]
    if identifier in {"minimal-editorial", "podcast", "anime-story"}:
        values["script"] = "First explain the problem. Then show the next step."
    result = request_run(client, store, url, identifier, **values)
    draft = result["result"]
    assert draft["technical"]["state"] == "passed", draft["technical"]
    assert draft["operations"] if "operations" in draft else draft["evidence"]
    assert draft["timeline"]["tracks"] and draft["revision"] == 0
    assert client.get(url).json()["revision"] == 0
    live = client.get(url + f"/skill-runs/{result['id']}/live")
    assert live.status_code == 200, live.text
    assert live.json()["upsert"]
    decision = client.post(url + f"/skill-runs/{result['id']}/decision",
                           json={"action": "accept", "expected_revision": 0, "note": "Approved fixture"})
    assert decision.status_code == 200, decision.text
    assert decision.json()["revision"] == 1
    assert client.get(url + "/skill-pin").json()["pin"]["ref"]["id"] == identifier
    assert client.get(url + f"/skill-runs/{result['id']}/live").status_code == 409


def test_skill_memory_versions_and_no_implicit_learning(studio, footage):  # noqa: F811
    client, store = studio
    project, url = create(client, "Preference demo")
    asset = upload(client, store, url, footage[0])
    identifier = "minimal-editorial"
    first = request_run(client, store, url, identifier, asset_ids=[asset])
    rejected = client.post(url + f"/skill-runs/{first['id']}/decision",
                           json={"action": "reject", "expected_revision": 0, "note": "Too fast for this edit"})
    assert rejected.status_code == 200
    memory_url = f"{BASE}/editorial-memory"
    memory = client.get(memory_url, params={"project_id": project["id"]}).json()
    assert memory["preferences"] == [] and memory["one_off_feedback"][0]["note"] == "Too fast for this edit"
    draft = client.post(memory_url, json={"preference": {"scope": "project", "text": "Keep shots longer",
                                                        "project_id": project["id"], "effect": "longer-shots",
                                                        "supporting_revision": 0}}).json()
    assert draft["state"] == "pending"
    preference_url = f"{memory_url}/{draft['id']}"
    approved = client.post(preference_url, json={"action": "approve", "expected_version": 1}).json()
    assert approved["state"] == "approved"
    second = request_run(client, store, url, identifier, asset_ids=[asset])
    plan = next(item["evidence"] for item in second["result"]["evidence"] if item["stage"].startswith("Plan"))
    assert plan["retrieved_preferences"] == [{"id": draft["id"], "version": 2, "scope": "project"}]
    assert client.post(preference_url, json={"action": "disable", "expected_version": 1}).status_code == 409
    assert client.post(preference_url, json={"action": "disable", "expected_version": 2}).json()["state"] == "disabled"
    assert client.post(preference_url, json={"action": "restore", "restore_version": 2,
                                           "expected_version": 3}).json()["state"] == "approved"
    another, _ = create(client)
    assert client.get(memory_url, params={"project_id": another["id"]}).json()["preferences"] == []


def test_lifecycle_builder_and_cross_revision_protection(studio, footage):  # noqa: F811
    client, store = studio
    _, url = create(client)
    asset = upload(client, store, url, footage[0])
    ref = {"id": "software-demo", "version": "1.0.0"}
    package = client.get(f"{BASE}/editing-skills/software-demo/1.0.0/package").json()
    assert package["ref"] == ref
    mixed = {**package, "ref": {"id": "local-study", "version": "1.0.0"}}
    imported = client.post(f"{BASE}/editing-skills/import", json={"package": json.dumps(mixed)}).json()
    assert imported["state"] == "quarantined"
    malformed = client.post(f"{BASE}/editing-skills/import", json={
        "package": json.dumps({**mixed, "shell": ["unreviewed"]})}).json()
    assert malformed["state"] == "quarantined" and malformed["ref"] != imported["ref"]
    assert client.post(f"{BASE}/editing-skills/lifecycle", json={"ref": imported["ref"], "action": "enable"}).status_code == 409
    assert client.post(f"{BASE}/editing-skills/lifecycle", json={"ref": imported["ref"], "action": "approve"}).status_code == 200
    pin = client.post(url + "/skill-pin", json={"expected_revision": 0, "ref": ref})
    assert pin.status_code == 200
    assert client.post(url + "/skill-runs", json={"expected_revision": 0, "ref": imported["ref"], "asset_ids": [asset]}).status_code == 409
    result = request_run(client, store, url, "software-demo", asset_ids=[asset])
    builder = client.post(url + "/skill-builder", json={"ref": ref, "expected_revision": 0, "asset_id": asset, "authorized": True})
    assert builder.status_code == 202, builder.text
    built = work(store, builder.json()["id"])
    assert built["state"] == "completed", built["error"]
    proposal = spec_response(client, url, builder.json()["id"])
    assert proposal["state"] == "review-required" and proposal["observations"]["palette"]
    assert proposal["manifest"]["provenance"][0]["license"] == "user-authorized"
    assert client.post(f"{BASE}/editing-skills/reviewed", json={"manifest": proposal["manifest"], "reviewed": True}).status_code == 201
    timeline = client.get(url).json()["timeline"]
    save(client, url, timeline, 0)
    assert client.get(url + f"/skill-runs/{result['id']}/live").status_code == 409


@pytest.mark.provider
@pytest.mark.skipif(os.environ.get("SUTRAMOTION_SKILL_PROOFS") != "1", reason="Optional real HyperFrames and FFmpeg skill proofs")
def test_verified_skill_export(studio, footage):  # noqa: F811
    from sutramotion.services.ai_editor.hyperframes.runtime import smoke_test

    client, store = studio
    smoke_test(store.root)
    choices = sorted(ref[0] for ref in builtins()) if os.environ.get("SUTRAMOTION_ALL_SKILL_PROOFS") == "1" else [
        "minimal-editorial", "scientific-explainer", "fpv-freestyle", "financial-story", "three-d-showcase"]
    if only := os.environ.get("SUTRAMOTION_SKILL_ONLY"):
        choices = sorted(set(only.split(",")))
        assert set(choices) <= {ref[0] for ref in builtins()}
    for identifier in choices:
        project, url = create(client, identifier)
        inputs = footage
        if os.environ.get("SUTRAMOTION_SKILL_FIXTURES") and identifier in FIXTURE_KIND:
            kind = Path(os.environ["SUTRAMOTION_SKILL_FIXTURES"]) / FIXTURE_KIND[identifier]
            inputs = [kind / "take-0.mp4", kind / "take-1.mp4"]
        ids = [] if identifier == "three-d-showcase" else [upload(client, store, url, item) for item in inputs]
        skill = next(skill for (key, _), skill in builtins().items() if key == identifier)
        values = {"title": skill.name, "asset_ids": ids}
        if identifier in EXAMPLES:
            values["components"] = [EXAMPLES[identifier]]
        if identifier == "minimal-editorial":
            values.update(mode="autonomous", script="Start with one idea. Show the next step.")
        if identifier in {"podcast", "anime-story"}:
            values.update(script="Tell us how it started. We took it one step at a time.")
        if identifier == "three-d-showcase":
            values.update(native_turntable=True, asset_ids=[], target_ms=2000)
        result = request_run(client, store, url, identifier, proof=True, **values)
        draft = result["result"]
        assert draft["technical"]["output"] == "verified", draft["technical"]
        assert draft["editorial"]["state"] == "evidence-limited"
        response = client.get(f"{url}/skill-runs/{result['id']}/proof")
        assert response.status_code == 200 and len(response.content) > 1000
        if identifier == "minimal-editorial":
            assert result["decision"]["action"] == "accepted" and result["decision"]["revision"] == 1
        else:
            decision = client.post(f"{url}/skill-runs/{result['id']}/decision",
                                   json={"action": "accept", "expected_revision": 0, "note": "Verified fixture"})
            assert decision.status_code == 200, decision.text
        if EVIDENCE:
            folder = Path(EVIDENCE) / identifier
            folder.mkdir(exist_ok=True, parents=True)
            (folder / "proof.mp4").write_bytes(response.content)
            (folder / "report.json").write_text(json.dumps(draft, indent=2), encoding="utf-8")
            with closing(store.queue.connect()) as db:
                assets = store.assets(db, project["id"])
            files = []
            for asset_id, asset in assets.items():
                filename = f"source-{len(files) + 1}{asset['extension']}"
                shutil.copyfile(store.asset_path(asset), folder / filename)
                files.append({"id": asset_id, "path": filename, "sha256": asset["sha256"], "kind": asset["kind"],
                              "provenance": "Original synthetic SutraMotion test fixture"})
            example = {"revision": 1, "skill": draft["skill"], "timeline": draft["timeline"], "assets": files}
            (folder / "project.json").write_text(json.dumps(example, indent=2), encoding="utf-8")


@pytest.mark.provider
@pytest.mark.skipif(os.environ.get("SUTRAMOTION_SKILL_BROWSER") != "1", reason="Requires Node and Chromium")
def test_skills_browser_with_live_editor_and_worker(studio, footage):  # noqa: F811
    import uvicorn

    from sutramotion.api import app as api_app
    from sutramotion.jobs.worker import run_loop
    from sutramotion.services.ai_editor.jobs import handle

    client, store = studio
    project, url = create(client, "Browser skill fixture")
    upload(client, store, url, footage[0])
    done = threading.Event()
    worker = threading.Thread(target=run_loop,
                              args=(store.queue, lambda row: handle(store.root, store.queue, row)),
                              kwargs={"stop": done.is_set, "poll_seconds": .02}, daemon=True)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(api_app.app, log_level="error", lifespan="off"))
        api = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        api.start()
        worker.start()
        try:
            root = Path(__file__).resolve().parents[1]
            environment = {**os.environ, "SUTRAMOTION_SKILL_TEST_URL": f"http://127.0.0.1:{port}/web/ai-editor.html",
                           "SUTRAMOTION_SKILL_TEST_PROJECT": project["id"]}
            result = subprocess.run(["node", "--test", "tests/skills.browser.cjs"], cwd=root, env=environment,
                                    capture_output=True, text=True, timeout=150, check=False)
            assert result.returncode == 0, result.stdout + result.stderr
            if EVIDENCE:
                (Path(EVIDENCE) / "browser-test.txt").write_text(result.stdout, encoding="utf-8")
        finally:
            done.set()
            server.should_exit = True
            api.join(5)
            worker.join(5)

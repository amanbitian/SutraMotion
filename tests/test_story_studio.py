from __future__ import annotations

import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from sutramotion.api import app as api_app
from sutramotion.jobs.queue import JobQueue
from sutramotion.jobs.worker import run_loop
from sutramotion.services.story_studio import pipeline, planning
from sutramotion.services.story_studio.contracts import (
    Channel,
    Character,
    DraftScript,
    Episode,
    Review,
    Schedule,
    Script,
)
from sutramotion.services.story_studio.store import Conflict, Store
from sutramotion.services.users import add_user


def actor(color="#b79078"):
    return Character(id="juniper", name="Juniper", species="fox", primary=color,
                     personality="A careful and curious apprentice")


def channel(**updates):
    return Channel.model_validate({
        "id": "forest_tales", "name": "Forest tales", "niche": "Original village fables",
        "cast": ["juniper"], "audio": "silent", "beats": ["hook", "conflict", "resolution"],
        "min_seconds": 12, "max_seconds": 20, "format": "youtube", **updates,
    })


def script(title="The borrowed bell"):
    lines = [
        "The lantern went dark, but someone kept ringing the bell.",
        "I took it to warn the village. Now nobody knows where to look.",
        "I will return it, then stay to help light the path home.",
    ]
    return Script(title=title, concept="A fox returns a bell to the village", scenes=[
        {"title": label, "beat": beat, "setting": setting, "framing": framing, "cast": ["juniper"],
         "lines": [{"speaker": "juniper", "text": dialogue}]}
        for label, beat, setting, framing, dialogue in zip(
            ["Lights out", "The missing bell", "A light to follow"], ["hook", "conflict", "resolution"],
            ["forest", "rooftop", "market"], ["wide", "close", "wide"], lines)
    ])


@pytest.fixture
def studio(tmp_path):
    return Store(tmp_path, JobQueue(tmp_path / "story.db"))


def approve_model(monkeypatch, replies=None):
    calls = []
    drafts = iter(replies or [script()])

    def local(provider, messages, schema, **kwargs):
        calls.append((provider.model, schema))
        request = json.loads(messages[1]["content"])
        if schema is DraftScript:
            return next(drafts).model_dump_json(exclude={"scenes": {"__all__": {"beat"}}})
        assert schema is Review
        return json.dumps({"score": 94, "findings": [
            {"id": item["id"], "outcome": "pass", "observation": "The dialogue meets the stated requirement."}
            for item in request["requirements"]
        ]})

    monkeypatch.setattr(planning, "request_structured", local)
    return calls


def queue_one(studio, profile=None):
    profile = profile or channel()
    studio.save_profile(actor(), 1, 0)
    studio.save_profile(profile, 1, 0)
    return studio.enqueue(Episode(channel_id=profile.id, topic="A fox borrows a bell"), 1, "once")[0]


def step(studio):
    run_loop(studio.queue, lambda job: pipeline.run_episode(studio.root, studio.queue, job),
             stop=lambda: not any(row["state"] == "queued" for row in studio.queue.list()))


def test_profile_validation_and_concurrent_batch_idempotency(studio):
    with pytest.raises(ValueError, match="forbidden phrase"):
        channel(required_phrases=["Follow the lantern"], forbidden_phrases=["THE LANTERN"])
    with pytest.raises(ValueError, match="reviewed evidence"):
        channel(mode="educational")
    original = queue_one(studio)
    studio.save_profile(actor("#ffeecc"), 1, 1)
    studio.save_profile(channel(tone="Quiet and lyrical"), 1, 1)
    request = Episode(channel_id="forest_tales", count=3)
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(lambda _: studio.enqueue(request, 1, "batch"), range(2)))
    assert results[0] == results[1]
    assert len(studio.queue.list()) == 4
    assert studio.episode(original["id"])["snapshot"]["cast"][0]["primary"] == "#b79078"
    assert results[0][0]["snapshot"]["cast"][0]["primary"] == "#ffeecc"
    assert results[0][0]["snapshot"]["channel"]["version"] == 2
    with pytest.raises(Conflict, match="idempotency key"):
        studio.enqueue(request.model_copy(update={"count": 2}), 1, "batch")
    with pytest.raises(Conflict, match="newer version"):
        studio.save_profile(actor(), 1, 1)


def test_schedule_waits_for_active_episode_and_honors_limit(studio):
    studio.save_profile(actor(), 1, 0)
    studio.save_profile(channel(), 1, 0)
    spec = Schedule(channel_id="forest_tales", channel_version=1, interval_minutes=15, episode_limit=2)
    schedule = studio.schedule(1, spec)
    with pytest.raises(Conflict, match="active schedule"):
        studio.schedule(1, spec)
    assert studio.schedule_due() is None
    with studio.transaction() as db:
        db.execute("UPDATE studio_schedules SET next_at='2000-01-01' WHERE id=?", (schedule["id"],))
    first = studio.schedule_due()
    assert first["snapshot"]["topic"] == ""
    with studio.transaction() as db:
        db.execute("UPDATE studio_schedules SET next_at='2000-01-01' WHERE id=?", (schedule["id"],))
    assert studio.schedule_due() is None
    studio.queue.cancel(first["job_id"])
    assert studio.schedule_due()["id"] != first["id"]
    assert studio.schedules()[0]["remaining"] == 0
    assert studio.schedule_due() is None


def test_critic_cannot_override_missing_mandatory_phrase(studio, monkeypatch):
    episode = queue_one(studio, channel(required_phrases=["Bring a compass"]))
    calls = approve_model(monkeypatch, [script()] * 3)
    step(studio)
    assert studio.episode(episode["id"])["state"] == "quarantined"
    assert [schema for _, schema in calls] == [DraftScript] * 3
    report = studio.get(episode["id"], "attempt:3")
    assert next(item for item in report["findings"] if item["id"] == "I001")["outcome"] == "fail"
    assert not studio.get(episode["id"], "delivery")


def test_independent_review_requires_every_mandatory_finding(studio, monkeypatch):
    episode = queue_one(studio, channel(rules=[{"instruction": "Use a generous ending"}]))
    seen = []
    monkeypatch.setenv("SUTRAMOTION_LLM_MODEL", "writer")
    monkeypatch.setenv("SUTRAMOTION_STORY_CRITIC_MODEL", "critic")

    def local(provider, messages, schema, **kwargs):
        seen.append(provider.model)
        if schema is DraftScript:
            return script().model_dump_json(exclude={"scenes": {"__all__": {"beat"}}})
        reqs = json.loads(messages[1]["content"])["requirements"]
        return json.dumps({"score": 100, "findings": [{"id": item["id"],
            "outcome": "unverified" if item["id"] == "R001" else "pass",
            "observation": "Observation for the scene", "scenes": [3]} for item in reqs]})

    monkeypatch.setattr(planning, "request_structured", local)
    step(studio)
    assert seen == ["writer", "critic"] * 3
    assert studio.episode(episode["id"])["state"] == "quarantined"
    saved = studio.get(episode["id"], "attempt:3")
    assert saved["score"] == 100 and not saved["accepted"]


def test_curated_evidence_resolves_to_approved_dialogue(studio):
    profile = channel(mode="educational", beats=["hook", "explanation", "resolution"], evidence=[{
        "id": "bell", "title": "Village archive", "url": "https://example.org/archive",
        "quotation": "The archive states that the bell was rung at dusk.",
        "approved_wording": "The village bell rang at dusk.",
    }])
    draft = script().model_dump()
    draft["scenes"][1].update(beat="explanation", lines=[{"speaker": "juniper", "claim_id": "bell"}])
    planned = Script.model_validate(draft)
    assert planning.spoken(profile, planned.scenes[1].lines[0]) == "The village bell rang at dusk."
    assert all(item["outcome"] == "pass" for item in planning.script_gates(studio, profile, planned, []))
    draft["scenes"][1]["lines"][0]["claim_id"] = "invented"
    findings = planning.script_gates(studio, profile, Script.model_validate(draft), [])
    assert next(item for item in findings if item["id"] == "evidence")["outcome"] == "fail"


def test_api_authentication_compiles_queues_and_cancels(studio, monkeypatch):
    monkeypatch.setattr(api_app, "ROOT", studio.root)
    monkeypatch.setattr(api_app, "DB", studio.queue.db_path)
    def connect():
        db = studio.queue.connect()
        db.isolation_level = ""
        return db

    monkeypatch.setattr(api_app, "connect", connect)
    with closing(connect()) as db:
        add_user(db, "owner", "example-test-password", "owner")
        add_user(db, "viewer", "example-test-password", "viewer")
    with TestClient(api_app.app) as client:
        assert client.get("/api/story-studio").status_code == 401
        login = client.post("/api/login", json={"username": "viewer", "password": "example-test-password"})
        headers = {"X-SutraMotion": login.json()["csrf_token"]}
        assert client.post("/api/story-studio/characters", json=actor().model_dump(), headers=headers).status_code == 403
        login = client.post("/api/login", json={"username": "owner", "password": "example-test-password"})
        headers = {"X-SutraMotion": login.json()["csrf_token"], "Idempotency-Key": "abc"}
        assert client.post("/api/story-studio/characters", json=actor().model_dump()).status_code == 403
        assert client.post("/api/story-studio/characters", json=actor().model_dump(), headers=headers).status_code == 201
        profile = channel(rules=[{"instruction": "Include a reflective moment"}]).model_dump()
        response = client.post("/api/story-studio/channels/validate", json=profile, headers=headers)
        assert next(item for item in response.json()["requirements"] if item["id"] == "R001")["validator"] == "critic"
        assert client.post("/api/story-studio/channels", json=profile, headers=headers).status_code == 201
        path = "/api/story-studio/episodes"
        request = {"channel_id": "forest_tales", "count": 2}
        result = client.post(path, json=request, headers=headers)
        assert result.status_code == 202
        assert client.post(path, json=request, headers=headers).json() == result.json()
        item = result.json()[0]
        url = path + "/" + item["id"]
        assert client.get(url + "/files/video").status_code == 404
        assert client.post(url + "/cancel", headers=headers).status_code == 200
        retry = client.post(url + "/retry", headers=headers).json()
        assert retry["id"] == item["id"] and retry["job_id"] != item["job_id"]
        assert client.post(f"/api/jobs/{item['job_id']}/retry", headers=headers).status_code == 409


@pytest.mark.slow
@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg tools unavailable")
def test_real_media_checkpoints_and_restart_reuse(studio, monkeypatch):
    episode = queue_one(studio)
    model_calls = approve_model(monkeypatch)
    original = pipeline.render_scene

    def interrupt(*args):
        if args[3] == 2:
            raise RuntimeError("Simulated encoder failure")
        return original(*args)

    monkeypatch.setattr(pipeline, "render_scene", interrupt)
    step(studio)
    episode_id = episode["id"]
    assert studio.episode(episode_id)["state"] == "failed"
    filename = studio.directory(episode_id) / "scene-1.mp4"
    before = filename.stat().st_mtime_ns
    assert studio.get(episode_id, "render:1")
    assert not studio.get(episode_id, "delivery")
    # A hard worker exit leaves the current attempt marked running in SQLite.
    studio.retry(episode_id)
    assert studio.queue.claim()
    monkeypatch.setattr(pipeline, "render_scene", original)
    step(studio)
    assert studio.episode(episode_id)["state"] == "completed"
    assert filename.stat().st_mtime_ns == before
    assert len(model_calls) == 2
    delivery = studio.get(episode_id, "delivery")
    assert pipeline.files_ok(studio.directory(episode_id), delivery["files"])
    assert 12 <= delivery["manifest"]["duration_seconds"] <= 20
    captions = " ".join((studio.directory(episode_id) / "captions.vtt").read_text(encoding="utf-8").split())
    assert "The lantern went dark" in captions and "light the path home." in captions


@pytest.mark.provider
@pytest.mark.parametrize("mode", ["procedural", "pixel", "hybrid"])
def test_programmable_story_render_preserves_dialogue_timing(studio, monkeypatch, mode):
    from pathlib import Path

    runtime = Path(__file__).parents[1] / "sutramotion"
    if not shutil.which("node") or not (runtime / "nodes/three_film/node_modules/playwright-core").is_dir():
        pytest.skip("Requires the local browser rendering dependencies")
    from sutramotion.media.ffmpeg import _binary

    try:
        _binary("ffprobe")
    except RuntimeError:
        pytest.skip("Requires FFprobe")
    profile = channel(animation=mode)
    episode = queue_one(studio, profile)
    episode_id = episode["id"]
    folder = studio.directory(episode_id)
    monkeypatch.setitem(pipeline.CANVAS, "youtube", (640, 360))
    approve_model(monkeypatch)
    step(studio)
    assert studio.episode(episode_id)["state"] == "completed"
    voice = studio.get(episode_id, "voice:1")
    video = studio.get(episode_id, "render:1")
    delivery = studio.get(episode_id, "delivery")
    assert video["motion"]["storyMode"] == mode and video["motion"]["deterministicSeek"]
    assert video["motion"]["cueFrames"] == [voice["timeline"]["segments"][0]["start"]]
    assert video["motion"]["actors"] == (0 if mode == "hybrid" else 1)
    assert delivery["manifest"]["programmable_motion"]["mode"] == mode
    assert pipeline.files_ok(folder, delivery["files"])
    captions = " ".join((folder / "captions.vtt").read_text(encoding="utf-8").split())
    assert "The lantern went dark" in captions

from __future__ import annotations

import json
from contextlib import closing
from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from sutramotion.api import app as api_app
from sutramotion.api.auth import current_user
from sutramotion.jobs.queue import JobQueue
from sutramotion.jobs.worker import run_loop
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services.ai_editor.jobs import handle
from sutramotion.services.ai_editor.media import sha256
from sutramotion.services.ai_editor.store import Store

PROJECTS = "/api/ai-editor/projects"


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setattr(api_app, "ROOT", tmp_path)
    monkeypatch.setattr(api_app, "DB", tmp_path / "studio.db")
    monkeypatch.setattr(api_app, "connect", lambda: queue.connect())
    monkeypatch.setenv("SUTRAMOTION_NO_LOGIN", "1")
    queue = JobQueue(api_app.DB)
    with TestClient(api_app.app, base_url="http://localhost", client=("127.0.0.1", 50000)) as client:
        token = client.get("/api/me").json()["csrf_token"]
        client.headers["X-SutraMotion"] = token
        yield client, Store(tmp_path, queue)


def work(store, job_id):
    last = {"done": False}

    def execute(job):
        last["done"] = job["id"] == job_id
        handle(store.root, store.queue, job)

    run_loop(store.queue, execute, stop=lambda: last["done"], poll_seconds=.001)
    return store.queue.get(job_id)


def create(client, title="Local edit"):
    response = client.post(PROJECTS, json={"title": title})
    assert response.status_code == 201, response.text
    return response.json(), f"{PROJECTS}/{response.json()['id']}"


def upload(client, store, project_url, path):
    data = path.read_bytes()
    response = client.post(f"{project_url}/uploads", json={"name": path.name, "size": len(data), "license": "Synthetic fixture"})
    assert response.status_code == 201, response.text
    upload_url = f"{project_url}/uploads/{response.json()['id']}"
    response = client.put(upload_url, params={"offset": 0}, content=data[:200])
    assert response.json()["received"] == 200
    assert client.put(upload_url, params={"offset": 0}, content=data[200:]).status_code == 409
    assert client.get(upload_url).json()["received"] == 200
    assert client.put(upload_url, params={"offset": 200}, content=data[200:]).json()["received"] == len(data)
    job_id = client.post(f"{upload_url}/finish").json()["id"]
    assert client.post(f"{upload_url}/finish").json()["id"] == job_id
    job = work(store, job_id)
    assert job["state"] == "completed", job["error"]
    result = client.get(f"{project_url}/jobs/{job_id}").json()["result"]
    assert client.post(f"{upload_url}/finish").json()["id"] == job_id
    return result["asset_id"]


def job(client, store, url, kind, revision, **options):
    response = client.post(f"{url}/jobs", json={"kind": kind, "expected_revision": revision, **options})
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    finished = work(store, job_id)
    assert finished["state"] == "completed", finished["error"]
    return client.get(f"{url}/jobs/{job_id}").json()


def test_project_export_review_drafts_and_applies_only_to_its_revision(studio, tmp_path):
    client, store = studio
    source = tmp_path / "flight.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=2", "-c:v", "libx264", "-threads", "2", str(source)], timeout=15)
    project, url = create(client, "Flight export review")
    asset = upload(client, store, url, source)
    timeline = project["timeline"]
    timeline["profile"] = {"width": 320, "height": 180, "fps": 25}
    timeline["tracks"][0]["clips"] = [{"id": "first", "asset_id": asset, "start_ms": 0, "source_out_ms": 1000},
                                      {"id": "second", "asset_id": asset, "start_ms": 1800, "source_in_ms": 1000,
                                       "source_out_ms": 2000}]
    assert client.post(f"{url}/revisions", json={"expected_revision": 0, "timeline": timeline}).status_code == 201
    baseline = job(client, store, url, "render", 1)
    assert baseline["result"]["duration_ms"] == 2800
    audited = job(client, store, url, "review", 1, source_job_id=baseline["id"])
    assert audited["result"]["state"] == "review_only"
    assert client.get(f"{url}/jobs/{audited['id']}/media").status_code == 404
    repair = job(client, store, url, "review", 1, source_job_id=baseline["id"], repair_gaps=True)
    assert repair["result"]["state"] == "repair_ready"
    assert repair["result"]["candidate_manifest"]["duration_ms"] == 2000
    assert client.get(url).json()["revision"] == 1
    assert client.get(f"{url}/jobs/{repair['id']}/media", headers={"Range": "bytes=0-63"}).status_code == 206
    apply_url = f"{url}/jobs/{repair['id']}/apply-review"
    assert client.post(apply_url, json={"expected_revision": 1}).status_code == 201
    assert client.get(url).json()["timeline"]["tracks"][0]["clips"][1]["start_ms"] == 1000
    assert client.post(apply_url, json={"expected_revision": 1}).status_code == 409


def test_flight_ranges_and_recorded_overlay_use_project_asset_timing(studio, tmp_path):
    client, store = studio
    source = tmp_path / "logflight.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=4", "-c:v", "libx264", "-threads", "2", str(source)], timeout=15)
    project, url = create(client, "Flight log overlay")
    asset = upload(client, store, url, source)
    bad = {asset: {"must_keep": [[0, 1000]], "reject": [[500, 1500]]}}
    assert client.post(f"{url}/jobs", json={"kind": "plan", "expected_revision": 0, "asset_id": asset,
                                          "source_ranges": bad}).status_code == 422
    plan = job(client, store, url, "plan", 0, asset_id=asset, target_ms=1800,
               source_ranges={asset: {"must_keep": [[1000, 1800]], "reject": [[2300, 4000]]}})["result"]
    pin = next(item for item in plan["highlight_map"] if item["label"] == "must_keep")
    assert (pin["source_start_ms"], pin["source_end_ms"]) == (1000, 1800)
    assert all(item["source_end_ms"] <= 2300 for item in plan["highlight_map"])
    timeline = project["timeline"]
    timeline["tracks"][0]["clips"] = [{"id": "flight", "asset_id": asset, "start_ms": 500,
                                      "source_in_ms": 1000, "source_out_ms": 3500, "speed": .5}]
    assert client.post(f"{url}/revisions", json={"expected_revision": 0, "timeline": timeline}).status_code == 201
    log = "time_ms,speed_mps,altitude_m,latitude,longitude\n0,1,12,2,3\n1000,4,14,8,9\n2000,5,15,4,2\n"
    response = client.post(f"{url}/telemetry", json={"asset_id": asset, "format": "csv", "document": log,
                          "clip_id": "flight", "expected_revision": 1, "overlay_fields": ["speed_mps", "altitude_m"]})
    assert response.status_code == 200, response.text
    draft = response.json()
    assert "latitude" not in draft["field_units"] and "longitude" not in draft["field_units"]
    first = draft["overlay_timeline"]["tracks"][-1]["cues"][0]
    assert first["start_ms"] == 500 and "Speed 14.4 km/h" in first["text"]
    assert client.get(url).json()["revision"] == 1


def test_cross_flight_selection_preserves_user_pins_and_explains_repeat_suppression():
    from sutramotion.services.ai_editor.director import select_flights

    signature = {"hashes": ["aaaaaaaaaaaaaaaa", "6666666666666666", "cccccccccccccccc"],
                 "light": [.4, .5, .6], "sample_range_ms": [0, 2000]}
    shot = {"source_start_ms": 0, "source_end_ms": 2000, "label": "steady_footage",
            "evidence": {"comparison_signature": signature}}
    pin = {"source_start_ms": 2000, "source_end_ms": 2700, "label": "must_keep", "score": None}
    reports = {"one": {"highlights": [{**shot, "score": 75}]}, "two": {"highlights": [{**shot, "score": 70}, pin]}}
    rejected = []
    selected = select_flights(reports, 2700, chronological=True, duplicates=rejected)
    assert [(clip["asset_id"], clip["source_start_ms"], clip["source_end_ms"]) for clip in selected] == [
        ("one", 0, 2000), ("two", 2000, 2700)]
    assert rejected[0]["asset_id"] == "two" and rejected[0]["similar_to_asset_id"] == "one"


@pytest.mark.slow
def test_cpu_silent_and_captioned_video_through_api(studio, tmp_path):
    client, store = studio
    silent = tmp_path / "silent.mp4"
    voice = tmp_path / "voice.wav"
    graphic = tmp_path / "card.png"
    run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=6", "-an",
                "-c:v", "libx264", "-threads", "2", str(silent)], timeout=30)
    run_ffmpeg(["-f", "lavfi", "-i", "sine=frequency=530:duration=4:sample_rate=48000", str(voice)], timeout=30)
    run_ffmpeg(["-f", "lavfi", "-i", "color=c=blue:size=160x160", "-frames:v", "1", "-threads", "1", str(graphic)], timeout=30)
    project, url = create(client, "Synthetic production")
    asset = upload(client, store, url, silent)
    assert upload(client, store, url, silent) == asset
    thumbnail = client.get(f"{url}/assets/{asset}/thumbnail")
    assert thumbnail.status_code == 200 and thumbnail.content[:2] == b"\xff\xd8"
    speech = job(client, store, url, "transcribe", 0, asset_id=asset)
    assert speech["result"]["cues"] == [] and speech["result"]["reason"] == "Source has no audio stream"
    selected = job(client, store, url, "plan", 0, asset_id=asset, target_ms=2500)["result"]
    assert selected["mode"] == "rules"
    timeline = selected["timeline"]
    timeline["profile"] = {"width": 320, "height": 180, "fps": 30}
    response = client.post(f"{url}/revisions", json={"expected_revision": 0, "timeline": timeline, "label": "Silent highlights"})
    assert response.status_code == 201, response.text
    exported = job(client, store, url, "render", 1)
    assert exported["result"]["full_decode"] and not exported["result"]["has_audio"]
    assert exported["result"]["inspection"]["state"] == "sampled"
    assert not exported["result"]["inspection"]["audio_checked"]
    cached = job(client, store, url, "render", 1)
    assert cached["result"]["sha256"] == exported["result"]["sha256"] and cached["result"]["cache_hit"]
    response = client.get(f"{url}/jobs/{exported['id']}/media", headers={"Range": "bytes=0-63"})
    assert response.status_code == 206 and b"ftyp" in response.content
    assert response.headers["cache-control"] == "private, no-store"

    narration = upload(client, store, url, voice)
    overlay = upload(client, store, url, graphic)
    timeline = project["timeline"]
    timeline["profile"] = {"width": 360, "height": 640, "fps": 30}
    timeline["tracks"][0]["clips"] = [{"id": "v", "asset_id": asset, "start_ms": 0, "source_in_ms": 400,
                                        "source_out_ms": 4400, "fit": "cover", "crop": {"x": .1, "y": 0, "width": .8, "height": 1}}]
    timeline["tracks"][1]["clips"] = [{"id": "a", "asset_id": narration, "start_ms": 0, "source_out_ms": 4000}]
    timeline["tracks"][2]["cues"] = [{"id": "cue", "start_ms": 200, "end_ms": 2100, "text": "Synthetic approved transcript"}]
    timeline["tracks"].append({"id": "graphic", "name": "Graphic", "kind": "video", "clips": [
        {"id": "g", "asset_id": overlay, "start_ms": 1100, "source_out_ms": 500, "opacity": .55}]})
    assert client.post(f"{url}/revisions", json={"expected_revision": 0, "timeline": timeline}).status_code == 409
    response = client.post(f"{url}/revisions", json={"expected_revision": 1, "timeline": timeline, "label": "Captioned short"})
    assert response.status_code == 201, response.text
    preview = job(client, store, url, "preview", 2, start_ms=700, end_ms=2500)
    assert preview["result"]["duration_ms"] == 1800
    short = job(client, store, url, "render", 2)
    assert short["result"]["has_audio"] and short["result"]["captions"]
    assert short["result"]["true_peak_db"] < 0
    assert (short["result"]["width"], short["result"]["height"], short["result"]["duration_ms"]) == (360, 640, 4000)
    sidecar = client.get(f"{url}/jobs/{short['id']}/media?artifact=srt")
    assert "00:00:00,200 --> 00:00:02,100" in sidecar.text
    response = client.post(f"{url}/review", json={"revision": 2, "time_ms": 800, "body": "Review the caption timing"})
    assert response.status_code == 201 and response.json()["time_ms"] == 800
    note_id = response.json()["id"]
    assert client.post(f"{url}/review/{note_id}/resolve").json()["resolved_at"]
    assert client.get(f"{url}/review?revision=2").json()[0]["id"] == note_id
    assert client.get(f"{url}/revisions/2").json()["timeline"]["profile"]["height"] == 640
    proposal = client.post(f"{url}/operations", json={"expected_revision": 2, "edits": [
        {"op": "split", "clip_id": "v", "at_ms": 2300, "right_id": "v-right"},
        {"op": "set_gain", "clip_id": "v-right", "gain": .75}]})
    assert proposal.status_code == 200, proposal.text
    assert [item["id"] for item in proposal.json()["timeline"]["tracks"][0]["clips"]] == ["v", "v-right"]
    assert len(client.get(url).json()["timeline"]["tracks"][0]["clips"]) == 1
    exchange = job(client, store, url, "interchange", 2)
    archive = client.get(f"{url}/jobs/{exchange['id']}/media?artifact=package")
    with ZipFile(BytesIO(archive.content)) as bundle:
        assert "timeline.otio" in bundle.namelist()
        assert len([name for name in bundle.namelist() if name.startswith("media/")]) == 3
    restored = client.post(f"{url}/restore", json={"expected_revision": 2, "revision": 1}).json()
    assert restored["revision"] == 3 and restored["timeline"]["profile"]["height"] == 180
    assert sha256(silent) == sha256(store.asset_path(next(item for item in restored["assets"] if item["id"] == asset)))


def test_editor_auth_csrf_job_privacy_and_restart(studio, monkeypatch):
    client, store = studio
    capabilities = client.get("/api/ai-editor/capabilities")
    assert capabilities.status_code == 200 and capabilities.json()["core"]["ffmpeg"]
    _, url = create(client)
    token = client.headers["X-SutraMotion"]
    assert client.post(PROJECTS, json={"title": "CSRF check"}, headers={"X-SutraMotion": "wrong"}).status_code == 403
    queued = client.post(f"{url}/jobs", json={"kind": "plan", "expected_revision": 0, "brief": "Trim the opening"}).json()
    job_id = queued["id"]
    assert store.queue.claim()["id"] == job_id
    assert store.queue.recover_interrupted() == 1
    assert client.get(f"{url}/jobs/{job_id}").json()["state"] == "queued"
    assert client.get(f"/api/jobs/{job_id}").status_code == 404
    assert job_id not in client.get("/api/events?once=true").text
    assert client.post(f"/api/jobs/{job_id}/cancel").status_code == 404
    assert job_id not in json.dumps(client.get("/api/jobs").json())
    api_app.app.dependency_overrides[current_user] = lambda: {"id": -1, "role": "producer", "csrf_token": token}
    try:
        assert client.get(url).status_code == 404
        assert client.post(f"{url}/jobs/{job_id}/cancel").status_code == 404
        assert client.get(f"{url}/jobs/{job_id}/media").status_code == 404
    finally:
        api_app.app.dependency_overrides.pop(current_user, None)
    assert client.post(f"{url}/jobs/{job_id}/cancel").json()["state"] == "cancelled"
    retry = client.post(f"{url}/jobs/{job_id}/retry").json()
    assert retry["id"] != job_id and retry["revision"] == queued["revision"]


def test_additive_schema_preserves_legacy_records(tmp_path):
    import sqlite3

    database = tmp_path / "existing.db"
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("CREATE TABLE projects(id TEXT PRIMARY KEY, title TEXT NOT NULL, path TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
        db.execute("INSERT INTO projects VALUES('existing','Existing explainer','local','2025','2025')")
    queue = JobQueue(database)
    with closing(queue.connect()) as db:
        assert db.execute("SELECT title FROM projects WHERE id='existing'").fetchone()[0] == "Existing explainer"
        assert db.execute("SELECT count(*) FROM editor_revisions").fetchone()[0] == 0


def test_cli_uses_same_database_as_browser(studio, tmp_path):
    from typer.testing import CliRunner

    from sutramotion.cli import app

    client, store = studio
    runner = CliRunner()
    result = runner.invoke(app, ["editor", "create", "CLI import"])
    assert result.exit_code == 0, result.output
    project = json.loads(result.stdout)
    source = tmp_path / "from-cli.wav"
    run_ffmpeg(["-f", "lavfi", "-i", "sine=frequency=400:duration=1", str(source)], timeout=20)
    result = runner.invoke(app, ["editor", "import", project["id"], str(source)])
    assert result.exit_code == 0, result.output
    job_id = json.loads(result.stdout)["id"]
    assert work(store, job_id)["state"] == "completed"
    record = client.get(f"{PROJECTS}/{project['id']}").json()
    assert record["assets"][0]["name"] == source.name
    assert json.loads(runner.invoke(app, ["editor", "status", project["id"], job_id]).stdout)["state"] == "completed"


def test_director_rejects_unknown_ids_and_repairs_in_scope(monkeypatch):
    from sutramotion.services.ai_editor import director
    from sutramotion.services.ai_editor.timeline import Clip, Timeline

    timeline = Timeline()
    timeline.tracks[0].clips = [Clip(id="shot", asset_id="original", start_ms=0, source_in_ms=100, source_out_ms=2000)]
    assets = {"original": {"kind": "video", "duration_ms": 2500, "audio_streams": 0, "has_audio": False}}
    replies = iter([{"summary": "Invalid ID", "trims": [{"clip_id": "unknown", "source_in_ms": 100, "source_out_ms": 500}]},
                    {"summary": "Trimmed the start", "trims": [{"clip_id": "shot", "source_in_ms": 400, "source_out_ms": 2000}]}])
    calls = []

    def completion(provider, messages, schema, **kwargs):
        calls.append((len(messages), kwargs["role"]))
        return json.dumps(next(replies))

    monkeypatch.setattr(director, "request_structured", completion)
    result = director.model_plan(timeline, assets, "Trim the start", depth="professional", selected="shot")
    assert calls == [(2, "editor-director"), (3, "editor-director")]
    assert result["changed_clip_ids"] == ["shot"]
    assert result["timeline"]["tracks"][0]["clips"][0]["source_in_ms"] == 400
    assert timeline.tracks[0].clips[0].source_in_ms == 100


def test_ripple_trim_shifts_and_splits_linked_tracks():
    from sutramotion.services.ai_editor.operations import RippleTrim, apply
    from sutramotion.services.ai_editor.timeline import Timeline

    doc = {"tracks": [
        {"id": "main", "name": "Main cut", "kind": "video", "clips": [
            {"id": "a", "asset_id": "v", "start_ms": 0, "source_out_ms": 5000},
            {"id": "b", "asset_id": "v", "start_ms": 5000, "source_in_ms": 5000, "source_out_ms": 10000}]},
        {"id": "overlay", "name": "Overlay", "kind": "video", "clips": [
            {"id": "overlay-1", "asset_id": "v", "start_ms": 2500, "source_out_ms": 4500}]},
        {"id": "audio", "name": "Audio", "kind": "audio", "clips": [
            {"id": "bed", "asset_id": "sound", "start_ms": 0, "source_out_ms": 10000}]},
        {"id": "captions", "name": "Captions", "kind": "caption", "cues": [
            {"id": "c1", "start_ms": 2500, "end_ms": 5500, "text": "Spanning cut"},
            {"id": "c2", "start_ms": 5600, "end_ms": 6200, "text": "Next line"}]}],
        "markers": [{"id": "m1", "time_ms": 4000, "label": "Inside cut"},
                    {"id": "m2", "time_ms": 6000, "label": "Scene B"}]}
    assets = {"v": {"kind": "video", "duration_ms": 10_000, "has_audio": False, "audio_streams": 0},
              "sound": {"kind": "audio", "duration_ms": 10_000, "has_audio": True, "audio_streams": 1}}
    timeline = Timeline.model_validate(doc)
    action = RippleTrim(op="ripple_trim", clip_id="a", source_in_ms=0, source_out_ms=3000)
    updated = apply(timeline, assets, [action])
    assert timeline.duration_ms == 10_000
    assert updated.duration_ms == 8000 and updated.tracks[0].clips[1].start_ms == 3000
    assert [(c.start_ms, c.source_in_ms, c.source_out_ms) for c in updated.tracks[1].clips] == [(2500, 0, 500), (3000, 2500, 4500)]
    assert [(c.start_ms, c.source_in_ms, c.source_out_ms) for c in updated.tracks[2].clips] == [(0, 0, 3000), (3000, 5000, 10000)]
    assert [(c.start_ms, c.end_ms) for c in updated.tracks[3].cues] == [(2500, 3500), (3600, 4200)]
    assert [m.time_ms for m in updated.markers] == [3000, 4000]
    timeline.tracks[2].locked = True
    with pytest.raises(ValueError, match="Unlock Audio"):
        apply(timeline, assets, [action])
    assert timeline.tracks[0].clips[1].start_ms == 5000


def test_director_runs_multiple_typed_operations_on_draft(monkeypatch):
    from sutramotion.services.ai_editor import director
    from sutramotion.services.ai_editor.timeline import Clip, Timeline

    timeline = Timeline()
    timeline.tracks[0].clips = [Clip(id="a", asset_id="video", start_ms=0, source_out_ms=5000),
                                Clip(id="b", asset_id="video", start_ms=5000, source_in_ms=5000, source_out_ms=10000)]
    assets = {"video": {"kind": "video", "duration_ms": 10000, "audio_streams": 0, "has_audio": False}}
    turns = iter([
        {"summary": "Shorten the opening", "next_step": "continue", "edits": [
            {"op": "ripple_trim", "clip_id": "a", "source_in_ms": 0, "source_out_ms": 3000}]},
        {"summary": "The cut closes and gets a marker", "edits": [
            {"op": "add_marker", "marker": {"id": "cut", "time_ms": 3000, "label": "Second shot"}}]},
    ])

    def respond(_provider, messages, _schema, **kwargs):
        assert kwargs["role"] == "editor-director"
        if len(messages) == 3:
            status = json.loads(messages[-1]["content"])
            assert status["tool_result"] == "accepted" and status["changed_clip_ids"] == ["a", "b"]
            assert status["timeline"][0]["clips"][1]["start_ms"] == 3000
        return json.dumps(next(turns))

    monkeypatch.setattr(director, "request_structured", respond)
    draft = director.model_plan(timeline, assets, "Ripple trim the first clip and mark the next shot", depth="professional", selected=None)
    assert draft["operations"] == ["ripple_trim", "add_marker"]
    assert Timeline.model_validate(draft["timeline"]).duration_ms == 8000
    assert draft["timeline"]["markers"][0]["time_ms"] == 3000 and timeline.markers == []


@pytest.mark.slow
def test_multiflight_rules_plan_and_soundtrack_render(studio, tmp_path):
    from sutramotion.services.ai_editor.director import select_flights
    from sutramotion.services.ai_editor.timeline import Timeline

    client, store = studio
    _, url = create(client, "Multi-source edit")
    first, second, music = (tmp_path / name for name in ("first.mp4", "second.mp4", "click.wav"))
    for camera, pattern in ((first, "testsrc2"), (second, "smptebars")):
        run_ffmpeg(["-f", "lavfi", "-i", f"{pattern}=size=320x180:rate=24:duration=6", "-c:v", "libx264",
                    "-threads", "2", str(camera)], timeout=30)
    run_ffmpeg(["-f", "lavfi", "-i", "aevalsrc=0.8*sin(2*PI*650*t)*lt(mod(t+0.07\\,0.5)\\,0.04):s=48000:d=6",
                str(music)], timeout=30)
    ids = [upload(client, store, url, path) for path in (first, second, music)]
    planned = job(client, store, url, "plan", 0, mode="rules", asset_ids=ids[:2], target_ms=3000,
                  music_asset_id=ids[-1])["result"]
    assert {row["asset_id"] for row in planned["highlight_map"]} == set(ids[:2])
    score_order = select_flights(planned["evidence"]["sources"], 3000, chronological=False)
    assert [shot["score"] for shot in score_order] == sorted((shot["score"] for shot in score_order), reverse=True)
    assert planned["evidence"]["music"]["onset_count"] > 2
    assert planned["beat_cuts"] and planned["highlight_map"][0]["output_end_ms"] == planned["beat_cuts"][0]["beat_ms"]
    timeline = planned["timeline"]
    timeline["profile"] = {"width": 320, "height": 180, "fps": 24}
    assert Timeline.model_validate(timeline).duration_ms <= 3000
    saved = client.post(f"{url}/revisions", json={"expected_revision": 0, "timeline": timeline})
    assert saved.status_code == 201, saved.text
    final = job(client, store, url, "render", 1)["result"]
    assert final["full_decode"] and final["has_audio"] and len(final["source_checksums"]) == 3


def test_transcript_discarded_bad_word_timing():
    from sutramotion.services.ai_editor.speech import validate_cues

    segment = {"start_ms": 100, "end_ms": 500, "text": "Spoken words",
               "words": [{"start_ms": 30, "end_ms": 250, "text": "Spoken"}]}
    cue, = validate_cues([segment], 1000)
    assert cue["timing"] == "segment-only" and cue["words"] == []
    with pytest.raises(ValueError, match="overlapping segment"):
        validate_cues([segment, segment], 1000)


@pytest.mark.slow
def test_vfr_rotation_and_disguised_playlist(studio, tmp_path):
    from sutramotion.services.ai_editor.media import inspect

    client, store = studio
    vfr = tmp_path / "vfr.mp4"
    rotated = tmp_path / "rotated.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=2", "-vf",
                "select='not(mod(n,3))+gte(n,30)'", "-fps_mode", "vfr", "-c:v", "libx264", "-threads", "2", str(vfr)],
               timeout=30)
    run_ffmpeg(["-display_rotation:v:0", "90", "-i", str(vfr), "-c", "copy", str(rotated)], timeout=30)
    observed = inspect(rotated)
    assert (observed["width"], observed["height"], observed["rotation"]) == (180, 320, 90)
    assert 1900 <= observed["duration_ms"] <= 2000
    project, url = create(client, "VFR and rotation")
    asset = upload(client, store, url, rotated)
    timeline = project["timeline"]
    timeline["profile"] = {"width": 180, "height": 320, "fps": 24}
    timeline["tracks"][0]["clips"] = [{"id": "first", "asset_id": asset, "start_ms": 0,
                                       "source_in_ms": 200, "source_out_ms": 1800, "speed": .5}]
    assert client.post(f"{url}/revisions", json={"expected_revision": 0, "timeline": timeline}).status_code == 201
    result = job(client, store, url, "render", 1)["result"]
    assert (result["fps"], result["width"], result["height"]) == (24, 180, 320)
    assert abs(result["duration_ms"] - 3200) <= 42 and result["full_decode"]
    retimed = client.post(f"{url}/operations", json={"expected_revision": 1, "dry_run": False, "edits": [
        {"op": "speed_segments", "clip_id": "first", "sections": [
            {"source_out_ms": 1000, "speed": .5}, {"source_out_ms": 1800, "speed": 2}]}]})
    assert retimed.status_code == 200, retimed.text
    parts = retimed.json()["timeline"]["tracks"][0]["clips"]
    assert [(clip["start_ms"], clip["speed"]) for clip in parts] == [(0, .5), (1600, 2)]
    second_render = job(client, store, url, "render", 2)["result"]
    assert second_render["duration_ms"] == 2000 and second_render["full_decode"]

    playlist = b"#EXTM3U\n#EXTINF:30,\nhttp://127.0.0.1:1/outside.mp4\n#EXT-X-ENDLIST\n"
    assert client.post(f"{url}/uploads", json={"name": "source.m3u8", "size": len(playlist)}).status_code == 422
    opened = client.post(f"{url}/uploads", json={"name": "source.mp4", "size": len(playlist)}).json()
    upload_url = f"{url}/uploads/{opened['id']}"
    assert client.put(upload_url, params={"offset": 0}, content=playlist).status_code == 200
    ingest = client.post(f"{upload_url}/finish").json()
    failed = work(store, ingest["id"])
    assert failed["state"] == "failed" and "selected local demuxer" in failed["error"]
    assert client.delete(upload_url).status_code == 204

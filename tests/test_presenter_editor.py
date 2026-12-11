import base64
import io
import json
import uuid
from contextlib import closing

import pytest
from PIL import Image

from sutramotion.jobs.queue import JobQueue
from sutramotion.jobs.worker import run_loop
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services import presenter_editor as editor
from sutramotion.services import presenter_local_profiles as profiles
from sutramotion.services.presenter_composition import output_path


def test_saved_revision_batch_and_render_worker(tmp_path, monkeypatch):
    source = tmp_path / "source.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "color=blue:s=160x120:r=30:d=0.5", "-f", "lavfi", "-i",
                "sine=frequency=440:duration=0.5", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(source)])
    monkeypatch.setattr(editor, "rendered_asset", lambda *_: source)
    queue = JobQueue(tmp_path / "jobs.db")
    png = io.BytesIO()
    Image.new("RGB", (100, 200), "orange").save(png, "PNG")
    background = editor.import_media(tmp_path, queue, png.getvalue(), "background.png", "image", 1)["id"]
    with closing(queue.connect()) as db:
        assert editor.asset_path(tmp_path, db, background, likeness="image").is_file()
        with pytest.raises(ValueError, match="recording"):
            editor.asset_path(tmp_path, db, background, likeness="recording")
    film = editor.Film(title="Welcome {{name}}", format="reel", brand_logo=background, scenes=[
        editor.Scene(render="a"*32, layout="side", background=background, caption="Hello {{name}}"),
        editor.Scene(render="b"*32, layout="bubble", color="#ffffff", caption="Welcome!"),
    ])
    saved = editor.save_project(queue, film, 1, None, 0)
    editor.save_project(queue, film, 1, saved["id"], 1)
    with pytest.raises(ValueError, match="Project changed"):
        editor.save_project(queue, film, 1, saved["id"], 1)
    with closing(queue.connect()) as db:
        assert editor.project_rows(db)[0]["revision"] == 2
    personalized, = editor.personalize(film, "name\nAsha\n")
    assert personalized.title == "Welcome Asha" and personalized.scenes[0].caption == "Hello Asha"
    request = editor.snapshot(tmp_path, queue, personalized)
    job = queue.enqueue(uuid.uuid4().hex, ["reel"], request, kind="presenter_film")
    run_loop(queue, lambda row: editor.render_film(tmp_path, queue, row, request),
             stop=lambda: queue.get(job)["state"] in {"completed", "failed"}, poll_seconds=0)
    detail = queue.get(job)
    assert detail["state"] == "completed", detail["error"]
    video = output_path(tmp_path, job)
    report = json.loads(video.with_suffix(".qc.json").read_text())
    assert report["passed"] and report["checks"]["expected_frames"] and report["checks"]["captions"]
    decoded = run_ffmpeg(["-i", str(video), "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"])
    assert "720x1280" in decoded.stderr
    assert "AI-generated presenter video" in decoded.stderr
    run_ffmpeg(["-i", str(video), "-map", "0:s:0", str(tmp_path / "captions.srt")])
    assert "Hello Asha" in (tmp_path / "captions.srt").read_text()


def test_retry_reuses_generated_media_and_checks_export_before_promoting(tmp_path, monkeypatch):
    from sutramotion.providers.presenter import musetalk

    queue = JobQueue(tmp_path / "jobs.db")
    picture = io.BytesIO()
    Image.new("RGB", (32, 32), "orange").save(picture, "PNG")
    asset = editor.import_media(tmp_path, queue, picture.getvalue(), "test.png", "image", 1)
    film = editor.Film(title="Retry test", scenes=[editor.Scene(photo=asset["id"], text="First line")])
    request = editor.snapshot(tmp_path, queue, film)
    calls = []

    def speak(text, output, language):
        calls.append("speech")
        run_ffmpeg(["-f", "lavfi", "-i", "sine=frequency=440:duration=0.5", str(output)])

    def lips(profile, audio, output, **kwargs):
        calls.append("lips")
        if calls.count("lips") == 1:
            raise RuntimeError("Simulated lip sync error")
        run_ffmpeg(["-f", "lavfi", "-i", "color=blue:s=160x120:r=30:d=0.5", "-i", str(audio),
                    "-c:v", "libx264", "-c:a", "aac", "-shortest", str(output)])

    def attempt():
        identifier = queue.enqueue("presenter_retry_test", ["youtube"], request, kind="presenter_film")
        run_loop(queue, lambda row: editor.render_film(tmp_path, queue, row, request),
                 stop=lambda: queue.get(identifier)["state"] in {"completed", "failed"}, poll_seconds=0)
        return queue.get(identifier), output_path(tmp_path, identifier)

    monkeypatch.setattr(editor, "speak_stock", speak)
    monkeypatch.setattr(musetalk, "render", lips)
    first, path = attempt()
    assert first["state"] == "failed" and "Simulated lip sync error" in first["error"] and not path.exists()
    checker = editor.check_video

    def bad_export(*args, **kwargs):
        report = checker(*args, **kwargs)
        report["checks"]["decode"] = False
        return report

    monkeypatch.setattr(editor, "check_video", bad_export)
    second, path = attempt()
    assert second["state"] == "failed" and "QC failed: decode" in second["error"] and not path.exists()
    monkeypatch.setattr(editor, "check_video", checker)
    third, path = attempt()
    assert third["state"] == "completed", third["error"]
    assert path.is_file() and calls == ["speech", "lips", "lips"]


def test_local_voice_profile_updates_preserve_previous_versions_and_records(tmp_path, monkeypatch):
    from sutramotion.api import app as studio

    queue = JobQueue(tmp_path / "jobs.db")
    monkeypatch.setattr(studio, "ROOT", tmp_path)
    monkeypatch.setattr(studio, "DB", queue.db_path)
    audio = tmp_path / "test.wav"
    run_ffmpeg(["-f", "lavfi", "-i", "sine=frequency=440:duration=2", str(audio)])
    item = editor.import_media(tmp_path, queue, audio.read_bytes(), "test.wav", "audio", 1)
    profile = profiles.Profile(kind="voice", name="Test fixture", asset=item["id"], end=1.5)
    first = profiles.save(tmp_path, queue, profile)
    with closing(queue.connect()) as db:
        db.execute("INSERT INTO presenter_consents VALUES(?,?,?,?,?,?)",
                   (first["id"], first["active_version"], "Fixture", "Synthetic test fixture.", 1, "today"))
    second = profiles.save(tmp_path, queue, profile.model_copy(update={"id":first["id"], "revision":1}))
    assert profiles.reference(first["id"], "voice")["version_id"] == second["active_version"]
    with closing(queue.connect()) as db:
        assert db.execute("SELECT count(*) FROM presenter_profile_versions").fetchone()[0] == 2
        assert db.execute("SELECT version_id FROM presenter_consents").fetchone()[0] == first["active_version"]


def test_local_api_imports_photos_and_queues_training_without_consent(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from sutramotion.api import app as studio
    from sutramotion.api.auth import NO_LOGIN_ENV
    from sutramotion.api.routes import presenter_editor
    from sutramotion.services import presenter_generation, presenter_training

    queue = JobQueue(tmp_path / "jobs.db")
    monkeypatch.setattr(studio, "DB", queue.db_path)
    monkeypatch.setattr(presenter_editor, "context", lambda: (tmp_path, queue))
    monkeypatch.setattr(presenter_generation, "versions", lambda *_: {"voice_version": "fixture-v1"})
    monkeypatch.setattr(presenter_training, "sample_path", lambda *_: tmp_path / "sample.wav")
    monkeypatch.setenv(NO_LOGIN_ENV, "1")
    monkeypatch.setenv("SUTRAMOTION_REQUIRE_CONSENT", "1")
    image = io.BytesIO()
    Image.new("RGB", (16, 16), "blue").save(image, "PNG")
    with TestClient(studio.app, base_url="http://127.0.0.1:8420", client=("127.0.0.1", 50000)) as client:
        profile = client.get("/api/me").json()
        assert profile["no_login"]
        headers = {"X-SutraMotion": profile["csrf_token"]}
        result = client.post("/api/presenter-studio/editor/media", headers=headers, json={
            "name": "photo.png", "kind": "image", "data": base64.b64encode(image.getvalue()).decode(),
        })
        assert result.status_code == 201, result.text
        assets = client.get("/api/presenter-studio/editor").json()["assets"]
        assert assets == [result.json()]
        samples = [{"asset": char * 32, "text": "Synthetic test narration."} for char in "abc"]
        response = client.post("/api/presenter-studio/editor/training", headers=headers, json={
            "voice": "d" * 32, "train": samples[:2], "validation": samples[2:],
        })
        assert response.status_code == 202, response.text
        assert queue.get(response.json()["job_id"])["state"] == "queued"

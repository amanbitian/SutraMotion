import io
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
    background = editor.import_media(tmp_path, queue, png.getvalue(), "background.png", "image", "", 1)["id"]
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
    decoded = run_ffmpeg(["-i", str(video), "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"])
    assert "720x1280" in decoded.stderr
    assert "AI-generated presenter video" in decoded.stderr
    run_ffmpeg(["-i", str(video), "-map", "0:s:0", str(tmp_path / "captions.srt")])
    assert "Hello Asha" in (tmp_path / "captions.srt").read_text()


def test_local_voice_profile_keeps_old_version_and_requires_new_consent(tmp_path, monkeypatch):
    from sutramotion.api import app as studio

    queue = JobQueue(tmp_path / "jobs.db")
    monkeypatch.setattr(studio, "ROOT", tmp_path)
    monkeypatch.setattr(studio, "DB", queue.db_path)
    audio = tmp_path / "test.wav"
    run_ffmpeg(["-f", "lavfi", "-i", "sine=frequency=440:duration=2", str(audio)])
    item = editor.import_media(tmp_path, queue, audio.read_bytes(), "test.wav", "audio", "", 1)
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

import sqlite3

import pytest

from sutramotion.jobs.queue import JobQueue
from sutramotion.services import presenter_generation


def test_generation_requires_both_profile_consents(tmp_path, monkeypatch):
    queue = JobQueue(tmp_path / "jobs.db")
    monkeypatch.setattr(presenter_generation, "voice_reference", lambda *_: {"version_id": "voice-v1"})
    monkeypatch.setattr(presenter_generation, "presenter_reference", lambda *_: {"version_id": "face-v1"})
    with sqlite3.connect(queue.db_path) as db:
        db.execute("INSERT INTO presenter_consents VALUES (?,?,?,?,?,?)", ("v", "voice-v1", "Voice", "I consent", 1, "today"))
    with pytest.raises(ValueError, match="voice and presenter"):
        presenter_generation.versions(queue.db_path, "v", "p")
    with sqlite3.connect(queue.db_path) as db:
        db.execute("INSERT INTO presenter_consents VALUES (?,?,?,?,?,?)", ("p", "face-v1", "Face", "I consent", 1, "today"))
    assert presenter_generation.versions(queue.db_path, "v", "p") == {"voice_version": "voice-v1", "presenter_version": "face-v1"}


def test_generation_rejects_changed_profile_before_model_runs(tmp_path, monkeypatch):
    queue = JobQueue(tmp_path / "jobs.db")
    monkeypatch.setattr(presenter_generation, "versions", lambda *_: {"voice_version": "v2", "presenter_version": "p1"})
    with pytest.raises(ValueError, match="changed after"):
        presenter_generation.run(tmp_path, queue, {"id": "00000000-0000-0000-0000-000000000000"},
                                 {"voice": "v", "presenter": "p", "voice_version": "v1", "presenter_version": "p1"})


def test_musetalk_reports_missing_model_environment(monkeypatch, tmp_path):
    from sutramotion.providers.presenter import musetalk
    monkeypatch.setenv("SUTRAMOTION_MUSETALK_PYTHON", str(tmp_path / "missing"))
    with pytest.raises(RuntimeError, match="SUTRAMOTION_MUSETALK_PYTHON"):
        musetalk.render("profile", tmp_path / "voice.wav", tmp_path / "output.mp4")

import sqlite3

import pytest

from sutramotion.services.presenter_profiles import profiles, voice_reference


def test_catalogue_reads_active_versions_without_modifying_source(tmp_path):
    path = tmp_path / "studio.sqlite3"
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE profiles (id TEXT, kind TEXT, name TEXT, active_version TEXT, created TEXT);
            CREATE TABLE versions (id TEXT, profile_id TEXT, number INTEGER);
            INSERT INTO profiles VALUES ('p', 'voice', 'Voice', 'v2', '2026-01-01');
            INSERT INTO versions VALUES ('v1', 'p', 1), ('v2', 'p', 2);
        """)
    before = path.read_bytes()
    result = profiles(path)
    assert len(result) == 1
    assert result[0]["version"] == 2
    assert result[0]["consent"] == "not recorded in SutraMotion"
    assert path.read_bytes() == before


def test_catalogue_refuses_potentially_stale_database(tmp_path):
    path = tmp_path / "studio.sqlite3"
    path.touch()
    (tmp_path / "studio.sqlite3-wal").touch()
    with pytest.raises(RuntimeError, match="write-ahead log"):
        profiles(path)


def test_voice_reference_resolves_only_local_assets(tmp_path):
    path = tmp_path / "studio.sqlite3"
    media = tmp_path / "media"
    media.mkdir()
    (media / "reference.wav").write_bytes(b"sample")
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE profiles (id TEXT, kind TEXT, name TEXT, active_version TEXT, created TEXT);
            CREATE TABLE versions (id TEXT, profile_id TEXT, number INTEGER, settings TEXT);
            CREATE TABLE assets (id TEXT, filename TEXT);
            INSERT INTO profiles VALUES ('p', 'voice', 'Voice', 'v', '2026-01-01');
            INSERT INTO versions VALUES ('v', 'p', 1, '{"engine":"voxcpm","reference":"a"}');
            INSERT INTO assets VALUES ('a', 'reference.wav');
        """)
    result = voice_reference(path, "p")
    assert result["version_id"] == "v"
    assert result["reference"] == media / "reference.wav"
    with sqlite3.connect(path) as db:
        db.execute("UPDATE assets SET filename='../outside.wav'")
    with pytest.raises(ValueError, match="outside"):
        voice_reference(path, "p")


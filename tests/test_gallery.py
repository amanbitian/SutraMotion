import json
from contextlib import closing
from pathlib import Path
from shutil import copyfile

from fastapi.testclient import TestClient
from test_explainers import studio  # noqa: F401
from test_three_film import CUES, FORMAT, SCENE

from sutramotion.api import app as api_app
from sutramotion.api.auth import current_user
from sutramotion.engine.hashing import file_sha256
from sutramotion.models.motion_style import STYLES
from sutramotion.motion_engine.registry import styles
from sutramotion.nodes import three_film
from sutramotion.nodes.three_looks import VERSION, read_version
from sutramotion.services import bundles, explainers


def test_project_opt_in_and_saved_style_preserve_legacy_project_schema(studio):  # noqa: F811
    inputs = {"idea": "Follow the signal", "script": "The switch sends a signal to the lamp.", "voice": "none",
              "renderer": "threejs", "render_now": False}
    [standard] = explainers.create(studio, explainers.Brief(**inputs, style={"preset": "neon"}, style_name="Glass"))
    [enhanced] = explainers.create(studio, explainers.Brief(**inputs, reuse_style=standard["id"], three_look=VERSION))
    first = studio / "projects" / standard["id"]
    second = studio / "projects" / enhanced["id"]
    assert read_version(first) is None
    assert read_version(second) == VERSION
    a, *_ = explainers.load_project(first)
    b, *_ = explainers.load_project(second)
    assert a.model_dump(exclude={"id"}) == b.model_dump(exclude={"id"})
    assert a.motion_style.preset == b.motion_style.preset == "neon"
    assert "look" not in three_film.scene_data(SCENE, FORMAT, CUES, draft=False, device="cpu")
    data = three_film.scene_data(SCENE, {**FORMAT, "three_look": VERSION}, CUES, draft=False, device="cpu")
    assert set(data["look"]) == {"typography", "geometry", "materials", "lighting", "camera", "background", "animation"}


def test_catalog_serves_latest_existing_registered_cover_through_media(tmp_path, monkeypatch):
    schema = Path("sutramotion/db/schema.sql")
    (tmp_path / schema.parent).mkdir(parents=True)
    copyfile(Path(__file__).parents[1] / schema, tmp_path / schema)
    monkeypatch.setattr(api_app, "ROOT", tmp_path)
    monkeypatch.setattr(api_app, "DB", tmp_path / "gallery.db")
    monkeypatch.setitem(api_app.app.dependency_overrides, current_user, lambda: {"id": 1, "role": "owner"})
    with closing(api_app.connect()) as db:
        for version in ("earlier", "missing"):
            folder = tmp_path / "projects" / "demo" / "build" / version
            folder.mkdir(parents=True)
            files = {role: folder / name for role, name in {
                "cover": "cover.png", "video": "video.mp4", "captions": "captions.srt",
                "manifest_public": "manifest.json",
            }.items()}
            for role, file in files.items():
                file.write_text(f"{version} {role}", encoding="utf-8")
            bundles.register(db, "demo", "youtube", "draft", files)
        files["cover"].unlink()
    with TestClient(api_app.app) as client:
        assert client.get("/api/project-covers").json() == {
            "covers": {"demo": "/api/media/projects/demo/build/earlier/cover.png"},
        }
        assert client.get("/api/media/projects/demo/build/earlier/cover.png").text == "earlier cover"


def test_precomputed_gallery_covers_the_supported_engine_style_matrix():
    folder = Path(__file__).parents[1] / "web/assets/gallery/v1"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    expected = {f"classic-{preset}" for preset in STYLES}
    expected |= {f"threejs-{preset}-{edition}" for preset in STYLES for edition in ("legacy", "enhanced")}
    expected |= {f"programmable-{preset}-{version}" for preset, version in styles()}
    assert set(manifest) == expected
    for name in expected:
        for extension, limit in (("webp", 20_000), ("mp4", 80_000)):
            file = folder / f"{name}.{extension}"
            assert 0 < file.stat().st_size < limit
            assert file_sha256(file) == manifest[name]["files"][extension]

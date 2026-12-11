import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from sutramotion.models.cuemap import CueMap, Word
from sutramotion.motion_engine.contracts import Direction, Manifest, SceneMotion, StyleRef
from sutramotion.motion_engine.registry import read_manifest, resolve, styles
from sutramotion.motion_engine.timeline import compile_scene
from test_explainers import studio


SCENE = {"id":"binary", "title":"How binary signals work", "template":"Explainer",
         "segments":[{"display_text":"A low signal and a high signal.", "cue":"states"}],
         "params":{"cards":["low signal", "high signal"]}}
TIMING = CueMap(scene_id="binary", total_frames=36, cues={"states":{"start":4,"end":31}}, segments=[
    {"id":"one","cue":"states","start":4,"frames":27,"samples":43200},
])
FORMAT = {"width":640,"height":360,"safe":{"left":24,"right":24,"top":20,"bottom":20}}


def test_opt_in_and_compiled_motion_labels_follow_the_narration(tmp_path):
    assert read_manifest(tmp_path) is None
    (tmp_path / "motion").mkdir()
    (tmp_path / "motion/manifest.yaml").write_text("enabled: false\n", encoding="utf-8")
    assert read_manifest(tmp_path) is None
    words = [Word(text=text, segment_id="one", start=frame, end=frame+1)
             for text,frame in [("low",6),("signal",8),("high",21),("signal",24)]]
    data = compile_scene(SCENE, Manifest(), TIMING, words, FORMAT, draft=True, avatar=False)
    assert data["style"]["id"] == "crt_terminal"
    assert data["marks"] == [6, 21]
    assert data == compile_scene(SCENE, Manifest(), TIMING, words, FORMAT, draft=True, avatar=False)


def test_invalid_style_mix_and_unapproved_labels_are_rejected():
    with pytest.raises(ValueError, match="does not support"):
        resolve(Direction(style=StyleRef(id="paper_physics"), effects="scanlines"))
    with pytest.raises(ValidationError):
        SceneMotion.model_validate({"script":"alert(1)"})
    manifest = Manifest.model_validate({"overrides":{"binary":{"plan":{"component":"flow","labels":["Unchecked fact"]}}}})
    with pytest.raises(ValueError, match="compiled storyboard"):
        compile_scene(SCENE, manifest, TIMING, [], FORMAT, draft=True, avatar=False)


@pytest.mark.provider
@pytest.mark.parametrize("style", [key[0] for key in styles()])
def test_real_browser_scene_with_random_access_qa(tmp_path, style):
    from sutramotion.media.ffmpeg import run_ffmpeg
    from sutramotion.motion_engine.assets import load_sprite, prepare_art
    from sutramotion.motion_engine.render import render

    runtime = Path(__file__).parents[1] / "sutramotion"
    if not shutil.which("node") or not (runtime / "nodes/three_film/node_modules/playwright-core").is_dir():
        pytest.skip("Requires the local browser rendering dependencies")
    solver = "rapier" if style == "paper_physics" and (
        runtime / "motion_engine/node_modules/@dimforge/rapier2d-deterministic-compat"
    ).is_dir() else "procedural"
    manifest = Manifest(direction=Direction(style=StyleRef(id=style), camera="drift", solver=solver))
    if style == "pixel_science":
        from PIL import Image

        assets = tmp_path / "motion/assets"
        assets.mkdir(parents=True)
        atlas = assets / "pulse.png"
        with Image.new("RGB", (8, 8), "orange") as image:
            image.paste("blue", (4, 0, 8, 8))
            image.save(atlas)
        (assets / "pulse.json").write_text(json.dumps({"frames": [
            {"frame": {"x":x, "y":0, "w":4, "h":8}, "duration":80} for x in (0, 4)
        ]}), encoding="utf-8")
        with pytest.raises(ValueError, match="license notice"):
            load_sprite(tmp_path, "pulse")
        (assets / "pulse.license.txt").write_text("Project-owned test sprite", encoding="utf-8")
        manifest.overrides["binary"] = SceneMotion(sprite="pulse", sprite_cue="states")
    plan = compile_scene(SCENE, manifest, TIMING, [], FORMAT, draft=True, avatar=False, project=tmp_path)
    if style == "pixel_science":
        assert plan["sprite"]["start"] == 4
        plan["art"] = prepare_art(tmp_path, atlas)
    path = tmp_path / "scene.mp4"
    qa = render(plan, path, FORMAT)
    assert qa["deterministicSeek"] and qa["blockedRequests"] == 0
    assert qa["frames"] == 36 and qa["textFit"]
    assert len({sample["sha256"] for sample in qa["samples"]}) > 1
    assert path.stat().st_size > 1024 and path.with_suffix(".png").is_file()
    if solver == "rapier":
        assert qa["physics"]["timestepHz"] == 60
    if style == "pixel_science":
        assert qa["sprite_atlas_hash"] == plan["sprite"]["hash"]
    run_ffmpeg(["-i", str(path), "-f", "null", "-"], timeout=20)


def test_schedule_pins_channel_version_waits_for_job_and_stops_after_failure(tmp_path):
    from sutramotion.jobs.queue import JobQueue
    from sutramotion.motion_engine import production

    queue = JobQueue(tmp_path / "jobs.db")
    profile = production.Channel(id="motion_test", audience="Beginners", topics=["Why leaves fall", "How rivers move"],
                                 required_phrases=["Seasonal changes"], motion=Manifest())
    production.save_channel(tmp_path, queue, profile, 1)
    key = production.schedule(queue, production.Schedule(channel="motion_test", version=1, interval_minutes=10))
    production.save_channel(tmp_path, queue, profile.model_copy(update={"base_version":1,"topics":["A different topic"]}), 1)
    current = datetime.now(UTC) + timedelta(minutes=1)
    assert production.tick(queue, current) == 1
    job = queue.claim()
    assert json.loads(job["payload"])["_motion_channel"] == {
        "id":"motion_test", "version":1, "schedule":key, "topic_index":0,
    }
    assert "Why leaves fall" in json.loads(job["payload"])["idea"]
    assert json.loads(job["payload"])["_motion_narration_rules"]["required"] == ["Seasonal changes"]
    assert production.tick(queue, current + timedelta(minutes=20)) == 0
    queue.finish(job["id"], "quarantined")
    assert production.tick(queue, current + timedelta(minutes=20)) == 0
    assert production.overview(queue)["schedules"][0]["stopped"]


def test_topic_suggestions_use_only_ready_local_ideas(tmp_path):
    from contextlib import closing

    from sutramotion.jobs.queue import JobQueue
    from sutramotion.motion_engine.production import suggested_topics
    from sutramotion.services import ideas

    queue = JobQueue(tmp_path / "jobs.db")
    with closing(queue.connect()) as db:
        ready = ideas.create(db, "Why leaves fall")
        ideas.update(db, ready["id"], {"status":"ready"})
        ideas.create(db, "A private inbox idea")
    assert suggested_topics(tmp_path, queue) == [{"id":ready["id"], "title":"Why leaves fall"}]


def test_review_retries_once_and_preserves_approved_content(tmp_path, monkeypatch):
    from sutramotion.motion_engine import assurance, render

    plans = []
    reports = iter([{"passed":False, "score":70, "findings":[]}, {"passed":True, "score":90, "findings":[]}])
    monkeypatch.setattr(render, "render", lambda plan, *args, **kwargs: plans.append(plan) or {"textFit":True})
    monkeypatch.setattr(assurance, "review", lambda *args: next(reports))
    plan = compile_scene(SCENE, Manifest(direction=Direction(camera="drift")), TIMING, [], FORMAT,
                         draft=True, avatar=False)
    report = render.render_reviewed(plan, tmp_path / "scene.mp4", FORMAT, root=tmp_path)
    assert [item["score"] for item in report["visual_review"]] == [70, 90]
    assert plans[1]["direction"]["camera"] == "still"
    assert all(plans[0][key] == plans[1][key] for key in ("component", "style", "marks", "frames"))
    monkeypatch.setattr(assurance, "review", lambda *args: {"passed":False, "score":70, "findings":[]})
    plans.clear()
    with pytest.raises(ValueError, match="failed after one repair"):
        render.render_reviewed(plan, tmp_path / "scene.mp4", FORMAT, root=tmp_path)
    assert len(plans) == 2


def test_director_retries_plan_with_unapproved_labels(tmp_path, monkeypatch):
    from sutramotion.api.routes import motion
    from sutramotion.services import drafting

    replies = iter([
        {"component":"flow", "labels":["Invented label"], "cues":["states"]},
        {"component":"flow", "labels":["high signal"], "cues":["states"]},
    ])
    monkeypatch.setattr(motion, "project_directory", lambda project_id: tmp_path)
    monkeypatch.setattr(motion, "compile_project", lambda *args, **kwargs: ({"scenes":[SCENE]}, []))
    monkeypatch.setattr(drafting, "request_structured", lambda *args, **kwargs: json.dumps(next(replies)))
    result = motion.direct_scene("test", motion.DirectorRequest(scene="binary", direction="Show the high signal"))
    assert result["plan"].labels == ["high signal"]
    assert result["plan"].cues == ["states"]


def test_director_uses_narration_for_incomplete_known_cue_assignments(tmp_path, monkeypatch):
    from sutramotion.api.routes import motion
    from sutramotion.services import drafting

    monkeypatch.setattr(motion, "project_directory", lambda project_id: tmp_path)
    monkeypatch.setattr(motion, "compile_project", lambda *args, **kwargs: ({"scenes":[SCENE]}, []))
    monkeypatch.setattr(drafting, "request_structured", lambda *args, **kwargs: json.dumps({
        "component":"domino", "labels":["low signal", "high signal"], "cues":["states"],
    }))
    result = motion.direct_scene("test", motion.DirectorRequest(scene="binary", direction="Show both signal states"))
    assert result["plan"].labels == ["low signal", "high signal"]
    assert result["plan"].cues == [] and result["timing"] == "narration"


@pytest.mark.slow
def test_full_motion_export_reuses_cache_and_refuses_a_changed_queued_revision(studio, monkeypatch):
    from sutramotion.jobs.queue import JobQueue
    from sutramotion.jobs.worker import JobRejected
    from sutramotion.media.ffmpeg import _binary
    from sutramotion.motion_engine.production import enforce_narration
    from sutramotion.motion_engine.revisions import revision
    from sutramotion.services.builds import enqueue, run_build
    from sutramotion.services.explainers import Brief, create

    if not shutil.which("node"):
        pytest.skip("Requires Node")
    try:
        _binary("ffprobe")
    except RuntimeError:
        pytest.skip("Requires FFprobe")
    item, = create(studio, Brief(idea="How signals work", script="A low signal can carry information. A high signal can carry information too.",
                                format="both", voice="none", audio="voice", video_device="cpu", character=False,
                                motion=Manifest(direction=Direction(style=StyleRef(id="crt_terminal")))))
    project = studio / "projects" / item["id"]
    enforce_narration(project, ["low signal"], ["electrical current"])
    with pytest.raises(JobRejected, match="forbidden channel narration phrase"):
        enforce_narration(project, [], ["low signal"])
    database = studio / "data/jobs.db"
    job = enqueue(studio, database, item["id"], ["youtube"], {"preview":True})
    payload = json.loads(JobQueue(database).get(job)["payload"])
    pinned = revision(project)
    assert payload["motion_revision"] == pinned
    for expected_hits in (0, 1):
        result = run_build(studio, item["id"], ["youtube", "reel"], preview=True, db_path=database, motion_revision=pinned)
        for export in result["formats"].values():
            manifest = json.loads(Path(export["manifest"]).read_text(encoding="utf-8"))
            assert manifest["programmable_motion"]["revision"] == pinned
            assert manifest["visual_cache_hits"] == expected_hits
    path = project / "motion/manifest.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("seed: 42", "seed: 99"), encoding="utf-8")
    with pytest.raises(ValueError, match="changed after queueing"):
        run_build(studio, item["id"], ["youtube"], preview=True, db_path=database, motion_revision=pinned)

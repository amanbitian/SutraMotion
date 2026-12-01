import base64
import json
from io import BytesIO
from pathlib import Path
from shutil import copytree

import numpy as np
import pytest
from PIL import Image, ImageChops

from sutramotion.compile.loader import load_project
from sutramotion.compile.planner import compile_plan
from sutramotion.models.cuemap import SAMPLES_PER_FRAME, CueMap, SegmentTiming
from sutramotion.models.motion_style import STYLES
from sutramotion.nodes.film_audio import marked_cue_samples, mix_film_audio
from sutramotion.nodes.visual import draw_card
from sutramotion.services import comfy_art, explainers
from sutramotion.services.footage import Clip

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def studio(tmp_path):
    for item in ("projects/fixture_demo", "public_facts", "private", "config"):
        if item == "private":
            target = tmp_path / item
            target.mkdir()
            (target / "denylist.txt").write_text("private-token-for-test\n")
        else:
            copytree(ROOT / item, tmp_path / item)
    return tmp_path


def shot(title="A useful example"):
    return explainers.FilmScene(
        title=title, setup="Imagine a lamp switching on whenever a door opens.",
        explanation="The switch sends a signal so the light knows when to turn on.",
        cards=["Door opens", "Signal arrives", "Lamp turns on"], illustration="signal",
    )


def film(title="How signals work"):
    return explainers.Film(title=title, scenes=[shot("Follow the signal"), shot("Make something happen")])


def test_local_series_saved_style_and_scoped_revision(studio, monkeypatch):
    answers = iter([
        '{"scenes":[]}',
        film("How signals work").model_dump_json(),
        film("How lights respond").model_dump_json(),
        shot("A punchier opening").model_dump_json(),
    ])
    prompts = []

    def local(provider, messages, schema, **kwargs):
        assert provider.base_url.startswith("http://127.0.0.1:")
        prompts.append([message["content"] for message in messages])
        return next(answers)

    monkeypatch.setattr(explainers, "request_structured", local)
    items = explainers.create(studio, explainers.Brief(
        idea="Explain signals in a short series", episodes=2, seconds=20,
        style={"preset": "blueprint", "accent": "#5568FB"}, style_name="Signal Studio", format="both",
    ))
    assert len(items) == 2 and items[0]["series"] == items[1]["series"]
    assert items[0]["formats"] == ["youtube", "reel"]
    assert "corrected JSON" in prompts[1][-1]
    project = studio / "projects" / items[0]["id"]
    _, before, *_ = load_project(project)
    assert before.scenes[0].params["character"] is True
    result = explainers.revise(studio, items[0]["id"], "scene_01",
                               explainers.Revision(instruction="Make the opener punchier"))
    _, after, *_ = load_project(project)
    assert result["scene"] == "scene_01"
    assert after.scenes[0].title == "A punchier opening"
    assert after.scenes[1] == before.scenes[1]
    assert after.thumbnails == before.thumbnails

    followup = explainers.create(
        studio, explainers.Brief(idea="Show how a sensor works", seconds=20, reuse_style=items[0]["id"]),
        explainers.FilmPlan(films=[film()]),
    )[0]
    assert followup["style"] == items[0]["style"]
    assert len(explainers.catalog(studio)["projects"]) == 3


def test_reference_palette_and_photo_import(studio):
    image = Image.new("RGB", (40, 40), "#144050")
    image.paste("#FFE490", (0, 0, 40, 12))
    stream = BytesIO()
    image.save(stream, format="PNG")
    data = base64.b64encode(stream.getvalue()).decode()
    item = explainers.create(
        studio, explainers.Brief(idea="Show how a sensor works", seconds=20, photo=data,
                                style_reference=data, style_name="Image palette"),
        explainers.FilmPlan(films=[film()]),
    )[0]
    directory = studio / "projects" / item["id"]
    assert (directory / "media" / "photo.png").is_file()
    assert item["style"]["background"] == "#144050"
    assert item["style"]["accent"] == "#ffe490"
    assert load_project(directory)[1].scenes[0].params["photo"] is True


def test_footage_script_is_locked_to_transcript(studio, monkeypatch):
    clips = {
        1: Clip(id=1, start=3, end=48, text="Here is an API with 3 examples."),
        2: Clip(id=2, start=51, end=96, text="Think about a waiter taking your order."),
    }

    def prepared(_, folder, name, **kwargs):
        output = folder / f"{name}.mp4"
        output.write_bytes(b"fixture")
        return output

    def transcribed(_, folder):
        (folder / "transcript.json").write_text(json.dumps([clip.model_dump() for clip in clips.values()]))
        return clips

    monkeypatch.setattr(explainers, "prepare_video", prepared)
    monkeypatch.setattr(explainers, "transcribe", transcribed)
    data = base64.b64encode(b"fixture").decode()
    plan = explainers.CutFilm(title="How an API works", scenes=[
        explainers.CutScene(title="Restaurant order", clips=(1, 2), cards=["Send an order", "Get a reply"]),
    ])
    item = explainers.create(studio, explainers.Brief(idea="Tighten the footage", footage=data), plan)[0]
    directory = studio / "projects" / item["id"]
    project, story, facts, lexicon = load_project(directory)
    compiled, issues = compile_plan(project, story, facts, lexicon, directory)
    assert compiled["build_class"] == "draft"
    assert not [issue for issue in issues if issue.severity == "error"]
    assert compiled["scenes"][0]["source_clips"][0]["text"] == clips[1].text
    story.scenes[0].segments[0] = story.scenes[0].segments[0].model_copy(update={"text": "Invented speech"})
    _, issues = compile_plan(project, story, facts, lexicon, directory, draft=True)
    assert "E_FOOTAGE" in {issue.code for issue in issues}


def test_code_motion_and_audio_mix():
    scene = {"template": "Explainer", "params": {"illustration": "orbit", "cards": ["Observe", "Compare"],
                                                 "character": True}}
    covers = []
    for preset in STYLES:
        config = {"motion_style": {"preset": preset}}
        frame = draw_card("A moving orbit", "", 540, 960, scene=scene, config=config,
                          cue="explain", motion=0.0)
        moving = draw_card("A moving orbit", "", 540, 960, scene=scene, config=config,
                           cue="explain", motion=.5)
        assert ImageChops.difference(frame, moving).getbbox() is not None
        covers.append(frame.getpixel((0, 0)))
    assert len(set(covers)) == len(STYLES)
    voice = np.zeros(96000, dtype=np.float32)
    score = mix_film_audio(voice, "score", [])
    assert len(score) == len(voice)
    assert score.any()
    assert not voice.any()


def test_comfy_output_is_bound_to_scene_contents(studio, monkeypatch):
    item = explainers.create(
        studio, explainers.Brief(idea="Show how a signal works", seconds=20),
        explainers.FilmPlan(films=[film()]),
    )[0]
    image = BytesIO()
    Image.new("RGB", (40, 40), "#144050").save(image, format="PNG")
    monkeypatch.setattr(comfy_art, "_make_image", lambda prompt, root: image.getvalue())
    comfy_art.generate(studio, item["id"], "scene_01")
    directory = studio / "projects" / item["id"]
    assert len(list((directory / "media").glob("art-scene_01-*.png"))) == 1
    assert comfy_art._workflow(comfy_art.DEFAULT_CHECKPOINT, "Illustrate a spark")["1"]["inputs"] == {
        "ckpt_name": "DreamShaper_8_pruned.safetensors",
    }


def test_pasted_script_preserves_long_narration_and_skips_model(studio, monkeypatch):
    opening = "Imagine ordering paneer biryani. The listed fee drops by 5% in this example."
    paragraph = "The restaurant sends a kitchen update. The delivery partner collects the food."
    body = "\n\n".join([paragraph] * 68)
    script = f"## Checkout\n{opening}\n\n## Delivery updates\n{body}"

    def unavailable(*args, **kwargs):
        pytest.fail("Pasted scripts do not call the model")

    monkeypatch.setattr(explainers, "request_structured", unavailable)
    film = explainers.create(studio, explainers.Brief(idea="Zomato", script=script, format="both"))[0]
    directory = studio / "projects" / film["id"]
    project, story, facts, lexicon = load_project(directory)
    plan, issues = compile_plan(project, story, facts, lexicon, directory)
    assert film["source"] == "pasted_script"
    assert set(film["formats"]) == {"youtube", "reel"}
    assert (directory / "script.txt").read_text(encoding="utf-8") == script
    assert [scene.title for scene in story.scenes[:2]] == ["Checkout", "Delivery updates"]
    assert story.scenes[0].params["illustration"] == "delivery_receipt"
    assert len(story.scenes) > 10
    saved = " ".join(seg.text for scene in story.scenes for seg in scene.segments)
    assert saved.split() == f"{opening} {body}".split()
    assert plan["build_class"] == "draft"
    assert "user-supplied script draft" in plan["class_reasons"]
    assert not [issue for issue in issues if issue.severity == "error"]


def test_pasted_script_keeps_private_values_out(studio):
    with pytest.raises(ValueError, match="private values"):
        explainers.create(studio, explainers.Brief(idea="A draft", script="This has private-token-for-test in it."))
    assert not explainers.catalog(studio)["projects"]


def test_paste_import_keeps_single_word_paragraphs_and_wraps_long_takes(studio):
    narration = "Wait!\n\n" + " ".join(["A useful word"] * 65) + ".\n\nBye!"
    item = explainers.create(studio, explainers.Brief(idea="Long paragraph", script=narration))[0]
    _, doc, *_ = load_project(studio / "projects" / item["id"])
    words = [word for scene in doc.scenes for segment in scene.segments for word in segment.text.split()]
    assert words == narration.split()
    assert len(doc.scenes) >= 3


def test_new_draft_and_legacy_unmarked_cues_use_music_without_taps():
    narration = np.zeros(96000, dtype=np.float32)
    brief = explainers.Brief(idea="New explainer")
    assert brief.audio == "score"
    ordinary = mix_film_audio(narration, brief.audio, [])
    legacy = mix_film_audio(narration, "score_and_cues", [])
    np.testing.assert_array_equal(legacy, ordinary)


def test_only_explicit_marks_add_soft_taps_at_their_visual_frames():
    timing = CueMap(scene_id="first", total_frames=48, cues={}, segments=[
        SegmentTiming(id="setup", cue="establish", start=5, frames=20, samples=32_000),
        SegmentTiming(id="body", cue="explain", start=27, frames=20, samples=32_000),
    ])
    beats = [
        {"cue": "establish", "at": 0., "text": "Opening"},
        {"cue": "establish", "at": .5, "text": "Tap here", "sound": True},
        {"cue": "establish", "at": .51, "text": "Same rendered frame", "sound": True},
        {"cue": "explain", "at": 0., "text": "Ordinary narration", "sound": False},
    ]
    assert marked_cue_samples(timing, beats[:1], offset=45) == []
    starts = marked_cue_samples(timing, beats, offset=45)
    assert starts == [60 * SAMPLES_PER_FRAME]
    voice = np.zeros(100 * SAMPLES_PER_FRAME, dtype=np.float32)
    mixed = mix_film_audio(voice, "cues", starts)
    assert not mixed[:starts[0]].any()
    assert .01 < np.max(np.abs(mixed)) < .04
    assert not mixed[starts[0] + 3200:].any()
    np.testing.assert_array_equal(mix_film_audio(voice, "voice", starts), voice)


def test_long_script_import_and_phrase_cue_resolution():
    from sutramotion.models.cuemap import Word
    from sutramotion.nodes.captions import captions_from_words
    from sutramotion.nodes.visual_cues import resolve_visual_cues
    from sutramotion.services.script_import import script_storyboard

    text = "The green signal reaches the output. " * 700
    script = f"## Signals\n### Start here\n{text}\n## Output\nThe lamp lights up."
    brief = explainers.Brief(idea="Signal walkthrough", script=script)
    assert len(script) > 24_000
    storyboard = script_storyboard(brief.idea, brief.script, ["youtube"], character=False, photo=False)
    assert storyboard.scenes[0].title == "Start here"
    assert storyboard.scenes[0].chapter == "Signals"
    assert storyboard.scenes[-1].chapter == "Output"
    assert " ".join(s.text for scene in storyboard.scenes for s in scene.segments).count("green signal") == 700

    scene = {"id": "scene_01", "params": {"visual_beats": [
        {"cue": "explain", "at": .25, "phrase": "green signal", "text": "Follow the signal", "focus": .85},
    ]}}
    words = [Word(text="The", segment_id="explanation", start=45, end=49),
             Word(text="green", segment_id="explanation", start=62, end=67),
             Word(text="signal.", segment_id="explanation", start=67, end=75)]
    resolved, warnings = resolve_visual_cues(scene, {"cuemap": {"segments": [
        {"id": "explanation", "cue": "explain", "start": 40, "frames": 45}]}, "words": words})
    assert not warnings
    assert scene["params"]["visual_beats"][0]["at"] == .25
    assert resolved["params"]["visual_beats"][0]["at"] == .5
    assert [(c.start, c.end) for c in captions_from_words(words)] == [(45, 75)]


def test_chapter_editor_versions_and_export_reuses_unedited_scene(studio):
    from shutil import which

    from sutramotion.compile.loader import load_yaml, save_yaml
    from sutramotion.engine.hashing import sha256_text
    from sutramotion.services import builds, projects

    if not which("ffmpeg") or not which("ffprobe"):
        pytest.skip("FFmpeg is required")
    path = studio / "config/formats.yaml"
    formats, _ = load_yaml(path)
    formats["youtube"].update(width=640, height=360, sting_seconds=0, safe={
        "top": 8, "bottom": 8, "left": 8, "right": 8},
        content_band=[8, 275], caption_band=[275, 350])
    save_yaml(path, formats)
    created, = explainers.create(studio, explainers.Brief(
        idea="Two chapter film", script="## Inputs\nThis is a signal. Keep it quiet.\n\n"
        "## Outputs\nThe lamp turns on. You can see it.",
        voice="none", video_device="cpu",
    ))
    project_id = created["id"]
    first = builds.run_build(studio, project_id, preview=True)["formats"]["youtube"]
    assert first["qc"]["passed"] and first["qc"]["checks"]["chapter_timeline"]
    chapters = first["qc"]["probe"]["chapters"]
    assert [chapter["tags"]["title"] for chapter in chapters] == ["Inputs", "Outputs"]
    assert Path(first["chapters"]).is_file()

    storyboard_path = projects.storyboard_path(studio, project_id)
    version = sha256_text(storyboard_path.read_bytes().decode("utf-8"))
    document = projects.read_storyboard(studio, project_id)
    document["scenes"][0]["segments"][0]["text"] = "This signal is faster."
    projects.write_storyboard(studio, project_id, document, revision=version)
    with pytest.raises(ValueError, match="storyboard changed"):
        projects.write_storyboard(studio, project_id, document, revision=version)
    second = builds.run_build(studio, project_id, preview=True)["formats"]["youtube"]
    manifest = json.loads(Path(second["manifest"]).read_text())
    first_manifest = json.loads(Path(first["manifest"]).read_text())
    assert second["qc"]["passed"]
    assert manifest["visual_cache_hits"] == 1
    assert manifest["node_keys"]["visual:scene_02"] == first_manifest["node_keys"]["visual:scene_02"]
    version = sha256_text(storyboard_path.read_bytes().decode("utf-8"))
    document["scenes"].reverse()
    projects.write_storyboard(studio, project_id, document, revision=version)
    reordered = builds.run_build(studio, project_id, preview=True)["formats"]["youtube"]
    assert [chapter["tags"]["title"] for chapter in reordered["qc"]["probe"]["chapters"]] == [
        "Outputs", "Inputs"]
    assert json.loads(Path(reordered["manifest"]).read_text())["visual_cache_hits"] == 2


def test_audio_peak_recovery_keeps_video_and_caches_both_masters(studio, monkeypatch):
    from shutil import which

    import soundfile as sf
    from sutramotion.compile.loader import load_yaml, save_yaml
    from sutramotion.services import builds

    if not which("ffmpeg") or not which("ffprobe"):
        pytest.skip("FFmpeg is required")
    path = studio / "config/formats.yaml"
    formats, _ = load_yaml(path)
    formats["youtube"].update(width=640, height=360, sting_seconds=0, safe={
        "top": 8, "bottom": 8, "left": 8, "right": 8})
    save_yaml(path, formats)
    created, = explainers.create(studio, explainers.Brief(
        idea="Clean audio example", script="## One section\nThis is a signal. It stays clear.",
        character=False, video_device="cpu", audio="voice",
    ))
    project_id = created["id"]
    project_file = studio / "projects" / project_id / "project.yaml"
    project, _ = load_yaml(project_file)
    project["providers"]["tts"] = {"name": "recorded"}
    save_yaml(project_file, project)
    output = project_file.parent / "recordings/scene_01"
    output.mkdir(parents=True)
    samples = (.12 * np.sin(np.arange(48000) * 2 * np.pi * 293 / 48000)).astype("float32")
    for segment in ("setup", "explanation"):
        sf.write(output / f"{segment}.wav", samples, 48000)
    actual_measure = builds.measure
    readings = []

    def measure_once(path, lufs, peak):
        reading = actual_measure(path, lufs, peak)
        readings.append(reading)
        return {**reading, "input_tp": peak + .05} if len(readings) % 2 else reading

    monkeypatch.setattr(builds, "measure", measure_once)
    first = builds.run_build(studio, project_id, preview=True)["formats"]["youtube"]
    assert first["qc"]["passed"] and first["qc"]["checks"]["chapter_timeline"]
    assert json.loads(Path(first["manifest"]).read_text())["audio_remastered"]
    assert len(list((studio / "cache/audio_master").rglob("meta.json"))) == 2

    def unexpected_remaster(*args):
        pytest.fail("Identical PCM missed the audio master cache")

    monkeypatch.setattr(builds, "normalize_master", unexpected_remaster)
    second = builds.run_build(studio, project_id, preview=True)["formats"]["youtube"]
    assert second["qc"]["passed"]
    assert json.loads(Path(second["manifest"]).read_text())["visual_cache_hits"] == 1


def test_short_artwork_cutaway_returns_to_the_diagram(tmp_path):
    artwork = tmp_path / "art.png"
    Image.new("RGB", (640, 360), "#C33978").save(artwork)
    settings = {"motion_style": {"preset": "blueprint"}, "film_photo": str(artwork),
                "cutaway_frames": 400}
    scene = {"title": "Shared decoder", "template": "Explainer", "params": {
        "layout": "focus", "cards": ["One model"],
        "math_diagram": {"kind": "flow", "labels": ["Token IDs", "Learned vectors"]},
    }}
    frames = [draw_card(scene["title"], "", 640, 360, scene=scene, config=settings,
                        cue="explain", progress=position, cue_position=position)
              for position in (.02, .2, .9)]
    assert [frame.getpixel((320, 190)) == (195, 57, 120) for frame in frames] == [False, True, False]

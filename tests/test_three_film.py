import json
import shutil
import sys

import pytest

from sutramotion.compile.planner import MathDiagram
from sutramotion.models.cuemap import CueMap
from sutramotion.nodes import three_film
from sutramotion.providers.tts import kokoro
from sutramotion.services import explainers

from test_explainers import film, studio  # noqa: F401  (studio is a fixture)


def diagram_film():
    plan = film("How a lamp listens")
    for scene in plan.scenes:
        scene.cards = ["A label that the model wrote: far too long"]
        scene.math_diagram = MathDiagram(kind="flow", labels=["Door", "Signal", "Lamp"])
    return plan


def test_threejs_film_requires_diagrams_and_edits_keep_them(studio, monkeypatch):  # noqa: F811
    schemas = []
    answers = iter([diagram_film().model_dump_json(), diagram_film().scenes[0].model_dump_json()])

    def local(provider, messages, schema, **kwargs):
        schemas.append(kwargs["schema_document"])
        return next(answers)

    monkeypatch.setattr(explainers, "request_structured", local)
    brief = explainers.Brief(idea="Explain how a door switches a lamp", seconds=18, renderer="threejs")
    [made] = explainers.create(studio, brief)
    project, story, _, _ = explainers.load_project(studio / "projects" / made["id"])
    assert project.explainer_renderer == "threejs"
    assert story.scenes[0].params["cards"] == ["Door", "Signal", "Lamp"]
    assert "math_diagram" in schemas[0]["$defs"]["FilmScene"]["required"]

    proposal = explainers.revise(studio, made["id"], "scene_01",
                                 explainers.Revision(instruction="Make the opening brighter"), propose=True)
    assert proposal["scene"]["params"]["math_diagram"]["labels"] == ["Door", "Signal", "Lamp"]
    assert "math_diagram" in schemas[1]["required"]


def test_classic_film_schema_leaves_diagrams_optional(studio, monkeypatch):  # noqa: F811
    schemas = []

    def local(provider, messages, schema, **kwargs):
        schemas.append(kwargs["schema_document"])
        return film().model_dump_json()

    monkeypatch.setattr(explainers, "request_structured", local)
    explainers.create(studio, explainers.Brief(idea="Explain how a door switches a lamp", seconds=18))
    assert "math_diagram" not in schemas[0]["$defs"]["FilmScene"].get("required", [])


CUES = CueMap(scene_id="scene_01", total_frames=12, cues={}, segments=[])
FORMAT = {"width": 640, "height": 360, "safe": {"left": 32, "right": 32, "top": 18, "bottom": 18},
          "motion_style": {"preset": "neon"}}
SCENE = {"title": "Follow the signal", "params": {"cards": ["Door", "Lamp"], "math_diagram": None}}


def test_scene_data_carries_the_diagram_and_readable_ink():
    data = three_film.scene_data(
        {**SCENE, "params": {**SCENE["params"], "math_diagram": {"kind": "stack", "labels": ["a", "b"]}}},
        {**FORMAT, "motion_style": {"preset": "neon", "background": "#fafafa"}}, CUES, draft=True, device="cpu",
    )
    assert data["diagram"]["kind"] == "stack"
    assert data["ink"] == "#191817"
    json.dumps(data)


@pytest.mark.skipif(not shutil.which("node") or not shutil.which("ffmpeg")
                    or not (three_film.ASSETS / "node_modules").is_dir(),
                    reason="Node.js, FFmpeg or the renderer's npm packages are unavailable")
def test_threejs_renderer_draws_a_clip(tmp_path):
    device = three_film.render(SCENE, FORMAT, CUES, tmp_path / "scene.mp4", True, device="cpu")
    assert device == "cpu"
    assert (tmp_path / "scene.mp4").stat().st_size > 1000
    assert (tmp_path / "scene.png").is_file()


def test_narration_session_loads_a_voice_once(tmp_path, monkeypatch):
    stand_in = tmp_path / "voice.py"
    log = tmp_path / "starts.txt"
    stand_in.write_text(
        "import json, sys\n"
        f"open({str(log)!r}, 'a').write('start\\n')\n"
        "for line in sys.stdin:\n"
        "    request = json.loads(line)\n"
        "    if request['text'] == 'fail':\n"
        "        print(json.dumps({'ok': False, 'error': 'no audio'}), flush=True)\n"
        "        continue\n"
        "    open(request['output'], 'wb').write(b'audio')\n"
        "    print(json.dumps({'ok': True}), flush=True)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(kokoro, "_command", lambda voice: ([sys.executable, str(stand_in)], str))
    monkeypatch.setattr(kokoro, "run_ffmpeg", lambda args: None)
    with kokoro.narration_session():
        kokoro.synthesize("first line", tmp_path / "a.wav")
        kokoro.synthesize("second line", tmp_path / "b.wav")
        assert log.read_text().splitlines() == ["start"]
        with pytest.raises(RuntimeError, match="no audio"):
            kokoro.synthesize("fail", tmp_path / "c.wav")
        kokoro.synthesize("after a failure", tmp_path / "d.wav")
    assert log.read_text().splitlines() == ["start", "start"]


def test_command_line_module_imports():
    # A syntax error here once stopped `serve` and `worker` while the rest of the suite passed.
    from sutramotion.cli import app

    assert {command.callback.__name__ for command in app.registered_commands} >= {"serve", "worker"}

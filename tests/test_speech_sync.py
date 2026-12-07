from types import SimpleNamespace

from sutramotion.compile.mentions import find, marks, unheard
from sutramotion.nodes import three_film
from sutramotion.nodes.timing import make_cuemap
from sutramotion.providers.align.proportional import fit_words
from sutramotion.providers.tts.kokoro_worker import word_times
from sutramotion.services import explainers

from test_explainers import film, studio  # noqa: F401  (studio is a fixture)


def test_a_label_is_found_where_the_narrator_says_it():
    words = "First the sentences are split into tokens, then each token is encoded.".split()
    assert find(["Sentence", "Tokens", "Encoding"], words) == [2, 6, 11]
    assert unheard(["Sentence", "Meaning", "√d"], " ".join(words)) == ["Meaning"]
    assert unheard(["Layer", "Layer", "Output"], "Each layer feeds the output.") == []
    assert unheard(["Step one", "Step two"], "The first step leads to the next step.") == []
    assert unheard(["Step one", "Step two"], "A single step.") == ["Step"]


def test_unsaid_labels_share_the_time_around_the_said_ones():
    assert marks(["Sentence", "Tokens", "Meaning"], [("a", 10), ("token", 70)], 10, 130) == [20, 70, 100]
    assert marks(["Query", "Key"], [("nothing", 10)], 10, 90) == [10, 50]


def test_an_item_lights_at_the_frame_its_name_is_spoken():
    cuemap = make_cuemap("scene_01", [("setup", "establish", 48000), ("explain", "explain", 48000)], 6, [4, 4], 9)
    scene = {"title": "Lamp", "params": {"math_diagram": {"labels": ["Switch", "Lamp"]}}}
    words = [SimpleNamespace(text="The", start=6), SimpleNamespace(text="switch", start=14),
             SimpleNamespace(text="lights", start=41), SimpleNamespace(text="the lamp.", start=55)]
    assert three_film.spoken_marks(scene, cuemap, words) == [14, 55]


def test_voice_times_become_caption_words():
    token = lambda text, space, start, end: SimpleNamespace(text=text, whitespace=space, start_ts=start, end_ts=end)
    heard = word_times([token("Self", "", .1, .3), token("-", "", .3, .35), token("attention", " ", .35, .9),
                        token("works", "", 1.0, 1.4), token(".", "", 1.4, 1.5)], 2.0)
    assert heard == [["Self-attention", 2.1, 2.9], ["works.", 3.0, 3.5]]
    dash = word_times([token("Wait", " ", .1, .4), token("—", " ", None, None), token("now", "", .8, 1.0)], 0)
    assert dash == [["Wait", .1, .4], ["—", .4, .4], ["now", .8, 1.0]]
    cuemap = make_cuemap("scene_01", [("setup", "establish", 96000)], 0, [0], 0)
    placed = fit_words({"setup": "Self-attention works."}, cuemap, {"setup": [(.1, .9), (1.0, 1.5)]})
    assert [(word.text, word.start, word.end) for word in placed] == [("Self-attention", 3, 27), ("works.", 30, 45)]


def test_a_3d_film_is_reworded_until_the_narrator_names_the_parts(studio, monkeypatch):  # noqa: F811
    import json

    rewrites = []

    def local(provider, messages, schema, **kwargs):
        if schema is explainers.Narration:
            task = json.loads(messages[1]["content"])
            rewrites.append(task["labels_to_say_in_this_order"])
            switch, lamp = task["labels_to_say_in_this_order"]
            return json.dumps({"setup": "Follow the signal as it moves.", "explanation": f"Watch the {switch} close and then the {lamp} glow in the dark room."})
        plan = film()
        diagram = {"kind": "flow", "labels": ["Switch", "Lamp"], "values": None, "details": None}
        shot = plan.scenes[0].model_copy(update={
            "setup": "Follow the signal as it moves.", "explanation": "The current travels along the wire and brings light into the dark room.",
            "math_diagram": explainers.FilmScene.model_validate(
                {**plan.scenes[0].model_dump(), "math_diagram": diagram}).math_diagram})
        return plan.model_copy(update={"scenes": [shot, shot.model_copy(update={"title": "Second look"})]}).model_dump_json()

    monkeypatch.setattr(explainers, "request_structured", local)
    [made] = explainers.create(studio, explainers.Brief(idea="Explain how a door switches a lamp", seconds=18,
                                                         renderer="threejs"))
    _, story, _, _ = explainers.load_project(studio / "projects" / made["id"])
    assert rewrites == [["Switch", "Lamp"]]
    assert story.scenes[0].segments[1].text == "Watch the Switch close and then the Lamp glow in the dark room."

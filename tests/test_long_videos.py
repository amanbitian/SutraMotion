import json
from datetime import UTC, datetime, timedelta

import pytest

from sutramotion.jobs import eta
from sutramotion.jobs.queue import JobQueue
from sutramotion.services import explainers

from test_explainers import film, studio  # noqa: F401  (studio is a fixture)


def test_a_reel_stays_short_and_a_youtube_video_does_not():
    explainers.check_length(explainers.Brief(idea="Explain a long topic", seconds=3600))
    for fmt in ("reel", "both"):
        with pytest.raises(ValueError, match="180 seconds"):
            explainers.check_length(explainers.Brief(idea="Explain a long topic", seconds=181, format=fmt))


def test_scene_counts_split_into_requests_the_model_can_finish():
    assert [explainers.scene_total(seconds) for seconds in (18, 120, 600)] == [2, 10, 50]
    assert explainers.part_sizes(10) == [10]
    assert explainers.part_sizes(50) == [8, 7, 7, 7, 7, 7, 7]
    assert all(2 <= size <= 8 for size in explainers.part_sizes(900))


def test_a_long_film_is_outlined_then_written_part_by_part(studio, monkeypatch):  # noqa: F811
    seconds = 240
    scenes = explainers.scene_total(seconds)
    sizes = explainers.part_sizes(scenes)
    words = round(seconds * 2.35 / scenes)
    tasks, shares = [], []

    def local(provider, messages, schema, **kwargs):
        task = json.loads(messages[1]["content"])
        tasks.append(task)
        if schema is explainers.Outline:
            return json.dumps({"title": "How a lamp listens", "parts": [
                {"chapter": f"Chapter {letter}", "covers": "A distinct step in the story."} for letter in "ABC"]})
        part = film("Part")
        shot = part.scenes[0].model_copy(update={
            "setup": "Follow the signal.", "explanation": " ".join(["signal"] * (words - 3))})
        return part.model_copy(update={"scenes": [shot] * task["scenes_in_this_part"]}).model_dump_json()

    monkeypatch.setattr(explainers, "request_structured", local)
    [made] = explainers.create(studio, explainers.Brief(idea="Explain how a door switches a lamp", seconds=seconds),
                               progress=shares.append)
    _, story, _, _ = explainers.load_project(studio / "projects" / made["id"])
    assert len(sizes) == 3 and len(story.scenes) == scenes
    assert len({scene.id for scene in story.scenes}) == scenes
    assert [story.scenes[0].chapter, story.scenes[-1].chapter] == ["Chapter A", "Chapter C"]
    assert [task.get("write_part") for task in tasks] == [None, "1 of 3", "2 of 3", "3 of 3"]
    assert shares == [.25, .5, .75, 1]


def test_only_the_line_that_breaks_a_rule_is_rewritten(studio, monkeypatch):  # noqa: F811
    asked = []

    def local(provider, messages, schema, **kwargs):
        asked.append(schema)
        if schema is explainers.Narration:
            task = json.loads(messages[1]["content"])
            return json.dumps({**task["rewrite"], "setup": "Follow the signal through the wire."})
        plan = film()
        plan.scenes[1] = plan.scenes[1].model_copy(update={"setup": "Seven signals travel through the wire."})
        return plan.model_dump_json()

    monkeypatch.setattr(explainers, "request_structured", local)
    [made] = explainers.create(studio, explainers.Brief(idea="Explain how a door switches a lamp", seconds=18))
    _, story, _, _ = explainers.load_project(studio / "projects" / made["id"])
    assert asked == [explainers.Film, explainers.Narration]
    assert story.scenes[1].segments[0].text == "Follow the signal through the wire."


def test_a_stubborn_sentence_is_dropped_and_model_names_are_kept(studio, monkeypatch):  # noqa: F811
    def local(provider, messages, schema, **kwargs):
        if schema is explainers.Narration:
            return json.dumps(json.loads(messages[1]["content"])["rewrite"])  # never fixes anything
        plan = film()
        plan.scenes[1] = plan.scenes[1].model_copy(update={
            "setup": "T5 and GPT-4 read the signal.",
            "explanation": "The signal reaches the lamp. It travels in 40 steps."})
        return plan.model_dump_json()

    monkeypatch.setattr(explainers, "request_structured", local)
    [made] = explainers.create(studio, explainers.Brief(idea="Explain how a door switches a lamp", seconds=18))
    _, story, _, _ = explainers.load_project(studio / "projects" / made["id"])
    assert [segment.text for segment in story.scenes[1].segments] == [
        "T5 and GPT-4 read the signal.", "The signal reaches the lamp."]


def test_time_left_covers_each_step_and_the_queue(tmp_path):
    queue = JobQueue(tmp_path / "studio.db")
    brief = {"idea": "Explain a lamp", "seconds": 90}
    first = queue.enqueue("film_a_1", ["youtube"], brief, kind="explainer_create")
    second = queue.enqueue("film_b_1", ["youtube"], brief, kind="explainer_create")
    assert queue.claim()["id"] == first

    waiting = eta.estimates(tmp_path, queue)
    assert [step["name"] for step in waiting[first]["steps"]] == ["Script", "Narration", "Animation", "Export"]
    assert waiting[second]["starts_in"] == waiting[first]["remaining"] > 0

    queue.node_state(first, eta.PLAN, "running")
    queue.node_progress(first, eta.PLAN, .5)
    later = datetime.now(UTC) + timedelta(seconds=40)
    script = eta.estimates(tmp_path, queue, now=later)[first]["steps"][0]
    assert script["state"] == "running" and 35 <= script["remaining"] <= 45

    queue.node_state(first, eta.PLAN, "completed")
    queue.node_state(first, "scene_audio:scene_01", "completed")
    narration = eta.estimates(tmp_path, queue)[first]["steps"][1]
    assert (narration["done"], narration["total"]) == (1, 10)

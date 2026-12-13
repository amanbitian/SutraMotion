import json

import pytest

from sutramotion.jobs import ordering
from sutramotion.jobs.queue import JobQueue


def _queue(tmp_path, count=4):
    queue = JobQueue(tmp_path / "studio.db")
    return queue, [queue.enqueue(f"film_{n}", ["youtube"], {"seconds": 30}, kind="explainer_create") for n in range(count)]


def _order(queue):
    return [job["id"] for job in queue.active()]


def test_move_to_top_and_bottom(tmp_path):
    queue, ids = _queue(tmp_path)
    ordering.move(queue, ids[2], "top")
    assert _order(queue) == [ids[2], ids[0], ids[1], ids[3]]
    ordering.move(queue, ids[2], "bottom")
    assert _order(queue) == [ids[0], ids[1], ids[3], ids[2]]


def test_move_up_and_down_stop_at_the_ends(tmp_path):
    queue, ids = _queue(tmp_path)
    ordering.move(queue, ids[2], "up")
    assert _order(queue) == [ids[0], ids[2], ids[1], ids[3]]
    ordering.move(queue, ids[3], "down")
    assert _order(queue) == [ids[0], ids[2], ids[1], ids[3]]
    ordering.move(queue, ids[0], "up")
    assert _order(queue)[0] == ids[0]


def test_priorities_are_distinct_after_a_move(tmp_path):
    queue, ids = _queue(tmp_path)
    ordering.move(queue, ids[3], "top")
    with queue.connect() as db:
        priorities = [row[0] for row in db.execute("SELECT priority FROM jobs WHERE state='queued' ORDER BY priority DESC")]
    assert priorities == [4, 3, 2, 1]


def test_only_a_waiting_job_can_move(tmp_path):
    queue, ids = _queue(tmp_path, 2)
    running = queue.claim()
    with pytest.raises(ValueError):
        ordering.move(queue, running["id"], "bottom")
    with pytest.raises(ValueError):
        ordering.move(queue, "missing", "top")
    with pytest.raises(ValueError):
        ordering.move(queue, ids[1], "sideways")


def test_the_worker_takes_jobs_in_the_shown_order(tmp_path):
    queue, ids = _queue(tmp_path)
    ordering.move(queue, ids[3], "top")
    ordering.move(queue, ids[0], "bottom")
    shown = [job["id"] for job in ordering.board(tmp_path, queue)["waiting"]]
    claimed = [queue.claim()["id"] for _ in ids]
    assert claimed == shown == [ids[3], ids[1], ids[2], ids[0]]


def test_board_titles_positions_and_recent(tmp_path):
    queue, ids = _queue(tmp_path, 3)
    project = tmp_path / "projects" / "film_1"
    project.mkdir(parents=True)
    (project / "explainer.json").write_text(json.dumps({"title": "How lamps work"}), encoding="utf-8")
    running = queue.claim()
    queue.finish(running["id"], "failed", "boom")
    board = ordering.board(tmp_path, queue)
    assert [job["position"] for job in board["waiting"]] == [1, 2]
    assert board["waiting"][0]["title"] == "How lamps work"
    assert board["waiting"][1]["title"] == "film_2"
    assert board["recent"][0]["error"] == "boom"
    assert board["running"] == []


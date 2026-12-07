from sutramotion.gpu import gateway
from sutramotion.jobs import worker
from sutramotion.jobs.queue import JobQueue
from sutramotion.services import dashboard


def reply(prompt, completion):
    return {"usage": {"prompt_tokens": prompt, "completion_tokens": completion}}


def test_tokens_are_added_up_for_the_video_that_asked(monkeypatch):
    answers = iter([reply(100, 20), reply(50, 5), reply(7, 3)])
    monkeypatch.setattr(gateway, "_confirm_gateway", lambda role: None)
    monkeypatch.setattr(gateway, "_request", lambda *args, **kwargs: next(answers))
    with gateway.counting("film_a_1"):
        gateway.completion({}, timeout=1, role="writer")
        gateway.completion({}, timeout=1, role="writer")
    gateway.completion({}, timeout=1, role="writer")  # not for any video
    assert gateway.tokens() == {"film_a_1": {"requests": 2, "input": 150, "output": 25}}


def test_the_dashboard_joins_runs_and_model_requests(tmp_path):
    queue = JobQueue(tmp_path / "studio.db")
    job = queue.enqueue("film_c_1", ["youtube"], {"idea": "Explain a lamp", "seconds": 60}, kind="explainer_create")
    queue.claim()
    queue.node_state(job, "Plan narration and scenes", "running")
    queue.node_state(job, "Plan narration and scenes", "completed")
    queue.finish(job, "failed", "the model stopped")
    with gateway.counting("film_c_1", "AI edit"):
        gateway._count(reply(30, 12), model="local-model", seconds=2.4)

    report = dashboard.report(tmp_path, queue)
    [video] = report["videos"]
    assert (video["title"], video["state"], video["error"]) == ("Explain a lamp", "failed", "the model stopped")
    assert (video["input"], video["output"], video["model_seconds"], video["models"]) == (30, 12, 2, ["local-model"])
    assert [step["name"] for step in video["steps"]] == ["Script"]
    assert video["request_log"][0]["task"] == "AI edit" and video["jobs"][0]["what"] == "Made the video"
    assert report["totals"]["videos"] == 1 and report["totals"]["input"] == 30


def test_a_queued_job_charges_its_own_video(tmp_path):
    queue = JobQueue(tmp_path / "studio.db")
    queue.enqueue("episode_b", ["youtube"])
    done = []

    def handle(job):
        gateway._count(reply(11, 4))
        gateway._count({"choices": []})  # a server that reports no usage
        done.append(job)

    worker.run_loop(queue, handle, stop=lambda: bool(done))
    assert gateway.tokens() == {"episode_b": {"requests": 1, "input": 11, "output": 4}}

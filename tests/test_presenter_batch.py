import pytest

from sutramotion.jobs.queue import JobQueue
from sutramotion.services.presenter_batch import enqueue, prepare


def test_batch_personalizes_script_and_queues_all_rows(tmp_path):
    briefs = prepare("Hello {{name}}", "Welcome {{name}} to {{company}}.",
                     'name,company\nAsha,Acme\n"Lee, J",North\n', "youtube")
    assert [brief.idea for brief in briefs] == ["Hello Asha", "Hello Lee, J"]
    assert briefs[0].script == "Welcome Asha to Acme."
    queue = JobQueue(tmp_path / "jobs.db")
    items = enqueue(queue, briefs)
    assert len(items) == 2
    assert all(queue.get(item["job_id"])["state"] == "queued" for item in items)


@pytest.mark.parametrize("csv_text", ["name\nAsha\n", "name,company\nAsha\n", "name,company\nAsha,\n"])
def test_batch_rejects_missing_values_before_queuing(csv_text):
    with pytest.raises(ValueError):
        prepare("Hello {{name}}", "Welcome to {{company}}", csv_text, "youtube")


def test_batch_queue_rolls_back_if_any_enqueue_fails(tmp_path, monkeypatch):
    briefs = prepare("Hello {{name}}", "Welcome {{name}} to the show.", "name\nAsha\nLee\n", "youtube")
    queue = JobQueue(tmp_path / "jobs.db")
    original = queue.enqueue
    calls = 0

    def fail_second(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("disk error")
        return original(*args, **kwargs)

    monkeypatch.setattr(queue, "enqueue", fail_second)
    with pytest.raises(RuntimeError):
        enqueue(queue, briefs)
    with queue.connect() as db:
        assert db.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0

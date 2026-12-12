from __future__ import annotations
import time
from contextlib import ExitStack, contextmanager
from typing import Callable
from sutramotion.engine.locking import file_lock
from sutramotion.gpu.gateway import counting
from sutramotion.gpu.handover import keep
from sutramotion.jobs.queue import JobQueue
from sutramotion.jobs.cancellation import JobCancelled, cancellable, checkpoint


class JobRejected(Exception):
    """The job exhausted its attempts to meet an acceptance gate."""


@contextmanager
def stage(queue: JobQueue, job_id: str, name: str):
    queue.node_state(job_id, name, "running")
    try:
        checkpoint()
        yield
        checkpoint()
    except JobCancelled:
        queue.node_state(job_id, name, "cancelled")
        raise
    except Exception:
        queue.node_state(job_id, name, "failed")
        raise
    else:
        queue.node_state(job_id, name, "completed")


def worker_running(queue: JobQueue) -> bool:
    """True while a worker holds the queue's lock; a queued job cannot start without one."""
    lock_path = queue.db_path.with_suffix(queue.db_path.suffix + ".worker.lock")
    try:
        with file_lock(lock_path, blocking=False):
            return False
    except BlockingIOError:
        return True
    except OSError:
        return True  # Cannot tell; do not show a false alarm.


def run_loop(queue: JobQueue, handle: Callable[[dict], None], *, poll_seconds: float = 1.0,
             stop: Callable[[], bool] | None = None, tick: Callable[[], None] | None = None) -> None:
    """CPU worker loop. GPU scheduling is deliberately not imported or started here."""
    lock_path = queue.db_path.with_suffix(queue.db_path.suffix + ".worker.lock")
    with ExitStack() as locks:
        try:
            locks.enter_context(file_lock(lock_path, blocking=False))
        except BlockingIOError as exc:
            raise RuntimeError("a worker is already running for this queue") from exc
        queue.recover_interrupted()
        while not (stop and stop()):
            if tick:
                tick()
            job=queue.claim()
            if job is None:
                time.sleep(poll_seconds);continue
            try:
                # keep(): a GPU lane borrowed for voice or face models is given back once, when the job ends.
                with cancellable(lambda: queue.is_cancelled(job["id"])), counting(job["project_id"]), keep():
                    checkpoint()
                    handle(job)
                    checkpoint()
                queue.finish(job["id"],"completed")
            except JobCancelled:
                queue.finish(job["id"],"cancelled")
            except JobRejected as exc:
                queue.finish(job["id"],"quarantined",str(exc)[-2000:])
            except Exception as exc:queue.finish(job["id"],"failed",str(exc)[-2000:])

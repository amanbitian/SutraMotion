from __future__ import annotations
import time
from contextlib import ExitStack
from typing import Callable
from sutramotion.engine.locking import file_lock
from sutramotion.jobs.queue import JobQueue
from sutramotion.jobs.cancellation import JobCancelled, cancellable, checkpoint


def run_loop(queue: JobQueue, handle: Callable[[dict], None], *, poll_seconds: float = 1.0, stop: Callable[[], bool] | None = None) -> None:
    """CPU worker loop. GPU scheduling is deliberately not imported or started here."""
    lock_path = queue.db_path.with_suffix(queue.db_path.suffix + ".worker.lock")
    with ExitStack() as locks:
        try:
            locks.enter_context(file_lock(lock_path, blocking=False))
        except BlockingIOError as exc:
            raise RuntimeError("a worker is already running for this queue") from exc
        queue.recover_interrupted()
        while not (stop and stop()):
            job=queue.claim()
            if job is None:
                time.sleep(poll_seconds);continue
            try:
                with cancellable(lambda: queue.is_cancelled(job["id"])):
                    checkpoint()
                    handle(job)
                    checkpoint()
                queue.finish(job["id"],"completed")
            except JobCancelled:
                queue.finish(job["id"],"cancelled")
            except Exception as exc:queue.finish(job["id"],"failed",str(exc)[-2000:])

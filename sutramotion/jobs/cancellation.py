from __future__ import annotations

import os
import signal
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

_requested: ContextVar[Callable[[], bool] | None] = ContextVar("job_cancel_requested", default=None)


class JobCancelled(Exception):
    pass


@contextmanager
def cancellable(callback: Callable[[], bool]) -> Iterator[None]:
    previous = _requested.get()
    token = _requested.set(lambda: bool(previous and previous()) or callback())
    try:
        yield
    finally:
        _requested.reset(token)


def checkpoint() -> None:
    callback = _requested.get()
    if callback is not None and callback():
        raise JobCancelled("job cancelled")


def run_process(args: list[str], *, cwd=None, env=None, timeout: float | None = None, on_start=None, on_poll=None,
                pass_fds: tuple[int, ...] = ()):
    checkpoint()
    deadline = monotonic() + timeout if timeout is not None else None
    windows = os.name == "nt"
    if windows and pass_fds:
        raise ValueError("GPU process leases require the Linux scheduler")
    launch = {} if windows else {"start_new_session": True, "pass_fds": pass_fds}
    with subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          # Model tools print UTF-8 (progress bars, names); Windows would read it as cp1252
                          # and the reader thread would crash, losing the output.
                          stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                          **launch) as process:
        try:
            if on_start:
                on_start(process.pid)
            while True:
                checkpoint()
                if on_poll:
                    on_poll()
                time_left = deadline - monotonic() if deadline is not None else float("inf")
                if time_left <= 0:
                    raise subprocess.TimeoutExpired(args, timeout)
                try:
                    stdout, stderr = process.communicate(timeout=min(0.5, time_left))
                except subprocess.TimeoutExpired:
                    continue
                checkpoint()
                return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)
        except BaseException:
            if windows:
                if process.poll() is None:
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
                    process.kill()
                process.communicate()
                raise
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.communicate()
            raise

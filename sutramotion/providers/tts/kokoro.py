from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryFile
from threading import Lock, Thread
from time import monotonic

from sutramotion.engine.runtime import env_python
from sutramotion.jobs.cancellation import checkpoint, run_process
from sutramotion.media.ffmpeg import run_ffmpeg

ROOT = Path(__file__).resolve().parents[3]
MODEL = Path(os.environ.get(
    "SUTRAMOTION_KOKORO_MODEL_DIR",
    str(Path(os.environ.get("SUTRAMOTION_MODEL_ROOT", "/media/pratap/Models/SutraMotion")) / "kokoro-82m"),
))
LINE_TIMEOUT = 180
START_TIMEOUT = 600  # The first start after a reboot, above all from WSL, can take several minutes.


class _Worker:
    """A loaded Kokoro process that speaks one line per request."""

    def __init__(self, command: list[str], env: dict[str, str]) -> None:
        self.errors = TemporaryFile()
        self.process = subprocess.Popen([*command, "--serve"], cwd=ROOT, env=env, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=self.errors, text=True, encoding="utf-8")
        self.replies: Queue[str] = Queue()
        self.timeout = START_TIMEOUT
        Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self.process.stdout:
            self.replies.put(line)
        self.replies.put("")

    def speak(self, text: str, output: str) -> None:
        deadline = monotonic() + self.timeout
        try:
            self.process.stdin.write(json.dumps({"text": text, "output": output}) + "\n")
            self.process.stdin.flush()
        except OSError:
            pass  # The reader reports the exit, with the worker's own error output.
        while True:
            checkpoint()
            try:
                line = self.replies.get(timeout=.5)
                break
            except Empty:
                if monotonic() > deadline:
                    raise RuntimeError("Kokoro CPU worker timed out") from None
        if not line:
            end = self.errors.seek(0, 2)
            self.errors.seek(max(0, end - 2000))
            raise RuntimeError(f"Kokoro CPU worker failed: {self.errors.read().decode('utf-8', 'replace')}")
        reply = json.loads(line)
        self.timeout = LINE_TIMEOUT
        if not reply["ok"]:
            raise RuntimeError(f"Kokoro CPU worker failed: {reply['error']}")

    def close(self) -> None:
        try:
            self.process.stdin.close()
            self.process.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            self.process.kill()
            self.process.wait()
        self.errors.close()


_workers: ContextVar[tuple[dict[tuple[str, ...], _Worker], Lock] | None] = ContextVar("kokoro_workers", default=None)


@contextmanager
def narration_session() -> Iterator[None]:
    """Load each voice once for all the lines spoken inside this block.

    Starting Kokoro costs far more than speaking a line, above all from WSL, so a build keeps it running.
    """
    workers: dict[tuple[str, ...], _Worker] = {}
    token = _workers.set((workers, Lock()))
    try:
        yield
    finally:
        _workers.reset(token)
        for worker in workers.values():
            worker.close()


def _command(voice: str) -> tuple[list[str], Callable[[Path], str]]:
    """Return the worker command up to the voice, and how to name a file for that worker."""
    python = Path(os.environ.get("SUTRAMOTION_KOKORO_PYTHON", str(env_python(ROOT / ".venv-tts-kokoro"))))
    distro = os.environ.get("SUTRAMOTION_KOKORO_WSL_DISTRO") if os.name == "nt" else None
    if (not distro and not python.is_file()) or not (MODEL / "kokoro-v1_0.pth").is_file():
        raise RuntimeError("Kokoro CPU environment or local model is missing")
    modules = ["-m", "sutramotion.providers.tts.kokoro_worker"]
    if not distro:
        return [str(python), *modules, str(MODEL), voice], str
    wsl = ["wsl.exe", "--distribution", distro]

    def mounted(path: Path) -> str:
        converted = run_process([*wsl, "--exec", "wslpath", "-a", str(path.resolve())], timeout=15)
        if converted.returncode or not converted.stdout.strip():
            raise RuntimeError("Kokoro could not resolve a path in WSL")
        return converted.stdout.strip()

    linux_python = os.environ.get("SUTRAMOTION_KOKORO_WSL_PYTHON", ".venv-tts-kokoro/bin/python")
    return [*wsl, "--cd", mounted(ROOT), "--exec", "env", "HF_HUB_OFFLINE=1", "OMP_NUM_THREADS=2",
            "MKL_NUM_THREADS=2", linux_python, *modules, mounted(MODEL), voice], mounted


def synthesize(text: str, out_wav: Path, voice: str = "am_michael") -> None:
    command, name = _command(voice)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    raw = out_wav.with_suffix(".kokoro.wav")
    timing = Path(str(raw) + ".words.json")
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "OMP_NUM_THREADS": "2", "MKL_NUM_THREADS": "2"}
    try:
        if session := _workers.get():
            workers, lock = session
            key = tuple(command)
            with lock:
                if key not in workers:
                    workers[key] = _Worker(command, env)
                try:
                    workers[key].speak(text, name(raw))
                except BaseException:
                    workers.pop(key).close()  # A cancelled or failed worker may still owe a reply.
                    raise
        else:
            result = run_process([*command, name(raw), text], cwd=ROOT, env=env, timeout=START_TIMEOUT)
            if result.returncode:
                raise RuntimeError(f"Kokoro CPU worker failed: {result.stderr[-2000:]}")
        run_ffmpeg(["-i", str(raw), "-ac", "1", "-ar", "48000", "-c:a", "pcm_f32le", str(out_wav)])
        if timing.is_file():
            timing.replace(out_wav.with_suffix(".words.json"))
    finally:
        raw.unlink(missing_ok=True)
        timing.unlink(missing_ok=True)

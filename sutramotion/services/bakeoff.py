from __future__ import annotations

import json
import os
import random
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

import soundfile as sf

from sutramotion.engine.runtime import env_python
from sutramotion.jobs.cancellation import run_process
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.providers.tts import espeak, kokoro, qwen

SENTENCES = (
    "SutraMotion brings stories to life.",
    "SutraMotion explains tokenisation and SwiGLU.",
)


def bakeoff(root: Path, providers: list[str], *, project: Path | None = None) -> Path:
    known = {"kokoro", "espeak", "qwen3tts", "chatterbox", "recorded"}
    if len(set(providers)) < 2 or len(providers) != len(set(providers)) or set(providers) - known:
        raise ValueError("choose at least two distinct supported narration providers")
    parent = root / "data" / "bakeoff"
    parent.mkdir(parents=True, exist_ok=True)
    destination = parent / uuid4().hex[:12]
    order = providers.copy()
    random.SystemRandom().shuffle(order)
    with TemporaryDirectory(prefix=".bakeoff-", dir=parent) as directory:
        stage = Path(directory) / "samples"
        stage.mkdir()
        labels = {}
        for index, provider in enumerate(order):
            label = chr(ord("A") + index)
            elapsed, duration = 0.0, 0.0
            for n, text in enumerate(SENTENCES, 1):
                audio = stage / f"{label}-{n}.wav"
                started = monotonic()
                if provider in {"kokoro", "espeak"}:
                    (kokoro if provider == "kokoro" else espeak).synthesize(text, audio)
                elif provider == "qwen3tts":
                    if project is None:
                        raise ValueError("Qwen3-TTS bake-off needs --project and an authorized reference")
                    qwen.synthesize(project, text, audio, {})
                elif provider == "recorded":
                    if project is None:
                        raise ValueError("recorded bake-off needs --project")
                    run_ffmpeg(["-i", str(project / "recordings" / "bakeoff" / f"{n}.wav"),
                                "-ac", "1", "-ar", "48000", str(audio)])
                else:
                    model = Path(os.environ.get("SUTRAMOTION_MODEL_ROOT", qwen.MODEL_ROOT)) / "chatterbox"
                    interpreter = env_python(root / ".venv-tts-chatterbox")
                    if not interpreter.is_file() or not (model / "t3_cfg.safetensors").is_file():
                        raise RuntimeError("Chatterbox environment or local weights are missing")
                    result = run_process(
                        [str(interpreter), "-m", "sutramotion.providers.tts.chatterbox_worker", str(model),
                         str(audio), text], cwd=root, timeout=360,
                        env={**os.environ, "HF_HUB_OFFLINE": "1", "OMP_NUM_THREADS": "2"},
                    )
                    if result.returncode != 0:
                        raise RuntimeError("Chatterbox failed to generate its built-in voice")
                elapsed += monotonic() - started
                duration += sf.info(audio).duration
            labels[label] = {"provider": provider, "real_time_factor": round(elapsed / duration, 3)}
        # Keep labels and timings apart from the files used during the blind listen.
        (stage / "reveal.json").write_text(json.dumps(labels, indent=2), encoding="utf-8")
        (stage / "scores.json").write_text(json.dumps({label: {
            "naturalness": None, "resemblance": None, "pronunciation": None, "stability": None,
        } for label in labels}, indent=2), encoding="utf-8")
        stage.rename(destination)
    return destination

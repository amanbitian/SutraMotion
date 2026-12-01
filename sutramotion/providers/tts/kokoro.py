from __future__ import annotations

import os
from pathlib import Path

from sutramotion.engine.runtime import env_python
from sutramotion.jobs.cancellation import run_process
from sutramotion.media.ffmpeg import run_ffmpeg

ROOT = Path(__file__).resolve().parents[3]
MODEL = Path(os.environ.get("SUTRAMOTION_MODEL_ROOT", "/media/pratap/Models/SutraMotion")) / "kokoro-82m"


def synthesize(text: str, out_wav: Path, voice: str = "am_michael") -> None:
    python = env_python(ROOT / ".venv-tts-kokoro")
    if not python.is_file() or not (MODEL / "kokoro-v1_0.pth").is_file():
        raise RuntimeError("Kokoro CPU environment or local model is missing")
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    raw = out_wav.with_suffix(".kokoro.wav")
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "OMP_NUM_THREADS": "2", "MKL_NUM_THREADS": "2"}
    result = run_process(
        [str(python), "-m", "sutramotion.providers.tts.kokoro_worker", str(MODEL), voice, str(raw), text],
        cwd=ROOT, env=env, timeout=180,
    )
    if result.returncode:
        raise RuntimeError(f"Kokoro CPU worker failed: {result.stderr[-2000:]}")
    try:
        run_ffmpeg(["-i", str(raw), "-ac", "1", "-ar", "48000", "-c:a", "pcm_f32le", str(out_wav)])
    finally:
        raw.unlink(missing_ok=True)

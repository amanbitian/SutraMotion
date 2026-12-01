from __future__ import annotations

import os
from pathlib import Path

from sutramotion.engine.runtime import env_python
from sutramotion.jobs.cancellation import run_process
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.util.paths import private_path, rooted_path

ROOT = Path(__file__).resolve().parents[3]
MODEL_ROOT = Path("/media/pratap/Models/SutraMotion")
VERSIONS = {"0.6b": "qwen3-tts-0.6b-base", "1.7b": "qwen3-tts-1.7b-base"}


def synthesize(project: Path, text: str, output: Path, provider: dict) -> None:
    voice = provider.get("voice") or "presenter_v1"
    if not voice.replace("_", "").replace("-", "").isalnum():
        raise ValueError("invalid voice reference name")
    reference = private_path(project.parent.parent, f"voices/{voice}")
    reference_audio, transcript, consent = (
        rooted_path(reference, name) for name in ("ref.wav", "ref.txt", "consent.md")
    )
    if any(not path.is_file() or not path.stat().st_size for path in (reference_audio, transcript, consent)):
        raise ValueError("Qwen3-TTS requires an authorized voice reference, exact transcript, and consent file")
    version = (provider.get("model") or "0.6b").lower()
    if version not in VERSIONS:
        raise ValueError("Qwen3-TTS model must be 0.6b or 1.7b")
    model = Path(os.environ.get("SUTRAMOTION_MODEL_ROOT", MODEL_ROOT)) / VERSIONS[version]
    interpreter = env_python(ROOT / ".venv-tts-qwen")
    if not interpreter.is_file() or not (model / "model.safetensors").is_file():
        raise RuntimeError("Qwen3-TTS environment or local weights are missing")
    raw = output.with_suffix(".qwen.wav")
    environment = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
                   "OMP_NUM_THREADS": "2", "MKL_NUM_THREADS": "2"}
    try:
        argv = [str(interpreter), "-m", "sutramotion.providers.tts.qwen_worker", str(model),
                str(reference_audio), str(transcript), str(raw), text]
        if provider.get("gpu_role") == "tts":
            from sutramotion.gpu.service import scheduler

            result, _ = scheduler(ROOT).run("tts", argv, env=environment, cwd=ROOT, timeout=900)
        else:
            result = run_process(argv, cwd=ROOT, env={**environment, "SUTRAMOTION_DEVICE": "cpu"}, timeout=900)
        if result.returncode:
            raise RuntimeError("Qwen3-TTS worker failed to synthesize the approved voice")
        run_ffmpeg(["-i", str(raw), "-ac", "1", "-ar", "48000", "-c:a", "pcm_f32le", str(output)])
    finally:
        raw.unlink(missing_ok=True)

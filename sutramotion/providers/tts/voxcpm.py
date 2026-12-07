"""Run a versioned clone voice under the GPU scheduler."""
from __future__ import annotations

import json
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path

from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.providers.presenter.settings import engine_path, offline_environment
from sutramotion.services.presenter_profiles import clone_database, voice_reference

ROOT = Path(__file__).resolve().parents[3]


def synthesize(project: Path, text: str, output: Path, provider: dict, *, db_path: Path | None = None,
               expected_version: str | None = None, checkpoint_file: Path | None = None) -> None:
    profile = provider.get("voice")
    if not profile:
        raise ValueError("Choose a VoxCPM2 voice profile")
    reference = voice_reference(clone_database(), profile)
    if expected_version and expected_version != reference["version_id"]:
        raise ValueError("The voice profile changed during generation")
    # Consent is attached to the exact active version, so changing the source
    # reference cannot silently reuse an earlier authorization.
    from sutramotion.api.app import DB
    with closing(sqlite3.connect(db_path or DB)) as db:
        consent = db.execute("SELECT 1 FROM presenter_consents WHERE profile_id=? AND version_id=?",
                             (profile, reference["version_id"])).fetchone()
    if not consent:
        raise ValueError("Record consent for the active voice profile version in Presenter Studio")
    python = engine_path("voxcpm", "python", "SUTRAMOTION_VOXCPM_PYTHON")
    model = engine_path("voxcpm", "model", "SUTRAMOTION_VOXCPM_MODEL")
    if not python.is_file() or not all((model / item).is_file() for item in ("config.json", "model.safetensors", "audiovae.pth")):
        raise RuntimeError("Set SUTRAMOTION_VOXCPM_PYTHON and SUTRAMOTION_VOXCPM_MODEL to the existing environment and weights")
    settings = reference["settings"]
    start, end = float(settings.get("start", 0)), float(settings.get("end", 0))
    speed = float(settings.get("speed", 1))
    if start < 0 or end <= start or not 0.5 <= speed <= 2:
        raise ValueError("Invalid reference trim or voice speed")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="voxcpm-", dir=output.parent) as folder:
        work = Path(folder)
        sample, raw = work / "reference.wav", work / "speech.wav"
        run_ffmpeg(["-ss", str(start), "-t", str(end - start), "-i", str(reference["reference"]),
                    "-ac", "1", "-ar", "16000", str(sample)])
        spec = {"model": str(model.resolve()), "reference": str(sample), "settings": settings,
                "text": text, "output": str(raw)}
        checkpoint = checkpoint_file or reference["checkpoint"]
        if checkpoint:
            adapter = work / "adapter"
            adapter.mkdir()
            with zipfile.ZipFile(checkpoint) as archive:
                for name in ("lora_config.json", "lora_weights.safetensors"):
                    info = archive.getinfo(name)
                    if info.file_size > 2_000_000_000:
                        raise ValueError("Voice adapter is too large")
                    with archive.open(info) as source, (adapter / name).open("wb") as target:
                        import shutil
                        shutil.copyfileobj(source, target)
            spec["checkpoint"] = str(adapter)
        request = work / "request.json"
        request.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        from sutramotion.gpu.presenter_runtime import run

        result = run(ROOT, "tts", [str(python), "-m", "sutramotion.providers.tts.voxcpm_worker", str(request)],
                     cwd=ROOT, env=offline_environment(work), timeout=900)
        if result.returncode or not raw.is_file():
            raise RuntimeError("VoxCPM2 synthesis failed or no GPU lane was granted: " + result.stderr[-1500:])
        run_ffmpeg(["-i", str(raw), "-af", f"atempo={speed}", "-ac", "1", "-ar", "48000",
                    "-c:a", "pcm_f32le", str(output)])

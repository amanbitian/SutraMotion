"""MuseTalk 1.5 lip-sync using an existing presenter take and local model files."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

import soundfile as sf

from sutramotion.media.ffmpeg import _binary, run_ffmpeg
from sutramotion.providers.presenter.settings import engine_path, offline_environment
from sutramotion.services.presenter_profiles import clone_database, presenter_reference

ROOT = Path(__file__).resolve().parents[3]


def render(profile_id: str | None, audio: Path, output: Path, *, photo: Path | None = None,
           expected_version: str | None = None, recording: Path | None = None,
           source_span: tuple[float, float] | None = None) -> None:
    python = engine_path("musetalk", "python", "SUTRAMOTION_MUSETALK_PYTHON")
    repo = engine_path("musetalk", "repo", "SUTRAMOTION_MUSETALK_REPO")
    required = ("scripts/inference.py", "models/musetalkV15/unet.pth", "models/whisper/config.json",
                "models/sd-vae/config.json", "models/face-parse-bisent/79999_iter.pth", "models/face_landmarker.task")
    if not python.is_file() or not all((repo / name).is_file() for name in required):
        raise RuntimeError("Set SUTRAMOTION_MUSETALK_PYTHON and SUTRAMOTION_MUSETALK_REPO to the local environment and repository")
    ffmpeg = Path(_binary("ffmpeg")).resolve()
    reference = presenter_reference(clone_database(), profile_id) if profile_id else None
    if expected_version and (not reference or expected_version != reference["version_id"]):
        raise ValueError("The presenter profile changed during generation")
    if not reference and photo is None and recording is None:
        raise ValueError("Choose a presenter profile, recording or photo")
    info = sf.info(audio)
    duration = info.frames / info.samplerate
    if not 0 < duration <= 180:
        raise ValueError("Presenter audio must be between zero and 180 seconds")
    settings = reference["settings"] if reference else {}
    if source_span is not None:
        settings = {**settings, "start": source_span[0], "end": source_span[1]}
    start, end, zoom = float(settings.get("start", 0)), float(settings.get("end", 1)), float(settings.get("zoom", 1))
    x, y = float(settings.get("x", 0)), float(settings.get("y", 0))
    if start < 0 or end <= start or not 1 <= zoom <= 2.5 or not -100 <= x <= 100 or not -100 <= y <= 100:
        raise ValueError("Presenter trim and framing are invalid")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="muse-", dir=output.parent) as folder:
        work = Path(folder).resolve()
        models = (repo / "models").resolve()
        if os.name == "nt":
            from _winapi import CreateJunction
            CreateJunction(str(models), str(work / "models"))
        else:
            (work / "models").symlink_to(models, target_is_directory=True)
        launcher = work / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        if os.name == "nt":
            shutil.copy2(ffmpeg, launcher)
        else:
            launcher.symlink_to(ffmpeg)
        cropped, video, conditioning = work / "take.mp4", work / "presenter.mp4", work / "speech.wav"
        crop = (f"crop=trunc(iw/{zoom}/2)*2:trunc(ih/{zoom}/2)*2:"
                f"(iw-ow)*{x / 200 + .5}:(ih-oh)*{y / 200 + .5},scale='min(960,iw*{zoom})':-2,fps=25,setsar=1")
        video_source = recording or (reference["video"] if reference else None)
        inputs = ["-loop", "1", "-i", str(photo)] if photo else ["-ss", str(start), "-i", str(video_source)]
        run_ffmpeg([*inputs, "-t", str(end-start), "-an", "-vf", crop, "-pix_fmt", "yuv420p", "-c:v",
                    "libx264", str(cropped)], timeout=180)
        run_ffmpeg(["-stream_loop", "-1", "-i", str(cropped), "-t", str(duration + .08), "-an", "-c:v", "copy", str(video)])
        run_ffmpeg(["-i", str(audio), "-ac", "1", "-ar", "16000", str(conditioning)])
        (work / "request.json").write_text(json.dumps({"studio": {"video_path": "presenter.mp4", "audio_path": "speech.wav"}}), encoding="utf-8")
        config = "models/musetalkV15/musetalk.json" if (repo / "models/musetalkV15/musetalk.json").is_file() else "models/musetalkV15/config.json"
        command = [str(python), str(Path(__file__).with_name("muse_entry.py")), "--version", "v15",
                   "--inference_config", "request.json", "--result_dir", "results", "--fps", "25", "--batch_size", "4",
                   "--unet_config", config, "--output_vid_name", "studio.mp4", "--saved_coord", "--gpu_id", "0", "--use_float16"]
        from sutramotion.gpu.presenter_runtime import run

        env = {**offline_environment(work), "PATH": str(work) + os.pathsep + os.environ.get("PATH", ""),
               "PYTHONPATH": str(repo.resolve()) + os.pathsep + os.environ.get("PYTHONPATH", "")}
        result = run(ROOT, "lipsync", command, cwd=work, env=env, timeout=1800)
        produced = work / "results/v15/studio.mp4"
        if result.returncode or not produced.is_file():
            raise RuntimeError("MuseTalk failed or no GPU lane was granted: " + result.stderr[-1500:])
        run_ffmpeg(["-i", str(produced), "-i", str(audio), "-map", "0:v:0", "-map", "1:a:0",
                    "-vf", "fps=30", "-c:v", "libx264", "-c:a", "aac", "-shortest",
                    "-metadata", "comment=AI-generated presenter video", str(output)], timeout=180)

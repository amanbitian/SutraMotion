"""Local ASR and strict conversion of observed timestamps to timeline cues."""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

from sutramotion.engine.runtime import env_python
from sutramotion.jobs.cancellation import run_process
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services import footage
from sutramotion.services.ai_editor.media import safe_input


def configured(root: Path, provider: str) -> bool:
    if provider == "whisper.cpp":
        binary = shutil.which(os.environ.get("SUTRAMOTION_EDITOR_WHISPER_CPP", "whisper-cli"))
        model = os.environ.get("SUTRAMOTION_EDITOR_WHISPER_CPP_MODEL")
        return bool(binary and model and Path(model).is_file())
    interpreter = Path(os.environ.get("SUTRAMOTION_WHISPER_PYTHON", env_python(root / ".venv-align")))
    model_root = Path(os.environ.get("SUTRAMOTION_MODEL_ROOT", footage.MODELS))
    return interpreter.is_file() and (model_root / "faster-whisper-small" / "model.bin").is_file()


def validate_cues(segments: list[dict], duration_ms: int) -> list[dict]:
    cues, last = [], 0
    for segment in segments:
        start, end = segment["start_ms"], segment["end_ms"]
        text = segment["text"].strip()
        if not text:
            continue
        if type(start) is not int or type(end) is not int or start < last or end <= start or end > duration_ms:
            raise ValueError("ASR returned invalid or overlapping segment timestamps")
        words, previous = [], start
        for word in segment.get("words", []):
            begin, finish = word["start_ms"], word["end_ms"]
            if type(begin) is not int or type(finish) is not int or not (previous <= begin < finish <= end):
                words = []
                break
            words.append(word)
            previous = finish
        cues.append({"id": f"transcript-{len(cues) + 1}", "start_ms": start, "end_ms": end, "text": text,
                     "words": words, "timing": "provider-words" if words else "segment-only"})
        last = end
    return cues


def transcribe(root: Path, folder: Path, source: Path, asset: dict, provider: str, language: str, translate: bool) -> dict:
    if not asset["has_audio"]:
        return {"provider": provider, "language": language, "cues": [], "reason": "Source has no audio stream"}
    if not re.fullmatch(r"auto|[a-z]{2,3}", language):
        raise ValueError("Select auto or a two-to-three-letter speech language code")
    if not configured(root, provider):
        raise ValueError(f"The local {provider} executable or model is missing. Check editor doctor and provider setup.")
    if translate and provider != "whisper.cpp":
        raise ValueError("English translation requires a multilingual whisper.cpp checkpoint")
    duration = asset["duration_ms"]
    if duration > 30 * 60 * 1000:
        raise ValueError("ASR job exceeds 30 minutes. Work from a shorter local excerpt.")
    audio = folder / "source.wav"
    run_ffmpeg(["-v", "error", *safe_input(source), "-i", str(source), "-map", "0:a:0", "-vn",
                "-ac", "1", "-ar", "16000" if provider == "whisper.cpp" else "48000", "-c:a", "pcm_s16le", str(audio)],
               timeout=300)
    detected = None
    if provider == "whisper.cpp":
        binary = shutil.which(os.environ.get("SUTRAMOTION_EDITOR_WHISPER_CPP", "whisper-cli"))
        model = os.environ["SUTRAMOTION_EDITOR_WHISPER_CPP_MODEL"]
        prefix = folder / "transcript"
        assert binary is not None
        command = [binary, "-m", model, "-f", str(audio), "-l", language, "-ng", "-t", "3", "-ojf", "-of", str(prefix)]
        if translate:
            command.append("-tr")
        completed = run_process(command, timeout=600)
        if completed.returncode:
            raise ValueError("whisper.cpp failed to transcribe the local recording")
        doc = json.loads(prefix.with_suffix(".json").read_text(encoding="utf-8"))
        detected = doc.get("result", {}).get("language")
        segments = [{"start_ms": item["offsets"]["from"], "end_ms": item["offsets"]["to"], "text": item["text"]}
                    for item in doc["transcription"]]
    else:
        observed = footage.transcribe(root, folder, audio_path=audio, minimum=0, language=language)
        to_ms = lambda frame: round(frame * 1000 / 30)
        segments = [{"start_ms": to_ms(cue.start), "end_ms": to_ms(cue.end), "text": cue.text,
                     "words": [{"start_ms": to_ms(word.start), "end_ms": to_ms(word.end), "text": word.text}
                               for word in cue.words]} for cue in observed.values()]
    for segment in segments:
        if duration < segment["end_ms"] <= duration + 40:
            segment["end_ms"] = duration
    cues = validate_cues(segments, duration)
    return {"provider": provider, "language": language, "detected_language": detected, "cues": cues,
            "translation": "en" if translate else None, "reason": None if cues else "No timed speech was detected"}

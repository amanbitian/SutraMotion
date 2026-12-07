from __future__ import annotations

import json
import os
from pathlib import Path

import soundfile as sf
from pydantic import Field, TypeAdapter

from sutramotion.engine.runtime import env_python
from sutramotion.jobs.cancellation import run_process
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.models.base import Strict
from sutramotion.models.cuemap import SAMPLES_PER_FRAME, Word

MEDIA_LIMIT = 36 * 1024**2
OUT_LIMIT_SECONDS = 120
MODELS = Path("/media/pratap/Models/SutraMotion")


class TranscriptWord(Strict):
    text: str
    start: int = Field(ge=0)
    end: int = Field(gt=0)


class Clip(Strict):
    id: int = Field(ge=1)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    text: str = Field(min_length=1, max_length=1200)
    words: list[TranscriptWord] = Field(default_factory=list)


def read_transcript(path: Path) -> dict[int, Clip]:
    return {clip.id: clip for clip in TypeAdapter(list[Clip]).validate_json(path.read_bytes())}


def prepare_video(data: bytes, folder: Path, name: str, *, audio: bool = False) -> Path:
    if not data or len(data) > MEDIA_LIMIT:
        raise ValueError("Footage uploads must be at most 36 MB")
    source, video = folder / f"{name}-original", folder / f"{name}.mp4"
    source.write_bytes(data)
    base = ["-f", "mov", "-enable_drefs", "0", "-protocol_whitelist", "file", "-i", str(source)]
    try:
        run_ffmpeg([*base, "-map", "0:v:0", "-an", "-t", str(OUT_LIMIT_SECONDS),
                    "-vf", ("fps=30,scale=960:960:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                            "setsar=1,format=yuv420p"),
                    "-c:v", "libx264", "-preset", "veryfast", "-threads", "3", str(video)], timeout=80)
        if audio:
            run_ffmpeg([*base, "-map", "0:a:0", "-t", str(OUT_LIMIT_SECONDS),
                        "-af", "aresample=48000:async=1000:first_pts=0",
                        "-ac", "1", "-ar", "48000", str(folder / f"{name}.wav")], timeout=40)
    except RuntimeError as exc:
        raise ValueError("Provide a playable MP4/MOV. Your main recording must have speech audio.") from exc
    finally:
        source.unlink(missing_ok=True)
    return video


def transcribe(root: Path, folder: Path, *, audio_path: Path | None = None,
               language: str = "en", minimum: int = 2) -> dict[int, Clip]:
    interpreter = Path(os.environ.get("SUTRAMOTION_WHISPER_PYTHON", env_python(root / ".venv-align")))
    checkpoint = Path(os.environ.get("SUTRAMOTION_MODEL_ROOT", MODELS)) / "faster-whisper-small"
    if not interpreter.is_file() or not (checkpoint / "model.bin").is_file():
        raise RuntimeError("The local faster-whisper environment or speech model is missing")
    path = folder / "transcript.json"
    audio_path = audio_path or folder / "presenter.wav"
    result = run_process([str(interpreter), "-m", "sutramotion.services.whisper_transcribe",
                          str(checkpoint), str(audio_path), str(path), language],
                         cwd=root, env={**os.environ, "HF_HUB_OFFLINE": "1", "OMP_NUM_THREADS": "3"},
                         timeout=180)
    if result.returncode:
        raise RuntimeError("The local Whisper model could not transcribe the recording")
    transcript = read_transcript(path)
    total_frames = sf.info(audio_path).frames // SAMPLES_PER_FRAME
    bounded = [clip.model_copy(update={"end": min(clip.end, total_frames)}) for clip in transcript.values()
               if min(clip.end, total_frames) - clip.start >= 8]
    if len(bounded) < minimum:
        raise ValueError("No usable speech found" if minimum == 1 else "Use a recording with at least two distinct spoken beats")
    path.write_text(json.dumps([clip.model_dump() for clip in bounded], ensure_ascii=False), encoding="utf-8")
    return {clip.id: clip for clip in bounded}


def clip_audio(path: Path, clip: Clip):
    length = (clip.end - clip.start) * SAMPLES_PER_FRAME
    with sf.SoundFile(path) as recording:
        if recording.samplerate != 48000 or recording.channels != 1:
            raise ValueError("Expected normalized mono footage audio")
        recording.seek(clip.start * SAMPLES_PER_FRAME)
        samples = recording.read(length, dtype="float32")
    if len(samples) != length:
        raise ValueError("Source recording is shorter than its selected clip")
    return samples


def aligned_clip_words(clips: list[Clip], segments) -> list[Word]:
    words = []
    for clip, segment in zip(clips, segments):
        last = segment.start
        limit = segment.start + segment.frames
        tokens = clip.text.split()
        if len(clip.words) != len(tokens) or len(tokens) > segment.frames:
            return []
        for index, (token, word) in enumerate(zip(tokens, clip.words)):
            bound = limit - len(tokens) + index + 1
            start = max(last, min(bound - 1, segment.start + word.start - clip.start))
            end = max(start + 1, min(bound, segment.start + word.end - clip.start))
            words.append(Word(text=token, segment_id=segment.id, start=start, end=end))
            last = end
    return words

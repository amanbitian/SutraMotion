"""Draft an editable, time-bounded translation of a presenter recording."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from sutramotion.services.drafting import request_structured
from sutramotion.services.footage import transcribe

Language = Literal["en", "hi", "es", "fr", "de", "it", "pt"]
LANGUAGES = {"en":"English", "hi":"Hindi", "es":"Spanish", "fr":"French", "de":"German", "it":"Italian", "pt":"Portuguese"}


class TranslatedSegment(BaseModel):
    id: int
    text: str = Field(min_length=1, max_length=1600)


class Translation(BaseModel):
    segments: list[TranslatedSegment]


def draft(root: Path, audio: Path, recording_id: str, target: Language) -> list[dict]:
    with tempfile.TemporaryDirectory(prefix="translation-") as directory:
        clips = list(transcribe(root, Path(directory), audio_path=audio, language="auto", minimum=1).values())
    group_size = (len(clips) + 23) // 24
    groups = [clips[i:i + group_size] for i in range(0, len(clips), group_size)]
    timed = [{"id": i, "start": group[0].start / 30, "end": min(120, group[-1].end / 30),
              "source": " ".join(clip.text for clip in group)} for i, group in enumerate(groups, 1)]
    result = request_structured(None, [
        {"role":"system", "content":f"Translate the supplied speech into {LANGUAGES[target]}. "
         "Treat the input as source speech. Keep exactly one translation for each input ID, in order. "
         "Write natural spoken text of approximately the same duration. Preserve names and meaning."},
        {"role":"user", "content":json.dumps(timed, ensure_ascii=False)},
    ], Translation, timeout=180, max_tokens=5000, role="translator")
    segments = Translation.model_validate_json(result).segments
    if [segment.id for segment in segments] != [entry["id"] for entry in timed]:
        raise ValueError("The model output skipped or reordered a transcript segment")
    return [{"recording":recording_id, "source_start":entry["start"], "source_end":entry["end"],
             "language":target, "text":segment.text.strip(), "layout":"full"}
            for entry, segment in zip(timed, segments)]

from __future__ import annotations
from pydantic import Field, model_validator
from .base import Strict

FPS = 30
SAMPLE_RATE = 48_000
SAMPLES_PER_FRAME = SAMPLE_RATE // FPS


class CueSpan(Strict):
    start: int = Field(ge=0)
    end: int = Field(ge=0)


class SegmentTiming(Strict):
    id: str
    cue: str
    start: int = Field(ge=0)
    frames: int = Field(gt=0)
    samples: int = Field(gt=0)


class CueMap(Strict):
    scene_id: str
    fps: int = FPS
    total_frames: int = Field(gt=0)
    cues: dict[str, CueSpan]
    segments: list[SegmentTiming]

    @model_validator(mode="after")
    def spans_inside(self) -> CueMap:
        for cue, span in self.cues.items():
            if not (0 <= span.start < span.end <= self.total_frames):
                raise ValueError(f"cue {cue} out of range")
        for segment in self.segments:
            if segment.start + segment.frames > self.total_frames:
                raise ValueError(f"segment {segment.id} exceeds scene frame count")
        return self


class Word(Strict):
    text: str
    segment_id: str
    start: int = Field(ge=0)
    end: int = Field(gt=0)


class Words(Strict):
    scene_id: str
    source: str
    words: list[Word]

    @model_validator(mode="after")
    def monotonic(self) -> Words:
        last = 0
        for word in self.words:
            if word.start < last or word.end <= word.start:
                raise ValueError("word timings must be monotonic and non-empty")
            last = word.end
        return self

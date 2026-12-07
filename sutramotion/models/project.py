from __future__ import annotations
from pathlib import Path
from typing import Literal
from pydantic import Field, field_validator
from .base import Strict
from .motion_style import MotionStyle


class Timing(Strict):
    fps: Literal[30] = 30
    sample_rate: Literal[48000] = 48000


class Loudness(Strict):
    lufs: float = -14.0
    true_peak_dbtp: float = -1.0


class ProviderRef(Strict):
    name: str
    voice: str | None = None
    base_url: str | None = None
    model: str | None = None
    gpu_role: str | None = None


class Providers(Strict):
    tts: ProviderRef = ProviderRef(name="kokoro", voice="am_michael")
    align: ProviderRef = ProviderRef(name="whisperx")
    lipsync: ProviderRef = ProviderRef(name="amplitude")
    llm: ProviderRef = ProviderRef(name="none")
    critic: ProviderRef = ProviderRef(name="none")


class Defaults(Strict):
    gap_frames: int = Field(8, ge=0, le=90)
    head_frames: int = Field(9, ge=0, le=90)
    tail_frames: int = Field(15, ge=0, le=90)


class ReleasePolicy(Strict):
    allowed_voices: list[str] = ["qwen3tts"]
    require_approved_rig: bool = True


class Project(Strict):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    title: str
    facts: Path
    fact_snapshot: str
    lexicon: Path
    brand: Path
    formats: list[Literal["youtube", "reel"]] = ["youtube"]
    timing: Timing = Timing()
    loudness: Loudness = Loudness()
    providers: Providers = Providers()
    avatar: dict[str, Path]
    privacy: dict[str, Path]
    defaults: Defaults = Defaults()
    release: ReleasePolicy = ReleasePolicy()
    motion_style: MotionStyle | None = None
    explainer_footage: bool = False
    explainer_script: bool = False
    explainer_renderer: Literal["classic", "threejs"] = "classic"
    explainer_silent: bool = False
    explainer_audio: Literal["voice", "score", "cues", "score_and_cues"] = "voice"
    video_device: Literal["auto", "cpu"] = "auto"

    @field_validator("formats")
    @classmethod
    def unique_formats(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("formats must be unique")
        return values

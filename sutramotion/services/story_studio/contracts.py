from __future__ import annotations

import re
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, StringConstraints, model_validator

from sutramotion.models.base import Strict

Slug = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Direction = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=400)]
Color = Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")]
Beat = Literal["hook", "conflict", "reaction", "explanation", "resolution", "takeaway"]
Setting = Literal["market", "forest", "rooftop", "interior", "station"]
Voice = Literal["af_heart", "am_michael", "af_bella", "am_adam"]


def words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:['’][^\W_]+)*", text.casefold().replace("’", "'"))


class Rule(Strict):
    instruction: Direction
    mandatory: bool = True


class Evidence(Strict):
    id: Slug
    title: Label
    url: str = Field(max_length=1000)
    quotation: str = Field(min_length=8, max_length=1600)
    approved_wording: str = Field(min_length=5, max_length=280)

    @model_validator(mode="after")
    def link(self):
        parsed = urlsplit(self.url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Evidence must link to an HTTPS source")
        return self


class Character(Strict):
    id: Slug
    name: Label
    personality: Direction
    species: Literal["owl", "rabbit", "fox"]
    primary: Color = "#c6a783"
    wardrobe: Color = "#48788c"
    voice: Voice = "af_heart"


class Channel(Strict):
    id: Slug
    name: Label
    niche: Direction
    audience: Label = "General audience"
    tone: Label = "Warm and conversational"
    mode: Literal["fiction", "educational"] = "fiction"
    min_seconds: int = Field(default=45, ge=12, le=120)
    max_seconds: int = Field(default=60, ge=12, le=120)
    format: Literal["youtube", "reel"] = "reel"
    palette: Literal["dusk", "daylight", "moonlight"] = "dusk"
    background: Literal["illustrated", "comfyui"] = "illustrated"
    animation: Literal["existing", "procedural", "pixel", "hybrid"] = "existing"
    audio: Literal["kokoro", "silent"] = "kokoro"
    verify_speech: bool = False
    review_visuals: bool = False
    cast: list[Slug] = Field(min_length=1, max_length=3)
    beats: list[Beat] = Field(default_factory=lambda: ["hook", "conflict", "explanation", "resolution", "takeaway"],
                              min_length=3, max_length=6)
    rules: list[Rule] = Field(default_factory=list, max_length=12)
    required_phrases: list[Label] = Field(default_factory=list, max_length=12)
    forbidden_phrases: list[Label] = Field(default_factory=list, max_length=12)
    evidence: list[Evidence] = Field(default_factory=list, max_length=16)
    minimum_script_score: int = Field(default=85, ge=0, le=100)
    minimum_visual_score: int = Field(default=85, ge=0, le=100)
    auto_export: bool = True

    @model_validator(mode="after")
    def validate_contract(self):
        if self.min_seconds > self.max_seconds:
            raise ValueError("Minimum duration cannot exceed maximum duration")
        if self.beats[0] != "hook" or self.beats[-1] not in {"resolution", "takeaway"}:
            raise ValueError("Start with hook and finish with resolution or takeaway")
        if self.mode == "educational" and (not self.evidence or "explanation" not in self.beats):
            raise ValueError("Educational channels require an explanation beat and reviewed evidence")
        if self.mode == "fiction" and self.evidence:
            raise ValueError("Choose educational mode to attach evidence")
        if self.audio == "silent" and self.verify_speech:
            raise ValueError("Speech verification requires narrated audio")
        if self.animation in {"procedural", "pixel"} and self.background != "illustrated":
            raise ValueError("Procedural and Pixel Stories use the illustrated sets. Choose Hybrid for ComfyUI scenery.")
        required = [" ".join(words(text)) for text in self.required_phrases]
        forbidden = [" ".join(words(text)) for text in self.forbidden_phrases]
        if "" in required or "" in forbidden:
            raise ValueError("Dialogue phrases must contain at least one word")
        if any(f" {blocked} " in f" {needed} " for needed in required for blocked in forbidden):
            raise ValueError("A required phrase contains a forbidden phrase")
        rule_texts = [" ".join(rule.instruction.casefold().split()) for rule in self.rules]
        for values in (self.cast, self.beats, [item.id for item in self.evidence], rule_texts,
                       required, forbidden):
            if len(set(values)) != len(values):
                raise ValueError("Cast, beats, evidence IDs and instructions must each be unique")
        return self


class Episode(Strict):
    channel_id: Slug
    channel_version: int | None = Field(default=None, ge=1)
    topic: str = Field(default="", max_length=300)
    brief: str = Field(default="", max_length=1600)
    count: int = Field(default=1, ge=1, le=8)


class Schedule(Strict):
    channel_id: Slug
    channel_version: int = Field(ge=1)
    brief: str = Field(default="", max_length=1600)
    interval_minutes: int = Field(ge=15, le=10080)
    episode_limit: int = Field(ge=1, le=100)


class Line(Strict):
    speaker: Slug
    text: str = Field(default="", max_length=280)
    claim_id: Slug | None = None

    @model_validator(mode="after")
    def spoken_content(self):
        if bool(self.text) == bool(self.claim_id):
            raise ValueError("Each line must contain dialogue or one approved claim ID")
        return self


class DraftShot(Strict):
    title: Label
    setting: Setting
    framing: Literal["wide", "close"]
    cast: list[Slug] = Field(min_length=1, max_length=2)
    lines: list[Line] = Field(min_length=1, max_length=4)


class Shot(DraftShot):
    beat: Beat


class Script(Strict):
    title: Label
    concept: Direction
    scenes: list[Shot] = Field(min_length=3, max_length=6)


class DraftScript(Strict):
    title: Label
    concept: Direction
    scenes: list[DraftShot] = Field(min_length=3, max_length=6)


class Concept(Strict):
    premise: Direction
    rationale: Direction


class Concepts(Strict):
    ranked: list[Concept] = Field(min_length=3, max_length=6)


class Finding(Strict):
    id: str = Field(min_length=1, max_length=30)
    outcome: Literal["pass", "fail", "unverified"]
    observation: str = Field(min_length=3, max_length=450)
    scenes: list[int] = Field(default_factory=list, max_length=6)


class Review(Strict):
    score: int = Field(ge=0, le=100)
    findings: list[Finding] = Field(min_length=1, max_length=20)

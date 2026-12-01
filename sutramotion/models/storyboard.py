from __future__ import annotations
from typing import Any, Literal
from pydantic import Field, model_validator
from .base import Strict

SLUG = r"^[a-z0-9_]+$"


class Segment(Strict):
    id: str = Field(pattern=SLUG)
    text: str = Field(min_length=1)
    cue: str = Field(pattern=SLUG)
    tense: Literal["concept", "implemented", "measured", "planned"] = "concept"
    claim_fact: str | None = None
    gap_frames: int | None = Field(default=None, ge=0, le=90)


class AvatarSpec(Strict):
    mode: Literal["off", "corner", "full"] = "off"
    expression: Literal["neutral", "explaining", "focused"] = "neutral"


class Scene(Strict):
    id: str = Field(pattern=SLUG)
    title: str
    chapter: str | None = Field(default=None, min_length=1, max_length=100)
    template: str
    params: dict[str, Any] = {}
    avatar: AvatarSpec = AvatarSpec()
    segments: list[Segment] = Field(min_length=1)
    head_frames: int | None = Field(default=None, ge=0, le=90)
    tail_frames: int | None = Field(default=None, ge=0, le=90)
    reel_only: bool = False

    @model_validator(mode="after")
    def unique_segments(self) -> Scene:
        ids = [segment.id for segment in self.segments]
        if len(ids) != len(set(ids)):
            raise ValueError(f"scene {self.id} has duplicate segment ids")
        return self


class ThumbSource(Strict):
    scene: str
    frame: int = Field(ge=0)


class Thumbnail(Strict):
    title: str
    from_: ThumbSource = Field(alias="from")
    avatar: bool = False


class ReelCut(Strict):
    scenes: list[str] | None = None
    hook_variants: list[str] = []


class Storyboard(Strict):
    thumbnails: dict[Literal["youtube", "reel"], Thumbnail] = {}
    reel: ReelCut | None = None
    scenes: list[Scene] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_references(self) -> Storyboard:
        ids = [scene.id for scene in self.scenes]
        if len(ids) != len(set(ids)):
            raise ValueError("scene ids must be unique")
        known = set(ids)
        if self.reel:
            for scene_id in (self.reel.scenes or []) + self.reel.hook_variants:
                if scene_id not in known:
                    raise ValueError(f"reel refers to unknown scene '{scene_id}'")
        for fmt, thumbnail in self.thumbnails.items():
            if thumbnail.from_.scene not in known:
                raise ValueError(f"thumbnail {fmt} refers to unknown scene '{thumbnail.from_.scene}'")
        return self

    def scenes_for(self, fmt: str, hook: str | None = None) -> list[Scene]:
        by_id = {scene.id: scene for scene in self.scenes}
        if fmt == "youtube":
            return [scene for scene in self.scenes if not scene.reel_only]
        order = list(self.reel.scenes) if self.reel and self.reel.scenes else [scene.id for scene in self.scenes if not scene.reel_only]
        variants = self.reel.hook_variants if self.reel else []
        if variants:
            selected = hook or variants[0]
            if selected not in variants:
                raise ValueError(f"unknown hook variant '{selected}'")
            order = [selected] + [sid for sid in order if sid not in variants]
        return [by_id[sid] for sid in order]

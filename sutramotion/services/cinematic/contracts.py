from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from sutramotion.models.base import Strict

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Actor = Literal["amber", "teal"]
FPS = 24
CANVAS = {"landscape": (768, 432), "portrait": (432, 768)}


class Shot(Strict):
    title: Title
    seconds: int = Field(default=4, ge=4, le=8)
    setting: Literal["courtyard", "station", "ridge"] = "courtyard"
    camera: Literal["dolly", "orbit", "tracking", "locked"] = "tracking"
    action: Literal["walk", "run", "wave", "nod", "turn", "hold"] = "walk"
    cast: list[Actor] = Field(default_factory=lambda: ["amber"], min_length=1, max_length=2)
    direction: str = Field(default="", max_length=400)

    @model_validator(mode="after")
    def cast_members(self):
        if len(self.cast) != len(set(self.cast)):
            raise ValueError("Use each actor at most once per shot")
        return self


class ShotPlan(Strict):
    shots: list[Shot] = Field(min_length=1, max_length=6)


class Production(Strict):
    title: Title
    format: Literal["landscape", "portrait"] = "landscape"
    palette: Literal["dusk", "moonlight", "daybreak"] = "dusk"
    output: Literal["playblast", "h3"] = "playblast"
    brief: str = Field(default="", max_length=1800)
    director_shots: int = Field(default=2, ge=1, le=6)
    director_seconds: int = Field(default=4, ge=4, le=8)
    shots: list[Shot] = Field(default_factory=list, max_length=6)

    @model_validator(mode="after")
    def source(self):
        if not self.shots and not self.brief:
            raise ValueError("Add a shot or enter a director brief")
        return self

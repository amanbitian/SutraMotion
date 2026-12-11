from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from sutramotion.models.base import Strict

StyleID = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
Version = Annotated[str, StringConstraints(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")]
Effect = Literal["none", "sparks", "paper", "dust", "scanlines"]
Component = Literal["flow", "grid", "bars", "orbit", "timeline", "pendulum", "domino"]


class StyleRef(Strict):
    id: StyleID = "auto"
    version: Version = "1.0.0"


class Direction(Strict):
    style: StyleRef = StyleRef()
    effects: Effect = "none"
    camera: Literal["still", "push", "drift"] = "still"
    intensity: float = Field(default=0.65, ge=0, le=1)
    complexity: int = Field(default=3, ge=1, le=5)
    pace: float = Field(default=1, ge=0.5, le=2)
    physics: float = Field(default=0.5, ge=0, le=1)
    solver: Literal["procedural", "rapier"] = "procedural"
    transition: Literal["cut", "reveal"] = "reveal"


class ComponentPlan(Strict):
    component: Component
    labels: list[Label] = Field(min_length=1, max_length=6)
    values: list[Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]] = Field(default_factory=list, max_length=6)
    cues: list[StyleID] = Field(default_factory=list, max_length=6)

    @model_validator(mode="after")
    def shape(self) -> ComponentPlan:
        if self.values and (self.component != "bars" or len(self.values) != len(self.labels)):
            raise ValueError("Bar values must correspond to every label")
        if self.cues and len(self.cues) != len(self.labels):
            raise ValueError("Provide one cue for each component label")
        return self


class SceneMotion(Strict):
    direction: Direction | None = None
    plan: ComponentPlan | None = None
    sprite: StyleID | None = None
    sprite_cue: StyleID | None = None


class Manifest(Strict):
    schema_version: Literal[1] = 1
    enabled: bool = True
    engine: Literal["programmable"] = "programmable"
    direction: Direction = Direction()
    seed: int = Field(default=42, ge=0, le=2**32-1)
    device: Literal["auto", "cpu"] = "cpu"
    visual_review: bool = False
    failure_policy: Literal["quarantine"] = "quarantine"
    overrides: dict[StyleID, SceneMotion] = Field(default_factory=dict, max_length=1000)


class Palette(Strict):
    background: Color
    surface: Color
    ink: Color
    accent: Color
    secondary: Color


class Style(Strict):
    id: StyleID
    version: Version
    name: Label
    description: str = Field(min_length=1, max_length=160)
    design: Literal["terminal", "pixel", "paper", "crayon", "isometric", "micro"]
    palette: Palette
    effects: list[Effect] = Field(min_length=1, max_length=5)
    license: Literal["project_owned"] = "project_owned"
    components: list[Component] = Field(min_length=1, max_length=7)

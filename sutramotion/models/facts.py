from __future__ import annotations

import re
from typing import Literal
from pydantic import Field, field_validator, model_validator
from .base import Strict


class Evidence(Strict):
    type: Literal["model_config", "eval_run", "training_log", "manual"]
    ref: str | None = None
    checkpoint: str | None = None


class Checkpoint(Strict):
    id: str
    config_sha256: str


class Fact(Strict):
    id: str = Field(pattern=r"^[a-z0-9_]+(\.[a-z0-9_]+)+$")
    value: str | int | float
    unit: str | None = None
    display: str
    spoken: str | None = None
    kind: Literal["concept", "implemented", "measured", "target"]
    status: Literal["draft", "approved"]
    visibility: Literal["public", "internal"]
    evidence: Evidence | None = None

    @field_validator("spoken")
    @classmethod
    def no_digits(cls, value: str | None) -> str | None:
        if value is not None and re.search(r"\d", value):
            raise ValueError("spoken form must spell numbers without digits")
        return value

    @model_validator(mode="after")
    def measured_has_evidence(self) -> Fact:
        if self.kind == "measured" and (self.evidence is None or self.evidence.type not in {"eval_run", "training_log"}):
            raise ValueError("measured facts need eval_run or training_log evidence")
        return self


class FactSet(Strict):
    snapshot_id: str
    checkpoint: Checkpoint
    facts: list[Fact]

    @model_validator(mode="after")
    def unique_ids(self) -> FactSet:
        ids = [fact.id for fact in self.facts]
        if len(ids) != len(set(ids)):
            raise ValueError("fact ids must be unique")
        for fact in self.facts:
            if fact.kind == "measured" and fact.evidence and fact.evidence.checkpoint != self.checkpoint.id:
                raise ValueError(f"{fact.id}: evidence checkpoint does not match the fact snapshot")
        return self

    def by_id(self) -> dict[str, Fact]:
        return {fact.id: fact for fact in self.facts}

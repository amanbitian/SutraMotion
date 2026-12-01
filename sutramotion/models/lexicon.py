from __future__ import annotations
from pydantic import model_validator
from .base import Strict


class Lexicon(Strict):
    pronounce: dict[str, str] = {}
    literal_tokens: list[str] = []

    @model_validator(mode="after")
    def disjoint_keys(self) -> Lexicon:
        keys = list(self.pronounce)
        for key in keys:
            if any(key != other and key.casefold() in other.casefold() for other in keys):
                raise ValueError(f"pronunciation key '{key}' overlaps another key")
        return self

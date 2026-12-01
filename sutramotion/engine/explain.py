from __future__ import annotations
from typing import Any


def explain(old: dict[str, Any] | None, new: dict[str, Any]) -> list[str]:
    if old is None:return ["no previous node record exists"]
    keys=sorted(set(old)|set(new))
    return [f"{key} changed from {old.get(key)!r} to {new.get(key)!r}" for key in keys if old.get(key)!=new.get(key)] or ["inputs match; cached output should be reusable"]

from __future__ import annotations
from typing import Any, Literal
from .base import Strict


class Issue(Strict):
    code: str
    severity: Literal["error", "warning"]
    where: str
    message: str


class Plan(Strict):
    project_id: str
    fact_snapshot: str
    build_class: Literal["draft", "release"]
    class_reasons: list[str] = []
    formats: list[str] = []
    scenes: list[dict[str, Any]] = []
    order: dict[str, list[str]] = {}
    hook_variants: list[str] = []
    providers: dict[str, Any] = {}
    issues: list[Issue] = []
    plan_hash: str

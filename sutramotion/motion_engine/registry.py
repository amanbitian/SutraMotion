from __future__ import annotations

import re
from pathlib import Path

from pydantic import TypeAdapter
from ruamel.yaml import YAML

from .contracts import Direction, Manifest, Style, StyleRef

REGISTRY = Path(__file__).with_name("styles.json")


def styles() -> dict[tuple[str, str], Style]:
    entries = TypeAdapter(list[Style]).validate_json(REGISTRY.read_bytes())
    by_version = {(entry.id, entry.version): entry for entry in entries}
    if len(by_version) != len(entries) or any(entry.id == "auto" for entry in entries):
        raise ValueError("Motion styles must have unique identifiers and versions")
    return by_version


def resolve(direction: Direction, text: str = "") -> Style:
    ref = direction.style
    if ref.id == "auto":
        if direction.effects != "none":
            raise ValueError("Choose a base style before adding an effects pack")
        words = set(re.findall(r"\w+", text.lower()))
        selectors = (
            ("micro_world", {"cell", "cells", "molecule", "microscope", "bacteria"}),
            ("crt_terminal", {"binary", "terminal", "computer", "transistor", "compiler", "code"}),
            ("paper_physics", {"wind", "paper", "forest", "weather", "gravity", "pendulum"}),
            ("isometric_simulation", {"business", "infrastructure", "network", "pipeline", "factory"}),
            ("crayon_sketch", {"school", "children", "paint", "color"}),
        )
        identifier = next((identifier for identifier, group in selectors if words & group), "pixel_science")
        ref = StyleRef(id=identifier, version=ref.version)
    style = styles().get((ref.id, ref.version))
    if not style:
        raise ValueError(f"Motion style {ref.id} version {ref.version} is unavailable")
    if direction.effects not in style.effects:
        raise ValueError(f"{style.name} does not support the {direction.effects} effect")
    return style


def read_manifest(project_dir: Path) -> Manifest | None:
    path = project_dir / "motion" / "manifest.yaml"
    if not path.exists():
        return None
    if not path.resolve().is_relative_to(project_dir.resolve()) or path.stat().st_size > 256_000:
        raise ValueError("Motion manifest must be a local file smaller than 256 KB")
    manifest = Manifest.model_validate(YAML(typ="safe").load(path))
    if not manifest.enabled:
        return None
    for direction in [manifest.direction, *(item.direction for item in manifest.overrides.values() if item.direction)]:
        resolve(direction)
    return manifest

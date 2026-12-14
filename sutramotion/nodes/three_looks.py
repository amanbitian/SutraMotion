"""Versioned, opt-in presentation parameters for the native Three.js renderer."""
from __future__ import annotations

import json
from pathlib import Path

VERSION = "1.0.0"
SIDECAR = "three-look.json"


def _look(font, title_weight, corner, depth, metal, roughness, key, rim, sway, push,
          pattern, wash, reveal, cadence):
    return {
        "typography": {"family": font, "titleWeight": title_weight},
        "geometry": {"corner": corner, "depth": depth},
        "materials": {"metalness": metal, "roughness": roughness},
        "lighting": {"key": key, "rim": rim},
        "camera": {"sway": sway, "push": push},
        "background": {"pattern": pattern, "wash": wash},
        "animation": {"reveal": reveal, "cadence": cadence},
    }


LOOKS_V1 = {
    "swiss": _look("sans", 800, .02, .68, .05, .72, 2.5, .25, .035, .025, "rules", .04, .48, 0),
    "whiteboard": _look("hand", 700, .12, .42, 0, .92, 1.9, .1, .02, .02, "dots", .02, .84, 0),
    "neon": _look("mono", 700, .14, 1.22, .58, .24, 1.4, 3.2, .19, .09, "grid", .23, .55, 0),
    "soft_shapes": _look("round", 700, .38, 1.55, .02, .62, 2.9, .55, .1, .035, "halo", .12, 1.1, 0),
    "ink": _look("serif", 700, .035, .53, 0, .96, 2.1, .09, .045, .05, "grain", .10, .96, 0),
    "blueprint": _look("mono", 600, .045, .64, .24, .51, 2.5, .7, .015, .025, "grid", .15, .65, 0),
    "paper_cut": _look("serif", 800, .12, .52, 0, .88, 3.5, .32, .14, .04, "grain", .17, .64, 0),
    "pixel": _look("mono", 800, .02, .98, .19, .59, 2.3, 1.7, .095, .055, "checks", .15, .58, 10),
    "platformer": _look("round", 800, .035, 1.21, .01, .76, 3.0, .68, .16, .045, "blocks", .13, .46, 8),
    "math_dark": _look("serif", 600, .08, .8, .31, .48, 1.9, 1.15, .055, .08, "dots", .09, .75, 0),
}
LOOKS = {VERSION: LOOKS_V1}


def read_version(project: Path) -> str | None:
    try:
        version = json.loads((project / SIDECAR).read_text(encoding="utf-8"))["version"]
    except FileNotFoundError:
        return None
    if not isinstance(version, str) or version not in LOOKS:
        raise ValueError("Unknown Three.js visual look version")
    return version

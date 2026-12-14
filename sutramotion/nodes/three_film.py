"""Render validated explainer scene data with a local Three.js template."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Literal

from pydantic import Field

from sutramotion.compile.mentions import marks
from sutramotion.engine.hashing import file_sha256, stable_hash
from sutramotion.jobs.cancellation import run_process
from sutramotion.models.base import Strict
from sutramotion.models.cuemap import CueMap
from sutramotion.motion_engine.contracts import Color
from sutramotion.nodes.film_graphics import PALETTES
from sutramotion.nodes.three_looks import LOOKS

ASSETS = Path(__file__).with_name("three_film")


class ProductShot(Strict):
    """Opt-in native turntable with bounded procedural geometry."""
    shape: Literal["bottle", "device", "case"] = "device"
    color: Color = "#4ab9bb"
    turns: float = Field(default=1, ge=.25, le=3)
    explode: float = Field(default=0, ge=0, le=1.5)


def module_directory() -> Path:
    return Path(os.environ.get("SUTRAMOTION_THREE_MODULE_DIR", str(ASSETS / "vendor")))


def fingerprint() -> str:
    modules = module_directory()
    paths = [ASSETS / "render.cjs", ASSETS / "scene.mjs", modules / "three.module.js", modules / "three.core.js"]
    if not all(path.is_file() for path in paths):
        raise RuntimeError("Set SUTRAMOTION_THREE_MODULE_DIR to an installed Three.js build directory")
    return stable_hash([file_sha256(path) for path in paths])


def spoken_marks(scene: dict, cuemap: CueMap, words: list) -> list[int]:
    """The frame at which the narrator reaches each diagram item (the same items scene.mjs draws)."""
    params = scene["params"]
    labels = ((params.get("math_diagram") or {}).get("labels") or params.get("cards") or [scene["title"]])[:6]
    spoken = [(word.text, word.start) for word in words]
    start = min((segment.start for segment in cuemap.segments), default=0)
    end = max((segment.start + segment.frames for segment in cuemap.segments), default=cuemap.total_frames)
    return marks(labels, spoken, start, end)


def scene_data(scene: dict, fmt: dict, cuemap: CueMap, *, draft: bool, device: str,
               item_marks: list[int] | None = None, product: ProductShot | None = None) -> dict:
    """Describe one scene to the browser; it receives data only, never code."""
    style = fmt["motion_style"]
    background, surface, ink, accent = PALETTES[style["preset"]][:4]
    if custom := style.get("background"):
        background = surface = custom
        red, green, blue = (int(custom[index:index + 2], 16) for index in (1, 3, 5))
        ink = "#191817" if red * .299 + green * .587 + blue * .114 > 150 else "#F5F3FF"
    params = scene["params"]
    version = fmt.get("three_look")
    return {
        **({"product": product.model_dump(mode="json")} if product else {}),
        **({"look": LOOKS[version][style["preset"]]} if version else {}),
        "title": scene["title"], "cards": params.get("cards", []), "diagram": params.get("math_diagram"),
        "motif": params.get("illustration", "path"), "layout": params.get("layout", "split"),
        "frames": cuemap.total_frames, "draft": draft, "device": device,
        "width": fmt["width"], "height": fmt["height"], "safe": fmt["safe"],
        "content_band": fmt.get("content_band"), "background": background, "surface": surface, "ink": ink,
        "accent": style.get("accent") or accent, "modules": str(module_directory().resolve()),
        "photo": fmt.get("film_photo"), "marks": item_marks,
        "beats": [{"frame": span.start + round((span.end - span.start - 1) * beat["at"]), "text": beat["text"]}
                  for beat in params.get("visual_beats", [])
                  if (span := cuemap.cues.get(beat["cue"])) is not None],
    }


def render(scene: dict, fmt: dict, cuemap: CueMap, output: Path, draft: bool, *, device: str = "auto",
           item_marks: list[int] | None = None, product: ProductShot | None = None) -> str:
    """Write ``output`` and its PNG still, and return ``gpu`` or ``cpu``."""
    node = shutil.which("node")
    ffmpeg = shutil.which("ffmpeg")
    if not node or not ffmpeg:
        raise RuntimeError("The local Three.js renderer needs Node.js and FFmpeg on PATH")
    config = output.with_suffix(".json")
    config.write_text(json.dumps(scene_data(scene, fmt, cuemap, draft=draft, device=device,
                                            item_marks=item_marks, product=product)), encoding="utf-8")
    result = run_process([node, str(ASSETS / "render.cjs"), str(config), str(output), ffmpeg],
                         timeout=max(300, cuemap.total_frames / 2))
    if result.returncode:
        raise RuntimeError(f"Local Three.js rendering failed: {result.stderr[-1600:].strip()}")
    try:
        return json.loads(result.stdout)["device"]
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("The Three.js renderer did not report how the scene was drawn") from exc

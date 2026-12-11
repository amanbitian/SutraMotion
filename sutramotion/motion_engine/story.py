"""Build motion plans for the opt-in Story Studio render modes."""
from __future__ import annotations

import base64
import io
from pathlib import Path

from PIL import Image

from sutramotion.engine.hashing import stable_hash
from sutramotion.services.story_studio.art import _scenery, portrait


def _asset(image: Image.Image, format: str) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format=format)
    return f"data:image/{format.lower()};base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def plan(source: Path, channel, cast: dict, scene, timeline: dict, frames: int, size: tuple[int, int]) -> dict:
    width, height = size
    if channel.animation == "hybrid":
        with Image.open(source) as image:
            background = _asset(image.convert("RGB"), "JPEG")
        actors = []
    else:
        background = _asset(_scenery(size, channel.palette, scene.setting), "JPEG")
        actors = [{"id":actor_id, "image":_asset(portrait(cast[actor_id]), "PNG")} for actor_id in scene.cast]
    lines = [{"actor":line.speaker, "start":segment["start"], "end":segment["start"] + segment["frames"]}
             for line, segment in zip(scene.lines, timeline["segments"], strict=True)]
    seed = int(stable_hash(scene.model_dump())[:8], 16)
    return {"width":width, "height":height, "frames":frames, "device":"cpu", "seed":seed,
            "marks":[line["start"] for line in lines], "direction":{"solver":"procedural"},
            "story":{"mode":channel.animation, "background":background, "actors":actors,
                     "close":scene.framing == "close", "setting":scene.setting, "lines":lines}}

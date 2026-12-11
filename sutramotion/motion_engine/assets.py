"""Load a bounded, licensed sprite atlas as data for the offline renderer."""
from __future__ import annotations

import base64
import io
import json
from pathlib import Path

from PIL import Image, ImageOps

from sutramotion.engine.hashing import file_sha256, stable_hash


def sprite_paths(project: Path, asset: str) -> tuple[Path, Path, Path]:
    by_id = project / "motion/assets" / asset
    paths = tuple(by_id.with_suffix(suffix) for suffix in (".png", ".json", ".license.txt"))
    if any(not item.resolve().is_relative_to(project.resolve()) for item in paths):
        raise ValueError("Motion sprites must stay inside the project")
    return paths


def load_sprite(project: Path, asset: str) -> dict:
    png, metadata, license_path = sprite_paths(project, asset)
    if not all(item.is_file() for item in (png, metadata, license_path)):
        raise ValueError("A motion sprite requires a PNG, Aseprite JSON, and license notice")
    if png.stat().st_size > 1_500_000 or metadata.stat().st_size > 256_000 or license_path.stat().st_size > 64_000:
        raise ValueError("Motion sprite assets exceed their size budget")
    license_text = license_path.read_text(encoding="utf-8").strip()
    if not license_text or not any(term in license_text.casefold() for term in ("permission", "mit license", "project-owned")):
        raise ValueError("Sprite imports need a source license or a project-owned declaration")
    with Image.open(png, formats=["PNG"]) as image:
        width, height = image.size
        if width * height > 2_000_000 or width > 4096 or height > 4096:
            raise ValueError("Motion sprite atlas exceeds its pixel budget")
        image.verify()
    validated = []
    document = json.loads(metadata.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("Sprite metadata must be an Aseprite JSON object")
    entries = document.get("frames")
    if isinstance(entries, dict):
        entries = list(entries.values())
    if not isinstance(entries, list) or not 1 <= len(entries) <= 240:
        raise ValueError("A sprite atlas needs between 1 and 240 frames")
    elapsed = 0
    for entry in entries:
        try:
            box = entry["frame"]
            x, y, w, h = (box[field] for field in ("x","y","w","h"))
            duration = entry.get("duration", 33)
            if entry.get("rotated") or entry.get("trimmed"):
                raise ValueError("Export sprite frames without rotation or trimming")
            if any(type(value) is not int for value in (x,y,w,h,duration)) or not (
                0 <= x < width and 0 <= y < height and 0 < w <= width-x and 0 < h <= height-y
                and 1 <= duration <= 1000
            ):
                raise ValueError("Sprite frame is outside the atlas or has invalid timing")
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError("Invalid sprite frame metadata") from exc
        elapsed += duration
        validated.append([x,y,w,h,elapsed])
    if elapsed > 12000:
        raise ValueError("Sprite clips may run for at most 12 seconds")
    return {"image": "data:image/png;base64," + base64.b64encode(png.read_bytes()).decode("ascii"),
            "frames":validated, "hash":stable_hash([file_sha256(item) for item in (png, metadata, license_path)]),
            "ms":elapsed}


def prepare_art(project: Path, path: Path) -> dict:
    if not path.resolve().is_relative_to(project.resolve()) or path.stat().st_size > 16_000_000:
        raise ValueError("Scene art must be a project image smaller than 16 MB")
    with Image.open(path, formats=["PNG","JPEG","WEBP"]) as image:
        if image.width * image.height > 18_000_000:
            raise ValueError("Scene art exceeds its pixel budget")
        clean = ImageOps.exif_transpose(image).convert("RGB")
        clean.thumbnail((960,960))
        buffer = io.BytesIO()
        clean.save(buffer, "JPEG", quality=86)
    return {"image":"data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii"),
            "width":clean.width, "height":clean.height, "hash":file_sha256(path)}

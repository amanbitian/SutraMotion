"""Bounded source-space cleanup presets for DJI FPV DVR overlays."""
from __future__ import annotations

from typing import Literal

HudCleanup = Literal["dji-centered", "dji-right"]

# Coordinates come from the original 1920×1080 DVR frame, before the editor's crop.
_RETICLE = ((955, 516, 10, 51), (935, 535, 52, 11))
_REGIONS = {
    "dji-centered": (*_RETICLE, (905, 489, 42, 44), (973, 489, 87, 44)),
    "dji-right": (*_RETICLE, (977, 489, 44, 44), (1042, 489, 86, 44),
                  (768, 440, 25, 155), (796, 547, 34, 41), (1238, 547, 46, 41)),
}


def supports_hud_cleanup(width: int, height: int) -> bool:
    return width >= 320 and width * 9 == height * 16


def hud_filters(preset: HudCleanup, width: int, height: int) -> list[str]:
    """FFmpeg interpolates only inside the preset's small readout regions."""
    if not supports_hud_cleanup(width, height):
        raise ValueError("FPV HUD cleanup requires a 16:9 video of at least 320×180")
    filters = []
    for left, top, region_width, region_height in _REGIONS[preset]:
        x = round(left * width / 1920)
        y = round(top * height / 1080)
        right = round((left + region_width) * width / 1920)
        bottom = round((top + region_height) * height / 1080)
        filters.append(f"delogo=x={x}:y={y}:w={max(4, right - x)}:h={max(4, bottom - y)}")
    return filters

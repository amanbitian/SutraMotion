from __future__ import annotations

from typing import Literal

from pydantic import Field

from sutramotion.models.base import Strict

StyleName = Literal["swiss", "whiteboard", "neon", "soft_shapes", "ink", "blueprint", "paper_cut", "pixel"]
HEX = r"^#[0-9a-fA-F]{6}$"

STYLES = {
    "swiss": {"name": "Swiss Editorial", "description": "Bold typography, a clean grid, and geometric motion."},
    "whiteboard": {"name": "Whiteboard", "description": "Ink outlines, a paper background, and drawn-in diagrams."},
    "neon": {"name": "Neon Circuit", "description": "Electric highlights, grid lines, and signal pulses."},
    "soft_shapes": {"name": "Soft Shapes", "description": "Warm colors, rounded shapes, and offset shadows."},
    "ink": {"name": "Ink & Paper", "description": "A warm page, serif titles, and editorial diagrams."},
    "blueprint": {"name": "Blueprint", "description": "Technical grid, construction marks, and bright linework."},
    "paper_cut": {"name": "Paper Cutout", "description": "Stacked paper shapes, grain, and collage-like shadows."},
    "pixel": {"name": "Pixel Arcade", "description": "Stepped shapes, checkerboard details, and chunky motion."},
}


class MotionStyle(Strict):
    preset: StyleName = "swiss"
    background: str | None = Field(default=None, pattern=HEX)
    accent: str | None = Field(default=None, pattern=HEX)

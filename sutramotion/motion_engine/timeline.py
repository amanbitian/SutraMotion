"""Turn bounded scene instructions and narration timings into frame data."""
from __future__ import annotations

import re
from pathlib import Path

from sutramotion.compile.mentions import marks
from sutramotion.engine.hashing import stable_hash
from sutramotion.models.cuemap import CueMap, Word

from .contracts import ComponentPlan, Manifest
from .registry import resolve

MAX_SCENE_FRAMES = 5400


def compile_scene(scene: dict, manifest: Manifest, timing: CueMap, words: list[Word], fmt: dict, *,
                  draft: bool, avatar: bool, project: Path | None = None) -> dict:
    if timing.fps != 30 or timing.total_frames > MAX_SCENE_FRAMES:
        raise ValueError("Programmable scenes must use 30 fps and be at most 180 seconds")
    override = manifest.overrides.get(scene["id"])
    direction = (override.direction if override else None) or manifest.direction
    narration = " ".join(item["display_text"] for item in scene["segments"])
    style = resolve(direction, f"{scene['title']} {narration}")
    params = scene["params"]
    diagram = params.get("math_diagram") or {}
    approved_labels = (diagram.get("labels") or params.get("cards") or [scene["title"]])[:6]
    approved_labels = [" ".join(label.split())[:64].strip() for label in approved_labels]
    plan = override.plan if override else None
    if plan is None:
        component = {"bars":"bars","matrix":"grid","grid":"grid","tokens":"grid","cache":"orbit",
                     "rotation":"orbit","loss":"timeline","stack":"timeline"}.get(diagram.get("kind"), "flow")
        if not diagram and style.design == "micro":
            component = "orbit"
        plan = ComponentPlan(component=component, labels=approved_labels,
                             values=(diagram.get("values") or []) if component == "bars" else [])
    if not set(plan.labels).issubset(approved_labels):
        raise ValueError("Motion components may only reuse labels from the compiled storyboard")
    if plan.component == "bars" and (plan.labels != approved_labels or plan.values != (diagram.get("values") or [])):
        raise ValueError("Motion bar charts must preserve compiled labels and data")
    if plan.component not in style.components:
        raise ValueError(f"{style.name} cannot render {plan.component}")
    if unknown := set(plan.cues) - timing.cues.keys():
        raise ValueError(f"Motion plan references unknown narration cues: {', '.join(sorted(unknown))}")
    start = min((segment.start for segment in timing.segments), default=0)
    end = max((segment.start + segment.frames for segment in timing.segments), default=timing.total_frames)
    beats = [timing.cues[cue].start for cue in plan.cues] if plan.cues else marks(
        plan.labels, [(word.text, word.start) for word in words], start, end)
    if words and not plan.cues:
        spoken = [(token, word.start) for word in words for token in re.findall(r"\w+", word.text.casefold())]
        tokens = [token for token, _ in spoken]
        for index, label in enumerate(plan.labels):
            phrase = re.findall(r"\w+", label.casefold())
            if phrase:
                match = next((i for i in range(len(tokens)) if tokens[i:i+len(phrase)] == phrase), None)
                if match is not None:
                    beats[index] = spoken[match][1]
    width, height = fmt["width"], fmt["height"]
    if not 240 <= width <= 1920 or not 240 <= height <= 1920 or width % 2 or height % 2:
        raise ValueError("Motion output must use even dimensions from 240 to 1920")
    safe = fmt["safe"]
    top, bottom = fmt.get("content_band") or (safe["top"], height - safe["bottom"])
    left, right = safe["left"], width - safe["right"]
    if avatar and not fmt.get("avatar_band"):
        right -= min(width // 4, 400)
    if not 0 <= left < right <= width or not 0 <= top < bottom <= height:
        raise ValueError("Motion content safe area is invalid")
    title = " ".join(scene["title"].split())
    if len(title) > 160:
        raise ValueError("Motion titles must use at most 160 characters")
    payload = {
        "scene_id": scene["id"], "title": title, "style": style.model_dump(), "direction": direction.model_dump(),
        "component": plan.model_dump(), "component_version": "1.0.0",
        "marks": beats, "frames": timing.total_frames, "width": width, "height": height,
        "bounds": [left, top, right, bottom], "draft": draft, "device": manifest.device,
        "seed": int(stable_hash([manifest.seed, scene["id"]])[:8], 16),
    }
    if override and override.sprite:
        from .assets import load_sprite
        if not project or style.design not in {"pixel","terminal","isometric"}:
            raise ValueError("Sprite sheets require a local project and a compatible style")
        cue = override.sprite_cue
        if cue and cue not in timing.cues:
            raise ValueError("The sprite references an unknown narration cue")
        payload["sprite"] = {**load_sprite(project, override.sprite),
                             "start":timing.cues[cue].start if cue else (beats[0] if beats else 0)}
    return payload

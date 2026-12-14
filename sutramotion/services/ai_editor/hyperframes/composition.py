"""Validate a graphics extension and compile a canonical editor revision."""
from __future__ import annotations

import json
from dataclasses import dataclass
from fractions import Fraction
from html import escape
from itertools import pairwise
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_serializer, model_validator

from sutramotion.services.ai_editor import media
from sutramotion.services.ai_editor.hud_cleanup import hud_filters
from sutramotion.services.ai_editor.motion import Motion
from sutramotion.services.ai_editor.motion_components import Component, svg
from sutramotion.services.ai_editor.render import compile_graph, seconds
from sutramotion.services.ai_editor.timeline import ID, Clock, Profile, Strict, Timeline

VERSION = "0.10.40"
MOTION_SCRIPT = Path(__file__).resolve().parents[4] / "web" / "motion-evaluator.js"
Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]
Animation = Literal["none", "fade", "rise"]
Font = Literal["sans", "serif", "mono"]
Alignment = Literal["left", "center", "right"]
SVG_SHAPES = {"arrow": '<path d="M0 15H65V0L100 20L65 40V25H0Z"/>',
              "rectangle": '<rect width="100" height="40" rx="4"/>',
              "ellipse": '<ellipse cx="50" cy="20" rx="50" ry="20"/>'}


class Transform(Strict):
    x: float = Field(default=0, ge=-1, le=1)
    y: float = Field(default=0, ge=-1, le=1)
    scale: float = Field(default=1, ge=.05, le=4)
    rotation: float = Field(default=0, ge=-360, le=360)
    opacity: float = Field(default=1, ge=0, le=1)


class ObjectStyle(Strict):
    locked: bool = False
    visible: bool = True
    order: int | None = Field(default=None, ge=-256, le=512, strict=True)
    font: Font | None = None
    alignment: Alignment | None = None
    color: Color | None = None
    font_scale: float | None = Field(default=None, ge=.02, le=.18)
    animation: Animation | None = None
    animation_delay_ms: int = Field(default=0, ge=0, le=10_000, strict=True)


class Timed(Strict):
    id: ID
    start_ms: Clock
    end_ms: Clock
    animation: Animation = "none"
    transform: Transform = Field(default_factory=Transform)

    @model_validator(mode="after")
    def timing(self):
        if self.end_ms <= self.start_ms:
            raise ValueError("A composition layer must have a positive duration")
        return self


class Graphic(Timed):
    kind: Literal["text", "shape", "svg", "image", "component"]
    text: str = Field(default="", max_length=240)
    color: Color = "#ffffff"
    width: float = Field(default=.65, gt=0, le=1)
    height: float = Field(default=.16, gt=0, le=1)
    font_scale: float = Field(default=.07, ge=.02, le=.18)
    shape: Literal["rectangle", "ellipse", "arrow"] = "rectangle"
    asset_id: ID | None = None
    component: Component | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        result = handler(self)
        if self.asset_id is None:
            result.pop("asset_id", None)
        if self.component is None:
            result.pop("component", None)
        return result

    @model_validator(mode="after")
    def content(self):
        if self.kind == "text" and not self.text.strip():
            raise ValueError("Text layers need text")
        if self.shape == "arrow" and self.kind != "svg":
            raise ValueError("Arrow is a trusted SVG template")
        if (self.kind == "image") != (self.asset_id is not None):
            raise ValueError("Image layers require a project image asset")
        if (self.kind == "component") != (self.component is not None):
            raise ValueError("Motion component layers require approved parameters")
        return self


class Group(Timed):
    kind: Literal["composition"]
    children: list[Graphic] = Field(min_length=1, max_length=8)


Layer = Annotated[Graphic | Group, Field(discriminator="kind")]


class Extension(Strict):
    schema_version: Literal[1] = 1
    id: ID = "main"
    background: Color = "#101216"
    caption_animation: Animation = "none"
    transforms: dict[ID, Transform] = Field(default_factory=dict, max_length=96)
    overlays: list[Layer] = Field(default_factory=list, max_length=24)
    objects: dict[ID, ObjectStyle] = Field(default_factory=dict, max_length=320)
    motion: Motion | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        result = handler(self)
        if not self.objects:
            result.pop("objects", None)
        if self.motion is None:
            result.pop("motion", None)
        return result

    def validate_revision(self, timeline: Timeline) -> None:
        clip_ids = {clip.id for track in timeline.tracks if track.kind == "video" for clip in track.clips}
        cue_ids = {cue.id for track in timeline.tracks for cue in track.cues}
        if self.transforms.keys() - (clip_ids | cue_ids):
            raise ValueError("Composition transforms must reference existing picture clips or captions")
        ids = {item.id for track in timeline.tracks for item in [track, *track.clips, *track.cues]}
        editable = clip_ids | cue_ids
        for item in self.overlays:
            children = item.children if isinstance(item, Group) else []
            if item.end_ms > timeline.duration_ms or any(child.end_ms > item.end_ms - item.start_ms for child in children):
                raise ValueError("Composition layers must fit inside their parent or the saved revision")
            for layer in [item, *children]:
                if layer.id in ids:
                    raise ValueError("Composition and timeline layer IDs must be unique")
                ids.add(layer.id)
                editable.add(layer.id)
                component = getattr(layer, "component", None)
                offset = item.start_ms if layer is not item else 0
                if component and any(not offset + layer.start_ms <= word.time_ms < offset + layer.end_ms
                                     for word in component.words):
                    raise ValueError("Word timing must fit the component's timeline range")
        if self.objects.keys() - editable:
            raise ValueError("Object styles must reference existing editable layers")
        if self.motion:
            self.motion.validate_revision(timeline, self.overlays)


def frame_at(ms: int, fps: int) -> int:
    """First frame at or after an integer-millisecond boundary."""
    return (ms * fps + 999) // 1000


def picture_style(clip, asset: dict, profile: Profile, transform: Transform) -> str:
    """Use the same cropped viewport geometry in the browser and producer."""
    width, height = profile.width, profile.height
    if clip.crop:
        crop = clip.crop
        source_width, source_height = asset["width"], asset["height"]
        fit = max if clip.fit == "cover" else min
        factor = fit(width / (source_width * crop.width), height / (source_height * crop.height))
        media_width, media_height = source_width * factor, source_height * factor
        x = (width - media_width * crop.width) / 2 - media_width * crop.x
        y = (height - media_height * crop.height) / 2 - media_height * crop.y
        inset = [crop.y, max(0, 1 - crop.x - crop.width), max(0, 1 - crop.y - crop.height), crop.x]
        return (f"inset:auto;left:{x:g}px;top:{y:g}px;width:{media_width:g}px;height:{media_height:g}px;"
                f"clip-path:inset({' '.join(f'{value * 100:g}%' for value in inset)});object-fit:fill;"
                f"transform-origin:{width/2-x:g}px {height/2-y:g}px;"
                f"transform:translate({transform.x*width:g}px,{transform.y*height:g}px) "
                f"rotate({transform.rotation:g}deg) scale({transform.scale:g});")
    return ""


@dataclass(frozen=True)
class Compiled:
    html: str
    plan: dict
    document: dict
    profile: Profile
    cues: list
    assets: dict[str, str]


def compile_project(timeline: Timeline, assets: dict, extension: Extension, *, project_id: str, revision: int,
                    preview: bool, start_ms: int | None, end_ms: int | None, max_bytes: int,
                    output: Literal["mp4", "mov", "png-sequence"] = "mp4", browser: bool = False) -> Compiled:
    timeline.check_assets(assets)
    extension.validate_revision(timeline)
    left, right = start_ms or 0, timeline.duration_ms if end_ms is None else end_ms
    if preview and end_ms is None:
        right = min(right, left + 30_000)
    if not 0 <= left < right <= timeline.duration_ms or (not browser and right - left > (60_000 if preview else 300_000)):
        raise ValueError("HyperFrames supports previews up to 60 seconds and exports up to five minutes")
    profile = timeline.profile
    if preview:
        scale = min(1, 640 / max(profile.width, profile.height))
        profile = profile.model_copy(update={axis: max(2, round(getattr(profile, axis) * scale / 2) * 2)
                                             for axis in ("width", "height")})
    width, height, fps = profile.width, profile.height, profile.fps
    if not browser and (width * height > 1920 * 1080 or max(width, height) > 1920):
        raise ValueError("HyperFrames supports output through 1920×1080 or 1080×1920")
    first, last = frame_at(left, fps), frame_at(right, fps)
    if first >= last or (output == "png-sequence" and last - first != 1):
        raise ValueError("Select a range containing an output frame, or exactly one frame for PNG")

    def time(frames):
        whole, nanos = divmod(frames * 1_000_000_000 // fps, 1_000_000_000)
        return f"{whole}.{nanos:09d}"

    def bounds(start, end):
        return max(first, frame_at(start, fps)), min(last, frame_at(end, fps))

    paths, prep, records, markup, animations, warnings = {}, [], [], [], [], []
    selected = {clip.asset_id for track in timeline.active_tracks() for clip in track.clips
                if clip.start_ms < right and clip.end_ms > left}
    selected.update(item.asset_id for layer in extension.overlays
                    for item in (layer.children if isinstance(layer, Group) else [layer])
                    if item.kind == "image" and item.asset_id)
    for index, key in enumerate(sorted(selected)):
        if key not in assets:
            raise ValueError("Composition image must belong to this project")
        suffix = assets[key]["extension"].lower()
        media.safe_input(PurePosixPath("source" + suffix))
        paths[key] = f"source-{index}{suffix}"

    def base_attrs(key, start, end, parent, *, transform, fit="contain", opacity=1):
        index = len(records)
        node = f"layer-{index}"
        records.append({"id": key, "order": index, "frames": [start, end], "transform": transform.model_dump(),
                        "opacity": opacity * transform.opacity, "parent_frame": parent})
        settings = extension.objects.get(key, ObjectStyle())
        order = index if settings.order is None else settings.order
        style = (f"z-index:{order};opacity:{opacity * transform.opacity:g};"
                 f"transform:translate({transform.x * 100:g}%,{transform.y * 100:g}%) "
                 f"rotate({transform.rotation:g}deg) scale({transform.scale:g});object-fit:{fit};")
        if not settings.visible:
            style += "visibility:hidden;"
        if key in extension.objects:
            records[-1]["object_style"] = settings.model_dump(mode="json")
        records[-1]["z_index"] = order
        records[-1]["style"] = style
        return node, (f'id="{node}" class="clip" data-start="{time(start - parent)}" '
                      f'data-duration="{time(end - start)}" data-track-index="{index}" style="{style}')

    def motion(node, mode, start, end):
        if mode != "none" and start < end:
            duration = min(.4, (end - start) / fps)
            elapsed = max(0, (first - start) / fps)
            if elapsed < duration:
                animations.append([node, mode, max(0, start - first) / fps, duration - elapsed, elapsed / duration])

    def object_motion(node, record, mode, start, end, settings):
        delay = frame_at(settings.animation_delay_ms, fps)
        if delay and mode != "none":
            record["animation_start"] = start + delay
        motion(node, mode, start + delay, end)
        return "opacity:0;" if delay and mode != "none" and first < start + delay else ""

    def typography(settings):
        font = {"sans": "'SutraMotion Sans',Arial,sans-serif", "serif": "Georgia,serif",
                "mono": "'Courier New',monospace"}.get(settings.font)
        align = settings.alignment
        justify = {"left": "start", "center": "center", "right": "end"}.get(align)
        return ((f"font-family:{font};" if font else "") +
                (f"text-align:{align};justify-items:{justify};" if align else "") +
                (f"color:{settings.color};" if settings.color else ""))

    for track in timeline.active_tracks():
        for clip in track.clips:
            start, end = bounds(clip.start_ms, clip.end_ms)
            if start >= end:
                continue
            asset = assets[clip.asset_id]
            clip_data = clip.model_dump(mode="json")
            if track.kind == "audio":
                records.append({"id": clip.id, "kind": "audio", "asset_id": clip.asset_id,
                                "frames": [start, end], "audio_stream": clip.audio_stream, "clip": clip_data})
                continue
            if clip.grade or asset.get("color_transfer") in {"smpte2084", "arib-std-b67"}:
                message = f"HyperFrames does not support color grades or HDR on clip {clip.id}"
                if not browser:
                    raise ValueError(message)
                warnings.append(message)
            if max(asset["width"], asset["height"]) > 4096 or asset["width"] * asset["height"] > 4096 * 2160:
                message = "HyperFrames export picture sources are limited to 4K"
                if not browser:
                    raise ValueError(message)
                warnings.append(message)
            # Video trims are evaluated from the original on the output frame clock.
            source_ms = Fraction(clip.source_in_ms) + max(
                0, Fraction(start * 1000, fps) - clip.start_ms) * Fraction(str(clip.speed))
            source = PurePosixPath("/input") / paths[clip.asset_id]
            still = asset["kind"] == "image"
            name = f"picture-{len(records)}." + ("png" if still else "mp4")
            command = ["-v", "error", "-nostdin", *media.safe_input(source), "-threads", "1"]
            if not still:
                command += ["-copyts", "-start_at_zero", "-ss", f"{float(source_ms) / 1000:.9f}", "-noaccurate_seek"]
            command += ["-i", str(source), "-map", f"0:{asset['video_index']}", "-an", "-sn", "-dn"]
            if still:
                command += ["-frames:v", "1", "-threads", "1"]
            else:
                # Keep the frame covering the trim, including when it started before a VFR seek.
                resample = (f"trim=end={seconds(clip.source_out_ms)},settb=1/1000000,"
                            f"setpts=(PTS-{float(source_ms) / 1000:.9f}/TB)/{clip.speed:.9f},"
                            f"fps={fps}:start_time=0:round=up,"
                            f"tpad=stop_mode=clone:stop_duration={time(end-start)},"
                            "pad=ceil(iw/2)*2:ceil(ih/2)*2")
                if clip.hud_cleanup:
                    if browser:
                        message = "FPV HUD cleanup appears in rendered previews and exports. Live uses source footage."
                        if message not in warnings:
                            warnings.append(message)
                    else:
                        resample = ",".join([*hud_filters(clip.hud_cleanup, asset["width"], asset["height"]), resample])
                command += ["-vf", resample, "-frames:v", str(end - start), "-c:v", "libx264",
                            "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", "-threads", "2"]
            if not browser:
                prep.append([*command, "/work/project/" + name])
            transform = extension.transforms.get(clip.id, Transform())
            node, attrs = base_attrs(clip.id, start, end, first, transform=transform, opacity=clip.opacity, fit=clip.fit)
            crop_style = picture_style(clip, asset, profile, transform)
            attrs += crop_style
            records[-1]["style"] += crop_style
            records[-1].update(kind=asset["kind"], asset_id=clip.asset_id, source_ms=str(source_ms), speed=clip.speed,
                               audio_stream=clip.audio_stream if asset["has_audio"] and clip.gain else None,
                               clip=clip_data)
            if extension.motion and clip.id in extension.motion.intermediates:
                records[-1]["intermediate"] = extension.motion.intermediates[clip.id].model_dump()
            if clip.fade_in_ms or clip.fade_out_ms:
                points = [(clip.start_ms, 0 if clip.fade_in_ms else 1),
                          (clip.start_ms + clip.fade_in_ms, 1),
                          (clip.end_ms - clip.fade_out_ms, 1), (clip.end_ms, 0 if clip.fade_out_ms else 1)]
                alpha = clip.opacity * transform.opacity
                origin = Fraction(first * 1000, fps)
                for (a, x), (b, y) in pairwise(points):
                    begin, stop = max(origin, a), min(Fraction(last * 1000, fps), b)
                    if stop <= begin or b <= a or x == y:
                        continue
                    value = x + (y - x) * (begin - a) / (b - a)
                    target = x + (y - x) * (stop - a) / (b - a)
                    animations.append([node, "opacity", float((begin - origin) / 1000),
                                       float((stop - begin) / 1000), [float(value * alpha), float(target * alpha)]])
            opening = f'{attrs}" src="{name}"'
            markup.append(f'<img {opening}>' if still else f'<video {opening} muted playsinline></video>')

    def graphic(layer, offset=0, parent=first, parent_id=None):
        start, end = bounds(layer.start_ms + offset, layer.end_ms + offset)
        if start >= end:
            return ""
        node, attrs = base_attrs(layer.id, start, end, parent, transform=layer.transform)
        record = records[-1]
        settings = extension.objects.get(layer.id, ObjectStyle())
        animation = settings.animation or layer.animation
        record.update(kind=layer.kind, animation=animation, parent_id=parent_id)
        waiting = object_motion(node, record, animation, frame_at(layer.start_ms + offset, fps),
                                frame_at(layer.end_ms + offset, fps), settings)
        if isinstance(layer, Group):
            children = "".join(graphic(child, layer.start_ms + offset, start, layer.id) for child in layer.children)
            return (f'<div {attrs}" data-composition-id="{node}" data-width="{width}" data-height="{height}">'
                    f'<div class="group-art" style="{waiting}">{children}</div></div>')
        records[-1].update(layer=layer.model_dump())
        layout = (f'width:{layer.width * 100:g}%;height:{layer.height * 100:g}%;color:{layer.color};'
                  f'font-size:{max(12, round(height * (settings.font_scale or layer.font_scale)))}px;')
        if layer.kind == "text":
            layout += typography(settings)
            content = escape(layer.text)
        elif layer.kind == "image":
            asset = assets[layer.asset_id]
            if asset["kind"] != "image":
                raise ValueError("Composition images require an imported still image")
            name = f"object-{record['order']}.png"
            if not browser:
                source = PurePosixPath("/input") / paths[layer.asset_id]
                prep.append(["-v", "error", "-nostdin", *media.safe_input(source), "-threads", "1", "-i",
                             str(source), "-frames:v", "1", "-threads", "1", "/work/project/" + name])
            record["image_asset_id"] = layer.asset_id
            content = f'<img src="{name}" alt="" style="width:100%;height:100%;object-fit:contain">'
        elif layer.kind == "svg":
            layout += typography(settings)
            content = (f'<svg viewBox="0 0 100 40" width="100%" height="100%" fill="currentColor"'
                       f' aria-hidden="true">{SVG_SHAPES[layer.shape]}</svg>')
            record["svg"] = content
        elif layer.kind == "component":
            content = svg(layer.component)
            record["svg"] = content
        else:
            layout += f'background:{settings.color or layer.color};border-radius:{50 if layer.shape == "ellipse" else 3}%;'
            content = ""
        record["art_style"] = layout
        return f'<div {attrs}"><div class="art" style="{layout}{waiting}">{content}</div></div>'

    markup.extend(graphic(layer) for layer in extension.overlays)
    cues = [cue for track in timeline.active_tracks() for cue in track.cues if cue.end_ms > left and cue.start_ms < right]
    for cue in cues:
        start, end = bounds(cue.start_ms, cue.end_ms)
        if start < end:
            settings = extension.objects.get(cue.id, ObjectStyle())
            node, attrs = base_attrs(cue.id, start, end, first, transform=extension.transforms.get(cue.id, Transform()))
            animation = settings.animation or extension.caption_animation
            layout = typography(settings)
            if settings.font_scale:
                layout += f"font-size:{round(height * settings.font_scale)}px;"
            records[-1].update(kind="caption", text=cue.text, animation=animation, art_style=layout)
            waiting = object_motion(node, records[-1], animation, frame_at(cue.start_ms, fps),
                                    frame_at(cue.end_ms, fps), settings)
            markup.append(f'<div {attrs}"><div class="art caption" style="{layout}{waiting}">{escape(cue.text)}</div></div>')

    # Reuse SutraMotion mixing, gain, audio streams, retiming and fade semantics.
    audio = False
    if output == "mp4" and not browser:
        args, graph, audio = compile_graph(timeline, assets, lambda asset: PurePosixPath("/input") / paths[asset["id"]],
                                           profile, left, right, False, audio_only=True, motion=extension.motion)
        if audio:
            prep.append([*args, "-filter_complex", graph, "-map", "[aout]", "-c:a", "pcm_s16le", "/work/mix.wav"])
    background = extension.background if output == "mp4" else "none"
    script = json.dumps(animations, separators=(",", ":"))
    has_motion = extension.motion is not None or any(record["kind"] == "component" for record in records)
    content = "".join(markup)
    motion_script = ""
    if extension.motion:
        order = {record["id"]: record["z_index"] for record in records if "z_index" in record}
        if any(transition.duration_ms and transition.outgoing in order and transition.incoming in order and
               order[transition.outgoing] >= order[transition.incoming] for transition in extension.motion.transitions):
            raise ValueError("The incoming transition clip must be stacked above the outgoing clip")
        if output == "mov" and any(track.target == "__background" for track in extension.motion.tracks):
            raise ValueError("Transparent export requires disabling the animated background")
    if has_motion and not browser:
        content = f'<div id="motion-camera" style="position:absolute;inset:0">{content}</div>'
        payload = json.dumps({"motion": extension.motion.model_dump(mode="json") if extension.motion else None,
                              "records": records}, separators=(",", ":")).replace("<", "\\u003c")
        evaluator = MOTION_SCRIPT.read_text(encoding="utf-8").removeprefix("﻿").replace(
            "export const MotionEvaluator", "const MotionEvaluator", 1)
        motion_script = f"""
{evaluator}
const visual = {payload};
const compiledMotion = MotionEvaluator.compile(visual.motion);
const root = document.getElementById("root");
const camera = document.getElementById("motion-camera");
const dimensions = {{width:{width}, height:{height}, fps:{fps}}};
const layers = visual.records.map(layer => {{
    const element = document.getElementById("layer-" + layer.order);
    return [layer, element, element?.querySelector(":scope > .art, :scope > .group-art")];
}});
let clockValue = 0;
const clock = {{get value() {{return clockValue;}}, set value(next) {{clockValue = next; updateMotion();}}}};
const updateMotion = () => {{
    const frame = Math.round(clock.value * {fps}) + {first};
    const time = frame * 1000 / {fps};
    MotionEvaluator.camera(compiledMotion, camera, root, time, dimensions);
    for (const [record, element, art] of layers) {{
        if (element && record.frames[0] <= frame && frame < record.frames[1])
            MotionEvaluator.layer(compiledMotion, record, element, art, time, dimensions);
    }}
}};
tl.to(clock, {{value:{time(last-first)},duration:{time(last-first)},ease:"none"}}, 0);
updateMotion();
"""
    html = f"""<!doctype html><html lang="en"><meta charset="utf-8">
<style>
@font-face{{font-family:SutraMotion Sans;src:url("local-bold.ttf") format("truetype");font-weight:700}}
*{{box-sizing:border-box}} body{{margin:0;overflow:hidden;font-family:"SutraMotion Sans",sans-serif;background:{background}}}
#root{{position:relative;width:{width}px;height:{height}px;overflow:hidden;isolation:isolate;background:{background}}}
.clip{{position:absolute;inset:0;width:100%;height:100%;display:grid;place-items:center}}
.art{{display:grid;place-items:center;text-align:center;white-space:pre-line;overflow:hidden;font-weight:700}}
.group-art{{position:absolute;inset:0}}
.caption{{position:absolute;bottom:10%;max-width:82%;padding:.25em .5em;color:white;background:#000b;
font-size:{round(height * .049)}px;line-height:1.16}}
</style>
<div id="root" data-composition-id="root" data-start="0" data-duration="{time(last-first)}"
 data-width="{width}" data-height="{height}">{content}</div>
<script src="gsap.min.js"></script><script>
window.__timelines = window.__timelines || {{}};
const tl = gsap.timeline({{paused:true}});
tl.to({{}}, {{duration:{time(last-first)}}}, 0);
for (const [id, mode, at, duration, value] of {script}) {{
    const layer = document.getElementById(id);
    if (mode === "opacity") {{
        tl.fromTo(layer, {{opacity:value[0]}}, {{opacity:value[1],duration,ease:"none",immediateRender:false}},at);
    }} else {{
        const art = layer.querySelector(":scope > .art, :scope > .group-art");
        if (art) tl.fromTo(art, {{opacity:value,y:mode==="rise" ? 24*(1-value) : 0}},
            {{opacity:1,y:0,duration,ease:"none",immediateRender:false}},at);
    }}
}}
{motion_script}
window.__timelines.root = tl;
</script></html>"""
    document = {"composition_id": extension.id, "schema_version": extension.schema_version,
                "project_id": project_id, "revision": revision, "profile": profile.model_dump(),
                "duration_frames": last - first, "frame_range": [first, last], "range_ms": [left, right],
                "renderer": {"id": "hyperframes", "version": VERSION, "requirements": ["isolated-cpu", "sdr"]},
                "assets": {key: assets[key]["sha256"] for key in paths}, "layers": records,
                "extension": extension.model_dump(mode="json"), "warnings": warnings}
    return Compiled(html, {"format": output, "preview": preview, "width": width, "height": height, "fps": fps,
                           "audio": audio, "maxBytes": max_bytes, "prepare": prep}, document, profile, cues, paths)

"""Compose existing presenter renders on a solid background."""
from __future__ import annotations

import re
from pathlib import Path

from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services.presenter_profiles import clone_database, rendered_asset


def output_path(root: Path, job_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", job_id):
        raise ValueError("Invalid composition job ID")
    return root / "data" / "presenter-output" / (job_id + ".mp4")


def render(root: Path, job_id: str, request: dict) -> Path:
    layout = request.get("layout")
    color = request.get("color", "#21162e")
    if layout not in {"full", "side", "bubble"} or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ValueError("Choose a supported layout and six-digit background color")
    source = rendered_asset(clone_database(), request.get("asset_id", ""))
    result = output_path(root, job_id)
    compose(source, result, layout, color)
    return result


def compose(source: Path, result: Path, layout: str, color: str, *, background: Path | None = None,
            portrait: bool = False, editor: bool = False, key_color: str | None = None,
            logo: Path | None = None) -> None:
    if layout not in {"full", "side", "bubble", "off"} or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ValueError("Invalid presenter layout or background color")
    if key_color is not None and not re.fullmatch(r"#[0-9a-fA-F]{6}", key_color):
        raise ValueError("Invalid background removal color")
    result.parent.mkdir(parents=True, exist_ok=True)
    pending = result.with_name(result.stem + ".partial.mp4")
    width, height = (720, 1280) if portrait else (1280, 720)
    bg = "0x" + color[1:]
    if layout == "full":
        size, position = f"{width}:{height}", "(W-w)/2:(H-h)/2"
    elif layout == "side":
        size, position = f"{width // 2 - 32}:{height - 36}", "W-w-18:(H-h)/2"
    else:
        size, position = "300:300", "W-w-35:H-h-35"
    inputs = ["-i", str(source)]
    if background:
        options = ["-loop", "1"] if background.suffix == ".png" else ["-stream_loop", "-1"]
        inputs += [*options, "-i", str(background)]
        backdrop = (f"[1:v]fps=30,scale={width}:{height}:force_original_aspect_ratio=increase,"
                    f"crop={width}:{height},setsar=1[bg]")
    else:
        backdrop = f"color=c={bg}:s={width}x{height}:r=30[bg]"
    if layout == "bubble":
        video = ("scale=300:300:force_original_aspect_ratio=increase,crop=300:300,setsar=1,format=rgba,"
                 "geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='if(lte((X-150)*(X-150)+(Y-150)*(Y-150),22500),alpha(X,Y),0)'")
    else:
        video = f"scale={size}:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1"
    if key_color:
        video = f"format=rgba,colorkey=0x{key_color[1:]}:0.18:0.06,{video}"
    if layout == "off":
        video = "format=rgba,colorchannelmixer=aa=0"
        position = "0:0"
    graph = f"{backdrop};[0:v]{video}[presenter];[bg][presenter]overlay={position}:shortest=1"
    if logo:
        logo_input = 2 if background else 1
        inputs += ["-loop", "1", "-i", str(logo)]
        graph += (f"[scene];[{logo_input}:v]scale=144:96:force_original_aspect_ratio=decrease[logo];"
                  "[scene][logo]overlay=24:24:shortest=1")
    graph += ",format=yuv420p[v]"
    try:
        audio = ["-map", "0:a:0", "-ac", "2", "-ar", "48000"] if editor else ["-map", "0:a:0?"]
        run_ffmpeg([*inputs, "-filter_complex_threads", "2", "-filter_complex", graph, "-map", "[v]", *audio,
                    "-c:v", "libx264", "-preset", "fast", "-c:a", "aac", "-r", "30",
                    "-metadata", "comment=AI-generated presenter video", "-movflags", "+faststart", str(pending)],
                   timeout=1800)
        pending.replace(result)
    finally:
        pending.unlink(missing_ok=True)

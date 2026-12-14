"""Build the offline visual gallery with the production scene renderers."""
from __future__ import annotations

import argparse
import json
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import perf_counter

from PIL import Image

from sutramotion.compile.planner import MathDiagram
from sutramotion.engine.hashing import file_sha256, stable_hash
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.models.cuemap import CueMap
from sutramotion.models.motion_style import STYLES
from sutramotion.motion_engine import render as programmable
from sutramotion.motion_engine.contracts import Direction, Manifest, StyleRef
from sutramotion.motion_engine.registry import styles
from sutramotion.motion_engine.timeline import compile_scene
from sutramotion.nodes import film_graphics, math_graphics, three_film, visual
from sutramotion.nodes.three_looks import LOOKS, VERSION

ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / "web/assets/gallery/v1"
PREVIEW_VERSION = 1  # Increment when changing the sample encoding or rendering options below.
FRAMES = 72
FORMAT = {"width": 640, "height": 360, "safe": {"left": 28, "right": 28, "top": 20, "bottom": 20}}
TIMING = CueMap(scene_id="signal", total_frames=FRAMES, cues={"establish": {"start": 0, "end": 30},
                "explain": {"start": 30, "end": FRAMES}}, segments=[
    {"id": "a", "cue": "establish", "start": 0, "frames": 30, "samples": 48000},
    {"id": "b", "cue": "explain", "start": 30, "frames": FRAMES - 30, "samples": (FRAMES - 30) * 1600},
])
SCENE = {"id": "signal", "title": "Follow the signal", "template": "Explainer", "avatar_mode": "off",
         "segments": [{"display_text": "A pulse moves through the circuit.", "cue": "establish"},
                      {"display_text": "The signal reaches the receiver.", "cue": "explain"}],
         "params": {"cards": ["Source", "Switch", "Receiver"], "illustration": "path"}}

DIAGRAMS = {
    "swiss": ("From idea to edition", "flow", ["Idea", "Edit", "Print"]),
    "whiteboard": ("Sort the observations", "groups", ["Set A", "Set B", "Set C"]),
    "neon": ("Route a signal", "routes", ["Input", "Router", "A", "B", "C"]),
    "soft_shapes": ("Build up a stack", "stack", ["Base", "Core", "Top"]),
    "ink": ("Trace the decision", "fork", ["Question", "Observe", "Compare", "Verify"]),
    "blueprint": ("Map the connections", "grid", ["Source", "Gate", "Relay", "Output"]),
    "paper_cut": ("How a pattern grows", "groups", ["Seed", "Repeat", "Cluster"]),
    "pixel": ("Encode a command", "tokens", ["Move", "Jump", "Land"]),
    "platformer": ("Compare jump heights", "bars", ["Small", "Medium", "High"]),
    "math_dark": ("Rotate a vector", "rotation", ["x-axis", "y-axis", "Vector"]),
}


def explainer_scene(preset):
    title, kind, labels = DIAGRAMS[preset]
    diagram = MathDiagram(kind=kind, labels=labels, details=["Data", "Clock", "Sync"] if kind == "routes" else None,
                          values=[1, 2, 4] if kind == "bars" else None)
    return {**SCENE, "title": title, "params": {"cards": labels[:4], "illustration": "path",
            "math_diagram": diagram.model_dump(exclude_none=True)}}


def publish(source: Path, target: Path) -> None:
    with NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as pending:
        temporary = Path(pending.name)
    try:
        shutil.copyfile(source, temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def generate(sample, previous):
    engine, preset, edition = sample
    name = "-".join(sample).rstrip("-")
    scene = SCENE if engine == "programmable" else explainer_scene(preset)
    if engine == "classic":
        renderer = [file_sha256(Path(module.__file__)) for module in (visual, film_graphics, math_graphics)]
    elif engine == "threejs":
        renderer = [three_film.fingerprint(), file_sha256(Path(three_film.__file__)), film_graphics.PALETTES[preset]]
    else:
        renderer = programmable.fingerprint()
    key = stable_hash([PREVIEW_VERSION, renderer, sample, scene, FORMAT, TIMING.model_dump(mode="json"),
                       LOOKS[VERSION][preset] if edition == "enhanced" else None])
    stamp = {"engine": engine, "style": preset, "edition": edition or "standard", "fingerprint": key}
    thumb = DESTINATION / f"{name}.webp"
    clip = DESTINATION / f"{name}.mp4"
    cached = previous.get(name, {})
    if cached.get("fingerprint") == key and all(
        path.is_file() and file_sha256(path) == cached.get("files", {}).get(path.suffix[1:]) for path in (thumb, clip)
    ):
        return name, cached
    start = perf_counter()
    with TemporaryDirectory(prefix="gallery-") as directory:
        output = Path(directory) / "scene.mp4"
        fmt = {**FORMAT, "motion_style": {"preset": preset}}
        if engine == "classic":
            visual.render_scene(scene, scene["title"], fmt, FRAMES, output, False, cuemap=TIMING)
        elif engine == "threejs":
            if edition == "enhanced":
                fmt["three_look"] = VERSION
            labels = scene["params"]["math_diagram"]["labels"]
            three_film.render(scene, fmt, TIMING, output, False, device="cpu",
                              item_marks=[2 + round(i * 48 / (len(labels) - 1)) for i in range(len(labels))])
        else:
            manifest = Manifest(direction=Direction(style=StyleRef(id=preset, version=edition), camera="drift"),
                                device="cpu")
            plan = compile_scene(scene, manifest, TIMING, [], FORMAT, draft=False, avatar=False)
            programmable.render(plan, output, FORMAT)
        with Image.open(output.with_suffix(".png")) as still:
            still.resize((480, 270), Image.Resampling.LANCZOS).convert("RGB").save(
                output.with_suffix(".webp"), quality=83, method=6)
        compressed = output.with_name("sample.mp4")
        run_ffmpeg(["-i", str(output), "-vf", "fps=20,scale=480:270:flags=lanczos", "-an",
                    "-c:v", "libx264", "-crf", "24", "-preset", "fast", "-threads", "2",
                    "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(compressed)], timeout=30)
        publish(output.with_suffix(".webp"), thumb)
        publish(compressed, clip)
    print(f"{name}: {perf_counter() - start:.1f}s, {thumb.stat().st_size:,} + {clip.stat().st_size:,} bytes",
          flush=True)
    return name, {**stamp, "files": {path.suffix[1:]: file_sha256(path) for path in (thumb, clip)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", default=2, type=int, choices=(1, 2, 3, 4))
    parser.add_argument("--engine", choices=("classic", "threejs", "programmable"))
    args = parser.parse_args()
    DESTINATION.mkdir(parents=True, exist_ok=True)
    manifest = DESTINATION / "manifest.json"
    previous = json.loads(manifest.read_text(encoding="utf-8")) if manifest.is_file() else {}
    samples = [("classic", preset, "") for preset in STYLES]
    samples += [("threejs", preset, edition) for preset in STYLES for edition in ("legacy", "enhanced")]
    samples += [("programmable", preset, version) for preset, version in styles()]
    if args.engine:
        samples = [sample for sample in samples if sample[0] == args.engine]
    # Commit each completed sample so a failed or interrupted run can resume.
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for name, stamp in pool.map(lambda sample: generate(sample, previous), samples):
            if previous.get(name) != stamp:
                previous[name] = stamp
                pending = manifest.with_suffix(".tmp")
                pending.write_text(json.dumps(previous, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                pending.replace(manifest)


if __name__ == "__main__":
    main()

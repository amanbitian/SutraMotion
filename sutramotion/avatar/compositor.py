from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from ruamel.yaml import YAML

from sutramotion.avatar.motion import motion_timeline
from sutramotion.jobs.cancellation import checkpoint
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.util.paths import rooted_path


def render_avatar(rig_path: Path, visemes: list[str], scene_id: str, expression: str,
                  out: Path, scale: float = 0.5) -> None:
    doc = YAML(typ="safe").load((rig_path / "rig.yaml").read_text(encoding="utf-8"))
    width, height = doc["canvas"]
    size = max(2, int(width * scale) // 2 * 2), max(2, int(height * scale) // 2 * 2)
    brows = doc["expressions"][expression]["brows"]
    images = {}
    frames = {}
    out.parent.mkdir(parents=True, exist_ok=True)

    def layer(name: str) -> Image.Image:
        if name not in images:
            with Image.open(rooted_path(rig_path, name)) as source:
                images[name] = source.convert("RGBA").resize(size, Image.Resampling.LANCZOS)
        return images[name]

    with TemporaryDirectory(prefix=".avatar-", dir=out.parent) as directory:
        folder = Path(directory)
        motion = motion_timeline(scene_id, len(visemes))
        for index, (shape, movement) in enumerate(zip(visemes, motion)):
            checkpoint()
            eyes = movement["eyes"]
            key = eyes, shape
            if key not in frames:
                canvas = Image.new("RGBA", size)
                states = {"eyes": eyes, "brows": brows, "mouth": shape}
                for item in doc["layers"]:
                    name = item.get("file")
                    if name is None:
                        category = item["set"]
                        name = f"{category}_{states[category]}.png"
                    canvas.alpha_composite(layer(name))
                source = folder / f"{eyes}-{shape}.png"
                canvas.save(source)
                frames[key] = source
            (folder / f"frame-{index:06d}.png").hardlink_to(frames[key])
        run_ffmpeg(["-framerate", "30", "-i", str(folder / "frame-%06d.png"), "-an",
                    "-c:v", "ffv1", "-pix_fmt", "bgra", "-threads", "2", str(out)])

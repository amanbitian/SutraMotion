"""Create original illustrative sources for local executable-skill verification."""
from __future__ import annotations

import argparse
import math
import random
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

PALETTES = {
    "portrait": ("#162635", "#29485a", "#99d8c6"),
    "aerial": ("#152734", "#225751", "#d8a66e"),
    "software": ("#202c48", "#5661af", "#8ae6d5"),
    "paper": ("#73666c", "#c58f82", "#f5d49a"),
    "anime": ("#242944", "#60558b", "#eac09d"),
}


def art(kind: str, take: int, frame: int) -> Image.Image:
    dark, mid, bright = PALETTES[kind]
    image = Image.new("RGB", (640, 360), dark)
    draw = ImageDraw.Draw(image)
    sway = math.sin(frame / 12 + take) * 6
    if kind in {"portrait", "anime"}:
        draw.rectangle((323, 0, 640, 360), fill=mid)
        for x in range(360, 640, 40):
            draw.line((x, 0, x, 360), fill=dark, width=1)
        draw.ellipse((370, 35, 531, 196), fill=bright)
        x = 370 + 30 * take + sway
        draw.rounded_rectangle((x - 93, 220, x + 95, 410), radius=83, fill="#303d5c")
        draw.rounded_rectangle((x - 43, 90, x + 39, 212), radius=37, fill="#c58a72")
        draw.pieslice((x - 51, 78, x + 50, 167), 173, 342, fill="#171d2d")
        draw.line((x + 10, 147, x + 22, 147), fill=dark, width=3)
        draw.ellipse((x + 10, 179, x + 25, 183 + abs(sway)), fill="#633e46")
        if kind == "portrait":
            draw.line((x + 113, 365, x + 65, 243), fill="#111a25", width=6)
            draw.rounded_rectangle((x + 43, 193, x + 76, 249), radius=14, fill="#111a25")
    elif kind == "software":
        draw.rounded_rectangle((85, 93, 595, 320), radius=14, fill="#e3eafd")
        draw.rounded_rectangle((85, 93, 595, 119), radius=12, fill=mid)
        draw.rectangle((85, 130, 185, 318), fill="#ccd5f0")
        for index in range(4):
            y = 145 + 34 * index
            draw.rounded_rectangle((99, y, 171, y + 16), radius=5, fill=mid if index == take + 1 else "#a6afd5")
            draw.rounded_rectangle((220, y, 535, y + 22), radius=4, fill="#bbc7ec")
            draw.rounded_rectangle((220, y, 255 + 58 * index, y + 22), radius=4, fill=mid)
        x, y = 230 + frame * 4, 204 + sway
        draw.polygon(((x, y), (x + 7, y + 28), (x + 13, y + 17), (x + 25, y + 16)), fill=dark)
    elif kind == "aerial":
        for index in range(6):
            y = 115 + index * 39 + sway
            points = [(x - 80, y - 44 * math.sin(x / 110 + index + take)) for x in range(0, 820, 40)]
            draw.polygon([*points, (740, 360), (-80, 360)], fill=mid if index % 2 else "#376960")
        bend = math.sin(frame / 21 + take) * 95
        draw.polygon(((301, 125), (311, 125), (358 + bend, 277), (470 + bend, 360), (383 + bend, 360),
                      (306 + bend, 264)), fill=bright)
        rng = random.Random(take)
        for _ in range(54):
            x, y = rng.randrange(620), rng.randrange(147, 347)
            if x > 435 or x < 230:
                draw.ellipse((x, y, x + y / 57, y + y / 77), fill=dark)
        angle = sway * (1 if take == 0 else 2.5)
        image = image.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=dark)
    else:
        draw.polygon(((30, 300), (208, 53), (425, 53), (559, 294)), fill=mid)
        for index in range(4):
            y = 95 + index * 26
            x = 293 + index * 14 + sway * index
            draw.rounded_rectangle((x, y, x + 226, y + 132), radius=11, fill=bright if index % 2 else "#e8c5b0",
                                   outline=dark, width=2)
            draw.line((x + 26, y + 32, x + 154, y + 32), fill=dark, width=3)
            draw.line((x + 26, y + 50, x + 188, y + 50), fill=dark, width=2)
    return image


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    for kind in PALETTES:
        destination = args.directory / kind
        destination.mkdir(parents=True, exist_ok=True)
        for take in range(2):
            with TemporaryDirectory(dir=destination) as temporary:
                frames = Path(temporary)
                for frame in range(65):
                    art(kind, take, frame).save(frames / f"{frame:03d}.png")
                subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-framerate", "25", "-i",
                                str(frames / "%03d.png"), "-f", "lavfi", "-i",
                                f"sine=frequency={220 + take * 90}:sample_rate=48000:duration=2.6",
                                "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                                "-movflags", "+faststart", str(destination / f"take-{take}.mp4")], check=True)


if __name__ == "__main__":
    main()

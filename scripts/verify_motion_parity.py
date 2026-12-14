"""Compare captured editor frames with the rendered motion fixture."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from sutramotion.media.ffmpeg import _binary

FRAMES = (4, 10, 20, 25, 30, 40)
WIDTH, HEIGHT = 320, 180


def chart_bounds(frame):
    red, green, blue = frame.transpose(2, 0, 1)
    ys, xs = np.where((red < 132) & (green > 156) & (blue > 110))
    return [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()), int(xs.size)] if len(xs) >= 32 else None


def verify(folder: Path):
    decoded = subprocess.check_output([_binary("ffmpeg"), "-v", "error", "-i", str(folder / "motion.mp4"),
                                      "-pix_fmt", "rgb24", "-threads", "1", "-f", "rawvideo", "-"])
    export = np.frombuffer(decoded, dtype=np.uint8).reshape(-1, HEIGHT, WIDTH, 3).astype(np.int16)
    assert len(export) == 50
    report = {"frames": {}, "audio": json.loads((folder / "audio-metrics.json").read_text(encoding="utf-8"))}
    sheet = Image.new("RGB", (2 * WIDTH, (HEIGHT + 20) * len(FRAMES)), "#201727")
    draw = ImageDraw.Draw(sheet)
    for index, frame in enumerate(FRAMES):
        with Image.open(folder / f"live-{frame}.png") as still:
            assert WIDTH <= still.width <= WIDTH + 1 and HEIGHT <= still.height <= HEIGHT + 1
            live = np.asarray(still.convert("RGB"))[:HEIGHT, :WIDTH].astype(np.int16)
        reference = export[frame]
        diff = np.abs(live - reference)
        live_chart, export_chart = chart_bounds(live), chart_bounds(reference)
        assert bool(live_chart) == bool(export_chart), (frame, live_chart, export_chart)
        if live_chart:
            assert max(abs(a - b) for a, b in zip(live_chart[:4], export_chart[:4], strict=True)) <= 8
            assert abs(live_chart[4] - export_chart[4]) <= max(150, live_chart[4] * .14)
        pixel_a, pixel_b = live[170, 172], reference[170, 172]
        assert np.max(np.abs(pixel_a - pixel_b)) <= 12
        mean, percentile = float(diff.mean()), float(np.quantile(diff, .95))
        assert mean <= 7.0 and percentile <= 16, (frame, mean, percentile)
        report["frames"][str(frame)] = {
            "timeline_ms": frame * 40, "mean_absolute_rgb": round(mean, 3), "p95_absolute_rgb": percentile,
            "live_chart": live_chart, "export_chart": export_chart,
            "live_dissolve_sample": pixel_a.tolist(), "export_dissolve_sample": pixel_b.tolist(),
        }
        top = index * (HEIGHT + 20)
        draw.text((8, top + 4), f"Live · {frame * 40} ms", fill="white")
        draw.text((WIDTH + 8, top + 4), f"HyperFrames MP4 · {frame * 40} ms", fill="white")
        sheet.paste(Image.fromarray(live.astype(np.uint8)), (0, top + 20))
        sheet.paste(Image.fromarray(reference.astype(np.uint8)), (WIDTH, top + 20))
    assert .21 <= report["audio"]["gain_ratio"] <= .29 and .16 <= report["audio"]["duck_ratio"] <= .25
    sheet.save(folder / "motion-parity.webp", quality=86)
    (folder / "parity.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Verified {len(FRAMES)} frames, chart bounds, dissolve samples and audio envelopes")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))

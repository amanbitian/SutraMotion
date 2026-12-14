"""Compare rendered video with browser captures from the live composition fixture."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from sutramotion.media.ffmpeg import _binary

FRAMES = (0, 1, 5, 9, 15, 19, 20, 21, 22, 23, 27, 33, 37)
FLASH = {0, 1, 19, 20, 23, 27, 37}


def decode(path, *args):
    return subprocess.check_output([_binary("ffmpeg"), "-v", "error", "-nostdin", "-i", str(path), *args, "-"])


def bounds(mask, origin=(0, 0)):
    y, x = np.where(mask)
    if x.size == 0:
        return None
    return [int(x.min() + origin[0]), int(y.min() + origin[1]),
            int(x.max() + origin[0]), int(y.max() + origin[1])]


def rgb_region(image, rect):
    x, y, right, bottom = rect
    return image[y:bottom, x:right].transpose(2, 0, 1)


def verify_position(name, actual, reference, tolerance):
    assert actual and reference, (name, actual, reference)
    assert max(abs(a - b) for a, b in zip(actual, reference, strict=True)) <= tolerance, (name, actual, reference)
    return {"live": actual, "export": reference}


def text_box(image, background, rect):
    difference = rgb_region(image, rect)[0] - rgb_region(background, rect)[0]
    return bounds(difference > max(28, float(difference.max()) * .72), rect)


def audio_edges(path):
    audio = np.frombuffer(decode(path, "-vn", "-ac", "1", "-ar", "48000", "-f", "f32le"), dtype="<f4")
    assert abs(len(audio) / 48 - 1800) <= 20
    edges = []
    audible = False
    for start in range(0, len(audio) - 480, 480):
        active = bool(np.sqrt(np.mean(audio[start:start + 480] ** 2)) > .015)
        if audible != active:
            edges.append(start / 48)
            audible = active
    expected = [276.8, 420.8, 940, 1120, 1620, 1760]
    errors = [round(observed - target, 1) for observed, target in zip(edges, expected, strict=True)]
    assert max(map(abs, errors)) <= 20, (edges, expected)
    return {"expected_ms": expected, "measured_ms": edges, "error_ms": errors}


def verify_live_audio(folder, exported):
    samples = json.loads((folder / "browser-audio.json").read_text(encoding="utf-8"))
    edges, audible = [], False
    for timestamp, peak in samples:
        active = peak > .032
        if audible != active:
            edges.append(timestamp)
            audible = active
    errors = [observed - target for observed, target in zip(edges, exported["measured_ms"], strict=True)]
    assert max(map(abs, errors)) <= 75, (edges, exported, errors)
    return {"samples": len(samples), "measured_ms": edges, "difference_from_export_ms": errors}


def verify(folder):
    output = folder / "export.mp4"
    rgb = decode(output, "-map", "0:v:0", "-pix_fmt", "rgb24", "-f", "rawvideo", "-threads", "1")
    exported = np.frombuffer(rgb, np.uint8).reshape((-1, 180, 320, 3)).astype(np.int16)
    assert len(exported) == 45
    live = {}
    for frame in FRAMES:
        with Image.open(folder / f"live-{frame}.png") as shot:
            assert 320 <= shot.width <= 321 and 180 <= shot.height <= 181
            live[frame] = np.asarray(shot.convert("RGB"), dtype=np.int16)[:180, :320]

    frames = {}
    sheet = Image.new("RGB", (640, len(FRAMES) * 198), "#151520")
    label = ImageDraw.Draw(sheet)
    for row, frame in enumerate(FRAMES):
        actual, reference = live[frame], exported[frame]
        details = {}
        for mode, image in (("live", actual), ("export", reference)):
            red, green, _ = rgb_region(image, (230, 30, 315, 80))
            flash = bounds((red > 160) & (red > 2 * green), (230, 30))
            assert bool(flash) == (frame in FLASH), (frame, mode, flash)
            details[f"{mode}_source_flash"] = flash
        if frame in FLASH:
            verify_position("VFR flash", details["live_source_flash"], details["export_source_flash"], 3)
        if frame in {5, 9, 15, 20, 21, 27}:
            title = frame <= 9
            area = (90, 28, 232, 67) if title else (95, 130, 230, 178)
            baseline = 0 if title else 37
            details["title" if title else "caption"] = verify_position(
                ("title" if title else "caption", frame),
                text_box(actual, live[baseline], area), text_box(reference, exported[baseline], area), 5,
            )
        if frame >= 27:
            area = (43, 70, 262, 110)
            boxes = []
            for image in (actual, reference):
                red, green, blue = rgb_region(image, area)
                boxes.append(bounds((red > 185) & (green < 180) & (green > 110) & (blue < 115), area))
            details["nested_graphics"] = verify_position("nested shapes", *boxes, 3)
        difference = np.abs(actual - reference)
        details.update(mean_abs_rgb=round(float(difference.mean()), 3), p95_abs_rgb=float(np.quantile(difference, .95)))
        assert details["mean_abs_rgb"] <= 7 and details["p95_abs_rgb"] <= 15, (frame, details)
        frames[frame] = details
        for x, mode, image in ((0, "Live", actual), (320, "Export", reference)):
            label.text((x + 7, row * 198 + 3), f"{mode}  |  Frame {frame}  |  {40 * frame} ms", fill="white")
            sheet.paste(Image.fromarray(image.astype(np.uint8)), (x, row * 198 + 18))
    audio = audio_edges(output)
    browser_audio = verify_live_audio(folder, audio)
    selected = decode(folder / "range.mp4", "-map", "0:v:0", "-pix_fmt", "rgb24", "-f", "rawvideo", "-threads", "1")
    ranged = np.frombuffer(selected, np.uint8).reshape((-1, 180, 320, 3)).astype(np.int16)
    assert len(ranged) == 4
    range_geometry = verify_position(
        "title in selected render",
        text_box(live[5], live[0], (90, 28, 232, 67)),
        text_box(ranged[1], exported[0], (90, 28, 232, 67)),
        5,
    )
    sheet.save(folder / "comparison.webp", quality=86)
    report = {"frames": frames, "export_audio": audio, "browser_audio": browser_audio, "selected_range": range_geometry}
    (folder / "parity.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Verified {len(frames)} frames and {len(audio['measured_ms'])} audio edges in the browser and export")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))

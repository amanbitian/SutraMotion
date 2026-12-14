"""Inspect and soften the opening of the approved private DJI edit."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from itertools import pairwise
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from scripts.verify_dji_title import (
    INK,
    PLATE,
    copy_project,
    read,
    rgb_hex,
    run_job,
    title_contrast,
)
from sutramotion.gpu import gateway
from sutramotion.media.ffmpeg import _binary
from sutramotion.services.ai_editor import critic, media
from sutramotion.services.ai_editor.hyperframes.composition import Extension
from sutramotion.services.ai_editor.hyperframes.runtime import render, smoke_test
from sutramotion.services.ai_editor.store import write_json
from sutramotion.services.ai_editor.timeline import Timeline

OPENING_MS = 633
FRAME_COUNT = 19
ENTRANCE_END = 300
GROUP_ID = "phase8-title-entrance"
REGION = (270, 75, 830, 175)


def opening_frames(path):
    raw = subprocess.check_output([_binary("ffmpeg"), "-v", "error", "-nostdin", "-i", str(path), "-vf",
                                   "scale=960:540,format=rgb24", "-frames:v", str(FRAME_COUNT),
                                   "-f", "rawvideo", "-"])
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 540, 960, 3)
    if len(frames) != FRAME_COUNT:
        raise ValueError("Expected nineteen decoded 30 fps opening frames")
    return frames


def color_mask(frame, color, tolerance):
    return np.max(np.abs(frame - rgb_hex(color)), axis=2) <= tolerance


def with_entrance(approved):
    document = approved.model_dump(mode="json")
    overlays = document["composition"]["overlays"]
    title = next(layer for layer in overlays if layer["kind"] == "text" and layer["text"] == "A Coastal Flight")
    backing = next(layer for layer in overlays if layer["id"] == "phase7-title-backing")
    child_ids = {title["id"], backing["id"]}
    tracks = document["composition"]["motion"]["tracks"]
    if any(track["target"] in child_ids and track["property"] == "opacity" for track in tracks):
        raise ValueError("The supplied revision already animates the title opacity")
    start, end = title["start_ms"], title["end_ms"]
    if (start, end) != (backing["start_ms"], backing["end_ms"]):
        raise ValueError("The approved backing must share the title's timing before grouping")
    position = overlays.index(backing)
    children = [{**layer, "start_ms": 0, "end_ms": end - start} for layer in (backing, title)]
    overlays.remove(title)
    overlays[position] = {"id": GROUP_ID, "kind": "composition", "start_ms": start, "end_ms": end, "children": children}
    tracks.append({"target": GROUP_ID, "property": "opacity", "keys": [
        {"time_ms": start, "value": 0.0, "ease": "ease-in-out"},
        {"time_ms": start + ENTRANCE_END, "value": 1.0}]})
    return Timeline.model_validate(document), child_ids


def blend_fraction(frame, clean, solid):
    change = solid - clean
    estimate = np.sum((frame - clean) * change, axis=1) / np.maximum(1, np.sum(change * change, axis=1))
    return round(float(np.clip(np.median(estimate), 0, 1)), 3)


def measure_opening(before, after, clean):
    left, top, right, bottom = REGION
    rows = []
    for index, images in enumerate(zip(before, after, clean, strict=True)):
        old, new, footage = (image[top:bottom, left:right].astype(float) for image in images)
        backing = color_mask(old, PLATE, 10) & (np.max(np.abs(old - footage), axis=2) > 50)
        ink = color_mask(old, INK, 20)
        assert backing.sum() > 1000 and ink.sum() > 500
        plate_alpha = blend_fraction(new[backing], footage[backing], old[backing])
        ink_alpha = blend_fraction(new[ink], footage[ink], old[ink])
        rows.append({"frame": index, "ms": round(index * 1000 / 30, 2),
                     "before_ink_core_pixels": int(ink.sum()), "before_backing_pixels": int(backing.sum()),
                     "after_ink_core_pixels": int(color_mask(new, INK, 20).sum()),
                     "after_backing_pixels": int(color_mask(new, PLATE, 10).sum()),
                     "estimated_backing_opacity": plate_alpha, "estimated_ink_opacity": ink_alpha})
    assert rows[0]["before_ink_core_pixels"] > 1000 and rows[0]["before_backing_pixels"] > 1000
    assert rows[0]["estimated_backing_opacity"] < .05 and rows[0]["estimated_ink_opacity"] < .05
    for field in ("estimated_backing_opacity", "estimated_ink_opacity"):
        assert all(.05 < rows[frame][field] < .96 for frame in (2, 4, 6))
        assert all(row[field] > .94 for row in rows[9:])
        assert all(b[field] >= a[field] - .035 for a, b in pairwise(rows))
    assert all(abs(row["estimated_ink_opacity"] - row["estimated_backing_opacity"]) < .12 for row in rows)
    return rows


def contact_sheet(before, after, destination):
    picks = (0, 3, 6, 9, 12, 16)
    sheet = Image.new("RGB", (1224, 365), "#111b27")
    draw = ImageDraw.Draw(sheet)
    headline = ImageFont.truetype("segoeuib.ttf", 27)
    small = ImageFont.truetype("segoeui.ttf", 16)
    draw.text((24, 20), "A Coastal Flight · Opening frames", fill="#eef4fc", font=headline)
    for row, frames in enumerate((before, after)):
        y = 95 + row * 127
        draw.text((25, y + 35), "Rev 3" if row == 0 else "Rev 4", fill="#bccce0", font=small)
        for column, frame in enumerate(picks):
            x = 96 + column * 182
            tile = Image.fromarray(frames[frame, 58:215, 255:850]).resize((174, 80), Image.Resampling.LANCZOS)
            sheet.paste(tile, (x, y))
            if row == 0:
                draw.text((x, y - 25), f"{round(frame * 1000 / 30)} ms", fill="#bccce0", font=small)
    sheet.save(destination, quality=91)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("phase6", "phase7", "approved-evidence", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--gateway", required=True)
    parser.add_argument("--review-model", required=True)
    args = parser.parse_args()
    previous = read(args.phase7 / "verification.json")
    prior_video = args.phase7 / "private-export.mp4"
    assert media.sha256(prior_video) == previous["mp4_sha256"]
    before = opening_frames(prior_video)
    if not previous["revision"] == 3 or np.sum(color_mask(before[0, 75:175, 270:830].astype(float), INK, 20)) < 1000:
        raise ValueError("No verified abrupt entrance in the supplied revision")
    original_records = read(args.approved_evidence)["sources"]
    originals = {item["sha256"]: args.approved_evidence.parent / "studio/data/ai-editor" / f"asset-{item['id']}.mp4"
                 for item in original_records}
    assert all(media.sha256(path) == digest for digest, path in originals.items())

    destination = args.output.resolve()
    destination.mkdir(parents=True, exist_ok=False)
    studio = destination / "studio"
    studio.mkdir()
    gateway.SETTINGS = studio / "review-gateway.json"
    gateway.save(args.gateway, args.review_model)
    os.environ["SUTRAMOTION_EDITOR_REVIEW_MODEL"] = args.review_model
    project = previous["project_id"]
    lineage = {item["asset_id"]: item for item in read(args.phase6 / "approved-inputs.json")}
    store, actor, assets = copy_project((args.phase7 / "studio/studio.db").resolve(), studio, project, lineage,
                                       expected_revision=3)
    smoke_test(studio)
    approved = Timeline.model_validate(store.get(project, actor)["timeline"])
    fixed, targets = with_entrance(approved)
    saved = store.save(project, actor, 3, fixed, "Phase 8 · Title entrance")
    assert saved["revision"] == 4 and fixed.tracks == approved.tracks and fixed.profile == approved.profile
    write_json(destination / "revision-4.json", saved["timeline"])
    job = run_job(store, project, actor, "render", 4, backend="hyperframes")
    manifest = job["result"]
    assert manifest["full_decode"] and (manifest["width"], manifest["height"], manifest["fps"], manifest["duration_ms"]) == (1920, 1080, 30, 6200)
    corrected = destination / "private-export.mp4"
    shutil.copyfile(store.path(f"job-{job['id']}.mp4"), corrected)
    write_json(destination / "export.json", manifest)

    control = approved.model_dump(mode="json")
    extension = control["composition"]
    extension["overlays"] = [layer for layer in extension["overlays"] if layer["id"] not in targets]
    extension["objects"] = {key: val for key, val in extension["objects"].items() if key not in targets}
    extension["motion"]["tracks"] = [track for track in extension["motion"]["tracks"] if track["target"] not in targets]
    clean_video = destination / "title-free-opening.mp4"
    render(Timeline.model_validate(control), assets, store.asset_path, clean_video, store.path("render-cache/hyperframes"),
           root=studio, project_id=project, revision=4, preview=False, start_ms=0, end_ms=OPENING_MS,
           extension=Extension.model_validate(extension))
    after = opening_frames(corrected)
    trace = measure_opening(before, after, opening_frames(clean_video))
    settled = title_contrast(args.phase6 / "private-export.mp4", corrected, args.phase7 / "title-free-control.png")
    assert settled["after_median_ink_to_backing"] >= previous["contrast"]["after_median_ink_to_backing"] - .25
    write_json(destination / "opening-frames.json", trace)
    contact_sheet(before, after, destination / "private-opening-comparison.webp")

    review = run_job(store, project, actor, "review", 4, source_job_id=job["id"], vision=True,
                     brief="Review the rendered coastal flight for title readability and visible artifacts. "
                           "Report only properties visible in the supplied frames.")
    write_json(destination / "visual-review.json", review["result"])
    opening = critic.review(corrected, studio, {"duration_ms": OPENING_MS},
                            brief="Compare these ordered samples from the opening. Describe the title progression "
                                  "and readability. Base temporal observations only on visible differences between samples.")
    write_json(destination / "opening-visual-review.json", opening)
    assert review["result"]["critic"]["state"] == opening["state"] == "reviewed"
    assert all(media.sha256(path) == digest for digest, path in originals.items())
    write_json(destination / "verification.json", {"project_id": project, "revision": 4,
               "unchanged_originals": True, "mp4_sha256": media.sha256(corrected), "settled_contrast": settled,
               "frame_count": len(trace), "title_and_backing_full_ms": ENTRANCE_END,
               "visual_review": review["result"]["critic"], "opening_visual_review": opening})
    print(json.dumps({"revision": 4, "settled_contrast": settled, "full_review": review["result"]["critic"],
                      "opening_review": opening}, indent=2))


if __name__ == "__main__":
    main()

"""Apply the reviewed title backing to a private copy of the approved DJI project."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
from contextlib import closing
from copy import deepcopy
from pathlib import Path

import numpy as np

from sutramotion.gpu import gateway
from sutramotion.jobs.queue import JobQueue
from sutramotion.jobs.worker import run_loop
from sutramotion.media.ffmpeg import _binary, run_ffmpeg
from sutramotion.services.ai_editor import media
from sutramotion.services.ai_editor.hyperframes.composition import Extension
from sutramotion.services.ai_editor.hyperframes.runtime import capture_frame, smoke_test
from sutramotion.services.ai_editor.jobs import handle
from sutramotion.services.ai_editor.store import Store, write_json
from sutramotion.services.ai_editor.timeline import Timeline

PLATE = "#172532"
INK = "#ffd166"
EDGE_MS = 5700
TITLE_MS = 533


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def copy_project(database, studio, project_id, lineage, *, expected_revision=2):
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as source:
        projects = source.execute("SELECT id,revision,owner_id FROM editor_projects").fetchall()
        if len(projects) != 1 or projects[0][:2] != (project_id, expected_revision):
            raise ValueError(f"Use the isolated verification database containing approved revision {expected_revision}")
        role = source.execute("SELECT role FROM users WHERE id=?", (projects[0][2],)).fetchone()[0]
        actor = {"id": projects[0][2], "role": role}
        with closing(sqlite3.connect(studio / "studio.db")) as target:
            source.backup(target)
    store = Store(studio, JobQueue(studio / "studio.db"))
    with closing(store.queue.connect()) as db:
        assets = store.assets(db, project_id)
    if {key: row["sha256"] for key, row in assets.items()} != {key: row["asset_sha256"] for key, row in lineage.items()}:
        raise ValueError("Project assets differ from the previously approved Phase 6 inputs")
    for asset in assets.values():
        destination = store.asset_path(asset)
        original = database.parent / "data/ai-editor" / destination.name
        if media.sha256(original) != asset["sha256"]:
            raise ValueError("The stored source excerpt has changed")
        shutil.copyfile(original, destination)
        thumbnail = original.with_name(f"thumbnail-{asset['id']}.jpg")
        if thumbnail.is_file():
            shutil.copyfile(thumbnail, destination.with_name(thumbnail.name))
    return store, actor, assets


def title_treatment(timeline):
    fixed = deepcopy(timeline)
    overlays = fixed["composition"]["overlays"]
    position = next(i for i, overlay in enumerate(overlays) if overlay["kind"] == "text"
                    and overlay["text"] == "A Coastal Flight")
    title = overlays[position]
    plate = {**{key: title[key] for key in ("start_ms", "end_ms", "animation", "transform")},
             "id": "phase7-title-backing", "kind": "shape", "shape": "rectangle", "color": PLATE,
             "width": .36, "height": .12}
    overlays.insert(position, plate)
    motion = fixed["composition"]["motion"]
    motion["tracks"].extend([{**track, "target": plate["id"]} for track in motion["tracks"] if track["target"] == title["id"]])
    return Timeline.model_validate(fixed), title["id"]


def run_job(store, project, actor, kind, revision, **options):
    queued = store.enqueue(project, actor, kind, revision, options)

    def execute(row):
        handle(store.root, store.queue, row)

    run_loop(store.queue, execute, stop=lambda: store.queue.get(queued["id"])["state"] not in {"queued", "running"},
             poll_seconds=.01)
    result = store.job(project, actor, queued["id"])
    if result["state"] != "completed":
        raise RuntimeError(result["error"])
    return result


def rgb_frame(path, timestamp):
    data = subprocess.check_output([_binary("ffmpeg"), "-v", "error", "-ss", str(timestamp / 1000), "-i", str(path),
                                    "-vf", "scale=960:540,format=rgb24", "-frames:v", "1", "-f", "rawvideo", "-"])
    return np.frombuffer(data, dtype=np.uint8).reshape(540, 960, 3).astype(float)


def luminance(rgb):
    srgb = np.asarray(rgb) / 255
    linear = np.where(srgb <= .04045, srgb / 12.92, ((srgb + .055) / 1.055) ** 2.4)
    return linear @ np.array([.2126, .7152, .0722])


def rgb_hex(color):
    return np.array([int(color[index:index + 2], 16) for index in (1, 3, 5)])


def contrast(a, b):
    light, dark = np.maximum(a, b), np.minimum(a, b)
    return (light + .05) / (dark + .05)


def edge_gradients(image):
    return np.diff(image[40:500] @ np.array([.2126, .7152, .0722]), axis=1)[:, 575:945]


def edge_check(baseline, corrected, excerpt, original, asset_time, original_time, flat_frame):
    export = edge_gradients(rgb_frame(corrected, EDGE_MS))
    column = np.abs(export).mean(axis=0)
    peak = int(column.argmax())

    def match(path, times):
        candidates = []
        for time in times:
            gradients = edge_gradients(rgb_frame(path, time))
            profile = np.abs(gradients).mean(axis=0)
            correlation = float(np.corrcoef(column, profile)[0, 1])
            row_correlation = float(np.corrcoef(export[:, peak], gradients[:, peak])[0, 1])
            nearby = max(0, peak - 2)
            corresponding_peak = nearby + int(profile[nearby:peak + 3].argmax())
            candidates.append({"timestamp_ms": time, "column_correlation": round(correlation, 4),
                               "edge_row_correlation": round(row_correlation, 4),
                               "edge_x": corresponding_peak + 575, "strongest_region_x": int(profile.argmax()) + 575,
                               "strength_at_export_x": round(float(profile[peak]), 3)})
        return max(candidates, key=lambda item: item["column_correlation"])

    reference = match(original, [original_time + offset for offset in (-33, 0, 33)])
    ingest = match(excerpt, [asset_time + offset for offset in (-33, 0, 33)])
    before = match(baseline, [EDGE_MS])
    flat = np.abs(edge_gradients(rgb_frame(flat_frame, 0))).mean(axis=0)
    result = {"output_ms": EDGE_MS, "analysis_dimensions": [960, 540], "peak_x": peak + 575,
              "corrected_export_strength": round(float(column[peak]), 3), "phase6_export": before,
              "original_dji": reference, "ingested_excerpt": ingest,
              "uniform_input_control": {"strength_at_export_x": round(float(flat[peak]), 3),
                                        "maximum_right_region_strength": round(float(flat.max()), 3)}}
    for row in (before, reference, ingest):
        assert abs(row["edge_x"] - result["peak_x"]) <= 2 and row["column_correlation"] > .93, result
        assert row["edge_row_correlation"] > .85 and row["strength_at_export_x"] > 8, result
    assert column[peak] > 8 and flat.max() < 1, result
    return {**result, "conclusion": "The aligned right-side edge originates in the camera footage."}


def title_contrast(baseline, corrected, clean_frame):
    before = rgb_frame(baseline, TITLE_MS)[80:175, 310:820]
    after = rgb_frame(corrected, TITLE_MS)[80:175, 310:820]
    backdrop = rgb_frame(clean_frame, 0)[80:175, 310:820]
    ink = rgb_hex(INK)
    before_ink = (np.abs(before - ink).max(axis=2) <= 25) & (np.abs(before - backdrop).max(axis=2) > 40)
    after_ink = np.abs(after - ink).max(axis=2) <= 20
    after_plate = np.abs(after - rgb_hex(PLATE)).max(axis=2) <= 10
    assert min(before_ink.sum(), after_ink.sum()) > 500 and after_plate.sum() > 5000
    before_ratios = contrast(luminance(before[before_ink]), luminance(backdrop[before_ink]))
    after_ratio = contrast(np.median(luminance(after[after_ink])), np.median(luminance(after[after_plate])))
    assert after_ratio > max(8, np.median(before_ratios))
    return {"output_ms": TITLE_MS, "before_median_ink_to_picture": round(float(np.median(before_ratios)), 2),
            "after_median_ink_to_backing": round(float(after_ratio), 2),
            "before_ink_pixels": int(before_ink.sum()), "after_ink_pixels": int(after_ink.sum()),
            "backing_pixels": int(after_plate.sum()), "ink": INK, "backing": PLATE}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase6", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--approved-evidence", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--gateway", required=True)
    parser.add_argument("--review-model", required=True)
    args = parser.parse_args()
    destination = args.output.resolve()
    destination.mkdir(parents=True, exist_ok=False)
    studio = destination / "studio"
    studio.mkdir()
    verify = read(args.phase6 / "verification.json")
    project = verify["usage"][0]["video"]
    lineage = {item["asset_id"]: item for item in read(args.phase6 / "approved-inputs.json")}
    baseline = args.phase6 / "private-export.mp4"
    assert media.sha256(baseline) == verify["mp4_sha256"]
    source_records = read(args.approved_evidence)["sources"]
    originals = {row["sha256"]: args.approved_evidence.parent / "studio/data/ai-editor" / f"asset-{row['id']}.mp4"
                 for row in source_records}
    assert all(media.sha256(path) == digest for digest, path in originals.items())
    gateway.SETTINGS = studio / "review-gateway.json"
    gateway.save(args.gateway, args.review_model)
    os.environ["SUTRAMOTION_EDITOR_REVIEW_MODEL"] = args.review_model
    status = gateway.status()
    if not status["connected"] or args.review_model not in {row["id"] for row in status["models"]}:
        raise RuntimeError(status["error"] or "The selected visual reviewer is unavailable")

    store, actor, assets = copy_project(args.database.resolve(strict=True), studio, project, lineage)
    smoke_test(studio)
    approved = store.get(project, actor)["timeline"]
    timeline, title_id = title_treatment(approved)
    assert timeline.model_dump(mode="json")["tracks"] == approved["tracks"]
    saved = store.save(project, actor, 2, timeline, "Phase 7 · Title contrast")
    assert saved["revision"] == 3
    write_json(destination / "revision-3.json", saved["timeline"])
    job = run_job(store, project, actor, "render", 3, backend="hyperframes")
    manifest = job["result"]
    assert manifest["full_decode"] and (manifest["width"], manifest["height"], manifest["fps"], manifest["duration_ms"]) == (1920, 1080, 30, 6200)
    layers = {layer["id"]: layer for layer in manifest["composition"]["layers"]}
    assert layers["phase7-title-backing"]["z_index"] < layers[title_id]["z_index"]
    corrected = destination / "private-export.mp4"
    shutil.copyfile(store.path(f"job-{job['id']}.mp4"), corrected)
    write_json(destination / "export.json", manifest)

    context = {"root": studio, "project_id": project, "revision": 3, "preview": False}
    cache = store.path("render-cache/hyperframes")
    active = next(clip for track in timeline.tracks for clip in track.clips if clip.start_ms <= EDGE_MS < clip.end_ms)
    asset_time = active.source_in_ms + EDGE_MS - active.start_ms
    entry = lineage[active.asset_id]
    original_time = asset_time + entry["source_interval_ms"][0]
    flat = destination / "uniform-input.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "color=c=gray:s=1280x720:r=30:d=4.2", "-c:v", "libx264",
                "-threads", "2", "-pix_fmt", "yuv420p", str(flat)])
    flat_assets = {**assets, active.asset_id: {**media.inspect(flat), "id": active.asset_id,
                                              "extension": ".mp4", "sha256": media.sha256(flat)}}
    flat_frame = destination / "uniform-renderer-control.png"
    capture_frame(timeline, flat_assets, lambda row: flat if row["id"] == active.asset_id else store.asset_path(row),
                  flat_frame, cache, frame=171, extension=Extension.model_validate(timeline.composition), **context)
    edges = edge_check(baseline, corrected, store.asset_path(assets[active.asset_id]),
                       originals[entry["original_sha256"]], asset_time, original_time, flat_frame)
    write_json(destination / "edge-evidence.json", edges)

    clean = Timeline.model_validate(approved)
    clean.composition["overlays"] = []
    clean.composition["objects"] = {}
    clean.composition["motion"]["tracks"] = []
    clean_frame = destination / "title-free-control.png"
    capture_frame(clean, assets, store.asset_path, clean_frame, cache, frame=16,
                  extension=Extension.model_validate(clean.composition), **context)
    measured = title_contrast(baseline, corrected, clean_frame)
    write_json(destination / "contrast-evidence.json", measured)

    review = run_job(store, project, actor, "review", 3, source_job_id=job["id"], vision=True,
                     brief="Review the three exported frames for title readability where visible, and visual artifacts. "
                           "Describe what is visible and where. These frames cannot establish the cause of an edge.")
    write_json(destination / "visual-review.json", review["result"])
    visual = review["result"]["critic"]
    assert visual["state"] == "reviewed" and len(visual["sample_frames"]) == 3, visual
    assert all(media.sha256(path) == digest for digest, path in originals.items())
    write_json(destination / "verification.json", {"project_id": project, "revision": 3,
               "unchanged_originals": True, "mp4_sha256": media.sha256(corrected), "contrast": measured,
               "edge": edges, "visual_review": visual})
    print(json.dumps({"revision": 3, "contrast": measured, "edge": edges, "visual_review": visual}, indent=2))


if __name__ == "__main__":
    main()

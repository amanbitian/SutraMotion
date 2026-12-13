"""Run a local FPV edit and gap repair against explicitly chosen flight recordings."""
from __future__ import annotations

import argparse
import json
from contextlib import closing
from pathlib import Path
from shutil import copyfile
from time import perf_counter

from sutramotion.api.auth import local_owner
from sutramotion.jobs.queue import JobQueue
from sutramotion.jobs.worker import run_loop
from sutramotion.services.ai_editor import media
from sutramotion.services.ai_editor.jobs import handle
from sutramotion.services.ai_editor.store import CHUNK_BYTES, Store, write_json
from sutramotion.services.ai_editor.timeline import Profile, Timeline


def verify(sources: list[Path], destination: Path, target_ms: int, license_note: str, profile: Profile) -> dict:
    if not 1 <= len(sources) <= 4 or len(set(sources)) != len(sources):
        raise ValueError("Choose between one and four different source files")
    if destination.exists() and any(destination.iterdir()):
        raise ValueError("Choose an empty destination for the isolated database and evidence")
    destination.mkdir(parents=True, exist_ok=True)
    root = destination / "studio"
    queue = JobQueue(root / "data" / "test.db")
    store = Store(root, queue)
    with closing(queue.connect()) as db:
        actor = local_owner(db)
    project_id = store.create("FPV verification", actor)["id"]
    timings = {}

    def wait_job(item: dict) -> dict:
        started = perf_counter()
        job_id = item["id"]
        finished = False

        def execute(job):
            nonlocal finished
            finished = job["id"] == job_id
            handle(root, queue, job)

        run_loop(queue, execute, stop=lambda: finished, poll_seconds=.01)
        current = store.job(project_id, actor, job_id)
        if current["state"] != "completed":
            raise RuntimeError(f"{item['kind']} failed: {current['error']}")
        timings[job_id] = {"kind": item["kind"], "seconds": round(perf_counter() - started, 3)}
        return current["result"]

    imported = []
    for source in sources:
        started = perf_counter()
        digest = media.sha256(source)
        upload = store.upload(project_id, actor, source.name, source.stat().st_size, license_note)
        offset = 0
        with source.open("rb") as stream:
            while contents := stream.read(CHUNK_BYTES):
                received = store.chunk(project_id, actor, upload["id"], offset, contents)
                offset = received["received"]
        result = wait_job(store.finish_upload(project_id, actor, upload["id"]))
        if result["sha256"] != digest:
            raise ValueError("Imported bytes differ from the selected recording")
        imported.append({"id": result["asset_id"], "name": source.name, "sha256": digest,
                         "bytes": source.stat().st_size, "import_seconds": round(perf_counter() - started, 3)})

    ids = [item["id"] for item in imported]
    proposal = wait_job(store.enqueue(project_id, actor, "plan", 0,
                                      {"asset_ids": ids, "style": "freestyle", "mode": "rules", "target_ms": target_ms}))
    timeline = Timeline.model_validate(proposal["timeline"])
    timeline.profile = profile
    active = next(track for track in timeline.tracks if track.clips)
    shot_count = len(active.clips)
    if shot_count < 2:
        raise ValueError("Choose longer footage or two flight recordings for the gap repair comparison")
    for index, clip in enumerate(active.clips):
        if index:
            clip.start_ms += 800
    kept = store.save(project_id, actor, 0, Timeline.model_validate(timeline.model_dump()), "FPV review fixture with inserted gap")
    baseline = store.enqueue(project_id, actor, "render", kept["revision"], {"backend": "ffmpeg"})
    baseline_result = wait_job(baseline)
    audited = store.enqueue(project_id, actor, "review", kept["revision"],
                            {"source_job_id": baseline["id"], "repair_gaps": True})
    comparison = wait_job(audited)
    if comparison["state"] != "repair_ready":
        raise ValueError(f"Repair comparison found no safe draft: {comparison['reason']}")
    for item, name in ((baseline, "before"), (audited, "repaired")):
        for extension in ("mp4", "json"):
            copyfile(store.path(f"job-{item['id']}.{extension}"), destination / f"{name}.{extension}")
    originals_unchanged = all(media.sha256(path) == item["sha256"] for path, item in zip(sources, imported))
    if not originals_unchanged:
        raise ValueError("An original recording changed during verification")
    evidence = {"sources": imported, "shot_count": shot_count, "source_originals_unchanged": True,
                "editor_revision_preserved": store.get(project_id, actor)["revision"] == kept["revision"],
                "highlight_map": proposal["highlight_map"], "baseline_duration_ms": baseline_result["duration_ms"],
                "candidate_duration_ms": comparison["candidate_manifest"]["duration_ms"],
                "repair_actions": comparison["actions"], "job_timings": timings, "profile": profile.model_dump(),
                "fixture_gap_ms": 800, "fixture_note": "The verification edit deliberately inserts a gap before the second shot."}
    write_json(destination / "evidence.json", evidence)
    return evidence


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--target-ms", type=int, default=12_000)
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=360)
    parser.add_argument("--license", required=True, help="Rights and attribution for the selected recordings")
    args = parser.parse_args()
    if not 4000 <= args.target_ms <= 300_000:
        parser.error("--target-ms must be between 4000 and 300000")
    evidence = verify([path.resolve(strict=True) for path in args.source], args.output.resolve(), args.target_ms, args.license,
                      Profile(width=args.width, height=args.height, fps=30))
    print(json.dumps(evidence, indent=2))

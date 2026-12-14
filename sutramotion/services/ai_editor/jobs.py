"""Editor job handlers for the existing worker."""
from __future__ import annotations

import importlib.util
import json
import shutil
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from sutramotion.jobs.cancellation import checkpoint
from sutramotion.jobs.queue import JobQueue
from sutramotion.jobs.worker import stage
from sutramotion.media.ffmpeg import _binary, run_ffmpeg
from sutramotion.services.ai_editor import media
from sutramotion.services.ai_editor.store import CHUNK_BYTES, Store, write_json


def capabilities(root: Path, *, verify: bool = False) -> dict:
    from sutramotion.gpu.editor_video import capability as amd_encode_capability
    from sutramotion.services.ai_editor.critic import configured_model as critic_model
    from sutramotion.services.ai_editor.hyperframes.runtime import capabilities as hyperframes_capabilities
    from sutramotion.services.ai_editor.mlt import probe_mlt
    from sutramotion.services.ai_editor.speech import configured
    from sutramotion.services.ai_editor.vision import configured_model

    core = {}
    for binary in ("ffmpeg", "ffprobe"):
        try:
            _binary(binary)
            core[binary] = True
        except RuntimeError:
            core[binary] = False
    if verify and core["ffmpeg"]:
        encoders = run_ffmpeg(["-encoders"], timeout=10).stdout
        filters = run_ffmpeg(["-filters"], timeout=10).stdout
        core.update(libx264="libx264" in encoders, captions="subtitles" in filters)
    mlt_info = probe_mlt() if verify else {"available": None, "reason": "Run editor doctor to verify the optional local melt executable."}
    optical = {"available": None, "detail": "Translation-only CPU stabilization needs FFmpeg vidstab filters."}
    if verify:
        from sutramotion.services.ai_editor.stabilization import (
            capabilities as optical_capabilities,
        )

        optical = optical_capabilities()
    return {"core": core, "max_chunk_bytes": CHUNK_BYTES, "network_import": False, "renderer": "ffmpeg-cpu",
            "optional": {
                "faster-whisper": {"available": configured(root, "faster-whisper"), "detail": "Local CPU environment and checkpoint"},
                "whisper.cpp": {"available": configured(root, "whisper.cpp"), "detail": "Optional CPU binary and GGML checkpoint"},
                "opencv": {"available": importlib.util.find_spec("cv2") is not None, "detail": "Optical flow. The NumPy analysis fallback remains available."},
                "otio_parser": {"available": importlib.util.find_spec("opentimelineio") is not None, "detail": "Optional independent interchange parser"},
                "mlt": {"available": mlt_info["available"], "detected": shutil.which("melt") is not None,
                        "detail": mlt_info.get("reason") or "Verified binary. Restricted multitrack cuts only."},
                "gyroflow": {"available": False, "detected": shutil.which("gyroflow") is not None, "detail": "Import a locally stabilized copy as an asset."},
                "optical_stabilization": optical,
                "editor_critic": {"configured": bool(critic_model()), "available": None if critic_model() else False,
                                  "detail": "Independent review of rendered frame samples through the configured local model."},
                "yt-dlp": {"available": False, "detected": shutil.which("yt-dlp") is not None, "detail": "Use the local picker with authorized media. Network ingestion requires separately enforced egress controls."},
                "motionclone": {"available": False, "detail": "No licensed and verified local editor backend configured."},
                "hyperframes": hyperframes_capabilities(root),
                "live_composition": {"available": True, "detail": "Opt-in browser playback from owned source media."},
                "motion_authoring": {"available": True, "version": 1},
                "executable_skills": {"available": True, "version": 1},
                "object_editing": {"available": True, "vision": bool(configured_model())},
                "remotion": {"available": False, "detail": "Use a rendered MP4 from your motion project as an editor asset."},
                "vision": {"configured": bool(configured_model()), "available": None if configured_model() else False,
                           "detail": "Opt-in local vision ranks decoded candidate ranges using a configured image-capable model."},
                "amd_encode": amd_encode_capability(root),
                "model_plan": {"available": None, "detail": "Explicit request uses the model selected in Studio settings via the existing local gateway."},
            }}


def checked_source(store: Store, asset: dict) -> Path:
    source = store.asset_path(asset)
    if media.sha256(source) != asset["sha256"]:
        raise ValueError("Original changed on disk. Import the changed file as a new asset.")
    return source


def _motion_reports(store: Store, job_id: str, sources: list[str], assets: dict, payload: dict) -> dict:
    from sutramotion.services.ai_editor import analysis, director, vision

    target_ms = payload.get("target_ms", 30_000)
    chronological = payload.get("chronological", True)
    reports = {}
    for number, identifier in enumerate(sources, start=1):
        label = f"Measure visual motion {number}/{len(sources)}"
        asset = assets[identifier]
        ranges = payload.get("source_ranges", {}).get(identifier, {})
        filename = checked_source(store, asset)
        with stage(store.queue, job_id, label):
            report = analysis.analyze(filename, asset["duration_ms"], input_args=media.safe_input(filename),
                                      style=payload.get("style", "cinematic"), target_ms=min(asset["duration_ms"], target_ms),
                                      must_keep=[tuple(item) for item in ranges.get("must_keep", [])],
                                      reject=[tuple(item) for item in ranges.get("reject", [])],
                                      chronological=chronological,
                                      progress=lambda portion, node=label: store.queue.node_progress(job_id, node, portion))
        if payload.get("vision"):
            with stage(store.queue, job_id, f"Rank sampled frames {number}/{len(sources)}"):
                observations = vision.observe(filename, store.directory, report, limit=4 if len(sources) == 1 else 2,
                                              brief=payload.get("brief"))
                report = analysis.apply_vision(report, observations)
        reports[identifier] = {**report, "camera_evidence": asset.get("camera_evidence")}
    if len(reports) == 1:
        identifier, report = next(iter(reports.items()))
        return {**report, "highlights": [{**item, "asset_id": identifier} for item in report["highlights"]],
                "source_asset_ids": [identifier]}
    duplicates = []
    selected = director.select_flights(reports, target_ms, chronological=chronological, duplicates=duplicates)
    start = 0
    for item in selected:
        item["output_start_ms"] = start
        start += item["source_end_ms"] - item["source_start_ms"]
        item["output_end_ms"] = start
    observed = {identifier: report["vision"] for identifier, report in reports.items() if "vision" in report}
    reviewed = any(entry["state"] == "observed" for entry in observed.values())
    baseline = []
    selection = None
    if reviewed:
        before = {key: {"highlights": value.get("rule_highlights", value["highlights"])} for key, value in reports.items()}
        baseline = director.select_flights(before, target_ms, chronological=chronological)
        fields = ("asset_id", "source_start_ms", "source_end_ms")
        signature = lambda shots: [tuple(shot[key] for key in fields) for shot in shots]
        selection = {"state": "reranked", "changed": signature(selected) != signature(baseline)}
    return {"highlights": selected, "source_asset_ids": sources, "sources": reports, "target_ms": target_ms,
            "rule_highlights": baseline, "cross_source_duplicates": duplicates,
            "vision": {"state": "observed" if reviewed else "unavailable" if observed else "not_requested",
                       "sources": observed, "selection": selection}}


def _edit_job(store: Store, job_id: str, timeline, assets: dict, payload: dict, *, plan: bool) -> dict:
    from sutramotion.services.ai_editor import analysis, director
    from sutramotion.services.ai_editor.timeline import Profile, Timeline

    selected = payload.get("clip_id")
    model = plan and payload.get("mode") == "model"
    sources = list(dict.fromkeys([*([payload["asset_id"]] if payload.get("asset_id") else []), *payload.get("asset_ids", [])]))
    if model and not sources:
        scoped = [clip.asset_id for track in timeline.tracks for clip in track.clips if selected is None or clip.id == selected]
        if payload.get("vision") or not timeline.duration_ms:
            candidates = scoped or (list(assets) if selected is None and not timeline.duration_ms else [])
            sources = [key for key in dict.fromkeys(candidates) if assets[key]["kind"] == "video"][:4]
    report = _motion_reports(store, job_id, sources, assets, payload) if sources else None
    if not plan:
        if report is None:
            raise ValueError("Select one or more project videos to analyze")
        return report
    if payload.get("plan_profile") is not None:
        timeline = timeline.model_copy(update={"profile": Profile.model_validate(payload["plan_profile"])})
    seed = None
    audio_id = payload.get("music_asset_id")
    if report and (not model or not timeline.duration_ms):
        beats = []
        if audio_id:
            asset = assets[audio_id]
            source = checked_source(store, asset)
            with stage(store.queue, job_id, "Find soundtrack onsets near cut boundaries"):
                music = analysis.analyze_beats(source, min(asset["duration_ms"], report["target_ms"] + 1000),
                                              input_args=media.safe_input(source))
                beats = [event["time_ms"] for event in music["onsets"] if event["strength"] >= .2]
                report["music"] = {"asset_id": audio_id, "estimated_bpm": music["estimated_bpm"],
                                   "onset_count": len(beats)}
        with stage(store.queue, job_id, "Assemble highlight proposal"):
            seed = director.highlight_plan(timeline, assets, sources[0], report, music_asset_id=audio_id, beats=beats)
    if model:
        evidence = None
        if report:
            evidence = {"sources": {identifier: [] for identifier in sources}}
            for shot in report["highlights"][:24]:
                row = {key: shot.get(key) for key in ("source_start_ms", "source_end_ms", "label", "score")}
                visual = shot.get("evidence", {}).get("vision")
                if visual:
                    row["vision"] = {key: visual.get(key) for key in ("observation", "reason", "salience", "visual_quality",
                                                                       "confidence", "sampled_source_ms") if key in visual}
                evidence["sources"][shot["asset_id"]].append(row)
        try:
            with stage(store.queue, job_id, "Execute checked director operations on a draft"):
                result = director.model_plan(timeline, assets, payload.get("brief") or "Make a coherent edit using the supplied evidence.",
                                             depth=payload.get("depth", "fast"), selected=selected, evidence=evidence,
                                             seed=Timeline.model_validate(seed["timeline"]) if seed else None,
                                             planner_model=payload.get("planner_model"), preserve_music_timing=bool(audio_id))
        except (RuntimeError, ValueError):
            if seed is None:
                raise
            return {**seed, "director_fallback": "Local model could not supply a validated edit. Review the rules draft."}
        if report:
            result["evidence"] = report
        if audio_id and seed:
            result["beat_cuts"] = seed["beat_cuts"]
        return result
    if seed is None:
        raise ValueError("Select one or more project videos to build a highlight plan")
    return seed


def _review_job(store: Store, job_id: str, timeline, assets: dict, payload: dict) -> dict:
    from sutramotion.services.ai_editor import assurance, critic, repair
    from sutramotion.services.ai_editor.render import render

    baseline_id = payload["source_job_id"]
    baseline = store.result(baseline_id)
    baseline_video = store.path(f"job-{baseline_id}.mp4")
    if not baseline or not baseline_video.is_file():
        raise ValueError("Baseline export is missing or changed. Render the revision again.")
    candidate = store.path(f"job-{job_id}.mp4")

    def render_draft(draft):
        with stage(store.queue, job_id, "Render and verify repair candidate"):
            manifest = render(draft, assets, store.asset_path, candidate, store.path("render-cache"), preview=False,
                              root=store.root, max_bytes=store.export_budget(candidate))
            manifest["inspection"] = assurance.inspect_output(candidate, draft, duration_ms=manifest["duration_ms"],
                                                             has_audio=manifest["has_audio"])
            return candidate, manifest

    baseline = {"range": {"start_ms": 0, "end_ms": timeline.duration_ms}, **baseline}
    policy = repair.RepairPolicy(close_uncovered_video_gaps=payload.get("repair_gaps", False))
    with stage(store.queue, job_id, "Review baseline and test safe repair"):
        result = repair.review_and_repair(timeline, assets, baseline_video, baseline, render_draft, policy=policy)
    accepted = result["state"] == "repair_ready"
    if not accepted:
        candidate.unlink(missing_ok=True)
        for suffix in (".srt", ".vtt", ".ass"):
            candidate.with_suffix(suffix).unlink(missing_ok=True)
    if payload.get("vision"):
        with stage(store.queue, job_id, "Review decoded frames with independent model"):
            chosen = result["candidate_manifest"] if accepted else baseline
            result["critic"] = critic.review(candidate if accepted else baseline_video, store.directory, chosen,
                                             brief=payload.get("brief") or "")
    result.update(baseline_job_id=baseline_id, revision=payload["revision"], release_state="local-draft")
    write_json(candidate.with_suffix(".json"), result)
    return result


def handle(root: Path, queue: JobQueue, job: dict) -> None:
    store = Store(root, queue)
    job_id, project_id = job["id"], job["project_id"]
    kind = job["kind"].removeprefix("editor_")
    payload = json.loads(job["payload"])
    prior = store.result(job_id)
    if prior is not None:
        if kind == "ingest":
            store.cleanup_ingest(project_id, payload["upload_id"])
        elif kind == "skill_run":
            from sutramotion.services.ai_editor.skill_execution import apply_autonomous

            apply_autonomous(store, job_id, project_id, payload, prior)
        return
    if kind == "ingest":
        with stage(queue, job_id, "Inspect and preserve original"):
            result = store.ingest(project_id, payload["upload_id"])
            checkpoint()
            if store.complete(job_id, result):
                store.cleanup_ingest(project_id, payload["upload_id"])
        return
    with closing(queue.connect()) as db:
        project = store.project(db, project_id)
        timeline = store.timeline(db, project_id, payload["revision"])
        assets = store.assets(db, project_id)
    asset_id = payload.get("asset_id")
    asset = assets.get(asset_id)
    if kind in {"preview", "render"}:
        from sutramotion.services.ai_editor.render import render

        backend = payload.get("backend", "ffmpeg")
        label = "Render and verify HyperFrames video" if backend == "hyperframes" else "Render and verify video"
        with stage(queue, job_id, label):
            output = store.path(f"job-{job_id}.mp4")
            max_bytes = store.export_budget(output)
            if backend == "hyperframes":
                from sutramotion.services.ai_editor.hyperframes.composition import Extension
                from sutramotion.services.ai_editor.hyperframes.runtime import render as render_hyperframes

                result = render_hyperframes(
                    timeline, assets, store.asset_path, output, store.path("render-cache/hyperframes"), root=root,
                    project_id=project_id, revision=payload["revision"], image_id=payload["renderer_image"],
                    extension=Extension.model_validate(payload["composition"]), preview=kind == "preview",
                    start_ms=payload.get("start_ms"), end_ms=payload.get("end_ms"), max_bytes=max_bytes,
                    progress=lambda portion: queue.node_progress(job_id, label, portion),
                )
            elif backend == "mlt":
                from sutramotion.services.ai_editor.mlt import render_mlt

                selected = {clip.asset_id for track in timeline.active_tracks() for clip in track.clips}
                result = render_mlt(timeline, assets, {key: checked_source(store, assets[key]) for key in selected}, output,
                                    staging_bytes=max_bytes)
                result.update(source_checksums={key: assets[key]["sha256"] for key in selected}, full_decode=True,
                              captions=False, width=timeline.profile.width, height=timeline.profile.height, fps=timeline.profile.fps)
            else:
                result = render(timeline, assets, store.asset_path, output, store.path("render-cache"),
                                preview=kind == "preview", start_ms=payload.get("start_ms"), end_ms=payload.get("end_ms"),
                                max_bytes=max_bytes, root=root, encoder=payload.get("encoder", "cpu"),
                                gpu_lane=payload.get("gpu_lane", "auto"),
                                progress=lambda portion: queue.node_progress(job_id, label, portion))
            result.update(revision=payload["revision"], release_state="local-draft",
                          assets=[{key: assets[asset_id][key] for key in ("id", "name", "sha256", "license")}
                                  for asset_id in sorted(result["source_checksums"])])
        if kind == "render":
            from sutramotion.services.ai_editor.assurance import inspect_output

            with stage(queue, job_id, "Sample export for dark and silent ranges"):
                result["inspection"] = inspect_output(output, timeline, duration_ms=result["duration_ms"],
                                                      has_audio=result["has_audio"])
        write_json(output.with_suffix(".json"), result)
    elif kind == "interchange":
        from sutramotion.services.ai_editor.interchange import export_package

        with stage(queue, job_id, "Package editable timeline"):
            output = store.path(f"job-{job_id}.zip")
            result = export_package(timeline, assets, {key: store.asset_path(asset) for key, asset in assets.items()},
                                    output, name=project["title"], max_bytes=store.export_budget(output))
    elif kind in {"analyze", "plan"}:
        result = _edit_job(store, job_id, timeline, assets, payload, plan=kind == "plan")
    elif kind == "object_plan":
        from sutramotion.services.ai_editor.director import object_plan
        from sutramotion.services.ai_editor.objects import ObjectRequest

        store.expect(project, payload["revision"])
        with stage(queue, job_id, "Propose and validate object edits"):
            result = object_plan(timeline, assets, ObjectRequest.model_validate(payload["request"]),
                                 project_id=project_id, revision=payload["revision"])
    elif kind in {"skill_run", "skill_builder"}:
        from sutramotion.services.ai_editor.skill_execution import apply_autonomous, build_spec, execute

        if kind == "skill_builder":
            result = build_spec(store, job_id, project_id, timeline, assets, payload)
        else:
            result = execute(store, job_id, project_id, timeline, assets, payload)
            checkpoint()
            if store.complete(job_id, result):
                apply_autonomous(store, job_id, project_id, payload, result)
            return
    elif kind == "review":
        result = _review_job(store, job_id, timeline, assets, payload)
    elif kind == "stabilize":
        from sutramotion.services.ai_editor.stabilization import stabilize

        if asset is None:
            raise ValueError("Select a video asset to stabilize")
        if job_id in assets and assets[job_id].get("derived_from") == asset_id:
            checked_source(store, assets[job_id])
            result = {"asset_id": job_id, "original_asset_id": asset_id, **assets[job_id]["stabilization"]}
        else:
            label = "Stabilize translation and verify derived media"
            with stage(queue, job_id, label), TemporaryDirectory(dir=store.directory) as folder:
                output = Path(folder) / "stabilized.mp4"
                treatment = stabilize(checked_source(store, asset), output, strength=payload.get("strength", "light"),
                                      crop_percent=payload.get("crop_percent", 4), allow_8bit=payload.get("allow_8bit", False),
                                      max_bytes=store.export_budget(output),
                                      progress=lambda value: queue.node_progress(job_id, label, value))
                derived = store.add_derived(project_id, job_id, output, asset, treatment)
                result = {"asset_id": derived, "original_asset_id": asset_id, **treatment}
    elif kind == "proxy":
        from sutramotion.services.ai_editor.proxies import generate

        if asset is None:
            raise ValueError("Proxy source is no longer in this project")
        label = "Generate and verify editing proxy"
        with stage(queue, job_id, label):
            result = generate(store, asset, payload["proxy_size"],
                              lambda portion: queue.node_progress(job_id, label, portion))
    elif kind == "transcribe":
        from sutramotion.services.ai_editor.speech import transcribe

        if asset is None:
            raise ValueError("Select an asset to transcribe")
        with stage(queue, job_id, "Transcribe local speech"), TemporaryDirectory(dir=store.directory) as folder:
            result = transcribe(root, Path(folder), checked_source(store, asset), asset,
                                payload.get("provider", "faster-whisper"), payload.get("language", "auto"),
                                payload.get("translate", False))
    elif kind == "beats":
        from sutramotion.services.ai_editor.analysis import analyze_beats

        if asset is None:
            raise ValueError("Select an audio asset")
        label = "Measure local audio onsets"
        with stage(queue, job_id, label):
            path = checked_source(store, asset)
            result = analyze_beats(path, asset["duration_ms"], input_args=media.safe_input(path),
                                   progress=lambda portion: queue.node_progress(job_id, label, portion))
    else:
        raise ValueError("Unrecognized editor job")
    checkpoint()
    store.complete(job_id, result)

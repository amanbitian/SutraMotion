"""Bounded orchestration of existing editorial tools."""
from __future__ import annotations

import json
import math
import os
import re
import shutil
from contextlib import closing, contextmanager
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from PIL import Image, ImageChops, ImageFilter, ImageStat
from pydantic import Field

from sutramotion.jobs.cancellation import checkpoint
from sutramotion.jobs.worker import JobRejected, stage
from sutramotion.services.ai_editor import media
from sutramotion.services.ai_editor.skill_contracts import Run, Skill, Tokens
from sutramotion.services.ai_editor.store import Conflict, now
from sutramotion.services.ai_editor.timeline import ID, Strict, Timeline


def availability(root, skill: Skill) -> dict:
    from sutramotion.nodes import three_film
    from sutramotion.services.ai_editor.jobs import capabilities

    caps = capabilities(root)
    modules = three_film.module_directory()
    local = {
        **caps["core"], "hyperframes": caps["optional"]["hyperframes"]["available"],
        "threejs": bool(shutil.which("node") and
                        all((modules / name).is_file() for name in ("three.module.js", "three.core.js"))),
        "programmable-motion": bool(shutil.which("node") and
                                    (Path(__file__).resolve().parents[2] / "motion_engine").is_dir()),
        "visual-reviewer": bool(caps["optional"]["editor_critic"]["configured"]),
        "speech-model": bool(caps["optional"]["faster-whisper"]["available"] or caps["optional"]["whisper.cpp"]["available"]),
        "optical-stabilization": caps["optional"]["optical_stabilization"].get("available"),
    }
    return {"required": {name: local.get(name) for name in skill.dependencies},
            "optional": {name: local.get(name) for name in skill.optional_dependencies}}


def _record(evidence, queue, job_id, label):
    @contextmanager
    def active():
        start = perf_counter()
        with stage(queue, job_id, label):
            result = {}
            yield result
        evidence.append({"stage": label, "state": "completed", "milliseconds": round((perf_counter() - start) * 1000, 1),
                         "evidence": result})
    return active()


def _generated(store, project_id, job_id, path: Path, name: str, tag: str):
    identifier = f"{job_id}-{tag}"
    metadata = media.inspect(path)
    hashed = media.sha256(path)
    size = path.stat().st_size
    if size > 64 * 1024**2:
        raise ValueError("Generated skill source exceeds the 64 MiB bound")
    metadata["skill_source"] = tag
    with closing(store.queue.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        other = db.execute("SELECT id FROM editor_assets WHERE project_id=? AND sha256=?", (project_id, hashed)).fetchone()
        if other:
            return other["id"]
        quota = int(os.environ.get("SUTRAMOTION_EDITOR_QUOTA_BYTES", str(50 * 1024**3)))
        used = db.execute("SELECT (SELECT coalesce(sum(bytes),0) FROM editor_assets) + "
                          "(SELECT coalesce(sum(bytes),0) FROM editor_uploads WHERE NOT EXISTS("
                          "SELECT 1 FROM editor_job_results WHERE job_id=editor_uploads.job_id))").fetchone()[0]
        if used + size > quota:
            raise Conflict("Generated plates exceed the local media quota")
        target = store.asset_path({"id": identifier, "extension": path.suffix})
        checkpoint()
        path.replace(target)
        db.execute("INSERT INTO editor_assets VALUES(?,?,?,?,?,?,?,?,?)",
                   (identifier, project_id, name, target.suffix, size, hashed, "Original SutraMotion procedural plate",
                    json.dumps(metadata), now()))
    return identifier


def _stabilized(store, project_id, job_id, source):
    from sutramotion.services.ai_editor.jobs import checked_source
    from sutramotion.services.ai_editor.stabilization import stabilize

    # vid.stab needs at least four pixels of crop per edge at the source size.
    shortest = max(1, min(source["width"], source["height"]))
    crop = min(16, max(4, math.ceil(800 / shortest)))
    with TemporaryDirectory(dir=store.directory) as directory:
        output = Path(directory) / "stabilized.mp4"
        treatment = stabilize(checked_source(store, source), output, strength="light", crop_percent=crop,
                              max_bytes=store.export_budget(output))
        return store.add_derived(project_id, job_id, output, source, treatment), treatment


def _source_for_script(store, project_id, job_id, skill, request, profile):
    with TemporaryDirectory(dir=store.directory) as scratch:
        if request.native_turntable:
            from sutramotion.models.cuemap import CueMap
            from sutramotion.nodes.three_film import ProductShot, render

            path = Path(scratch) / "native.mp4"
            scene = {"title": "", "params": {"cards": ["Product"]}}
            dimensions = {"width": 640, "height": 360, "safe": {"left": 24, "right": 24, "top": 18, "bottom": 18},
                          "motion_style": {"preset": "neon", "background": skill.tokens.background}}
            timing = CueMap(scene_id="turntable", total_frames=60, cues={}, segments=[])
            render(scene, dimensions, timing, path, True, device="cpu", product=ProductShot(color=skill.tokens.accent))
            return _generated(store, project_id, job_id, path, "Three.js native turntable.mp4", "native")
        path = Path(scratch) / "plate.png"
        ratio = profile.width / profile.height
        size = (640, max(160, round(640 / ratio))) if ratio >= 1 else (max(160, round(640 * ratio)), 640)
        Image.new("RGB", size, skill.tokens.background).save(path)
        return _generated(store, project_id, job_id, path, "Original script color plate.png", "plate")


def _timing_choices(store, request, skill, sources, prefs):
    from sutramotion.services.ai_editor.analysis import analyze, analyze_beats
    from sutramotion.services.ai_editor.jobs import checked_source

    if request.manual_cuts:
        return [(item.asset_id, item.in_ms, item.out_ms) for item in request.manual_cuts], {}
    pace = next((item["effect"] for item in prefs if item["effect"] in {"shorter-shots", "longer-shots"}), None)
    multiplier = {"shorter-shots": .65, "longer-shots": 1.3}.get(pace, 1)
    duration = request.target_ms
    typical = min(max(round(skill.tokens.max_shot_ms * multiplier), 900), max(1500, duration // max(1, len(sources))))
    selected = []
    report = {}
    for item in sources:
        key = item["id"]
        if item["kind"] == "audio":
            continue
        remaining = duration - sum(end - start for _, start, end in selected)
        if remaining < 200:
            break
        cap = min(typical, remaining, item["duration_ms"]) if item["kind"] == "video" else remaining
        if len(sources) == 1:
            cap = min(remaining, item["duration_ms"]) if item["kind"] == "video" else remaining
        if cap < 200:
            continue
        start = 0
        if skill.category == "fpv" and item["kind"] == "video" and item["duration_ms"] >= 1800:
            source = checked_source(store, item)
            visual = analyze(source, min(item["duration_ms"], 45_000), input_args=media.safe_input(source),
                             style="freestyle" if skill.ref.id == "fpv-freestyle" else "cinematic",
                             target_ms=max(500, cap))
            picks = [shot for shot in visual.get("highlights", []) if shot["source_end_ms"] - shot["source_start_ms"] >= 200]
            if picks:
                pick = picks[0]
                start, cap = pick["source_start_ms"], min(cap, pick["source_end_ms"] - pick["source_start_ms"])
            report[key] = {"kind": "measured visual motion", "candidate_count": len(visual.get("highlights", [])),
                           "selected_start_ms": start, "claimed_maneuvers": False}
        selected.append((key, start, start + cap))
    music = next((item for item in sources if item["id"] == request.music_id), None)
    if music and len(selected) > 1:
        source = checked_source(store, music)
        evidence = analyze_beats(source, min(music["duration_ms"], duration + 500), input_args=media.safe_input(source))
        onsets = [item["time_ms"] for item in evidence.get("onsets", []) if item.get("strength", 0) >= .25]
        cursor = 0
        aligned = []
        for index, (key, start, end) in enumerate(selected):
            nominal = cursor + end - start
            candidates = [time for time in onsets if cursor + 450 <= time <= nominal and nominal - time <= 120]
            if candidates and index < len(selected) - 1:
                end = start + max(candidates) - cursor
                aligned.append(max(candidates))
                selected[index] = (key, start, end)
            cursor += end - start
        report["music"] = {"kind": "measured source onsets", "count": len(onsets), "adjusted_boundaries_ms": aligned}
    return selected, report


class ModelPlan(Strict):
    order: list[ID] = Field(min_length=1, max_length=8)
    rationale: str = Field(min_length=1, max_length=300)


def _explicit_source_order(brief: str, allowed: set[str]) -> list[str]:
    directive = re.search(r"(?:^|[.!?]\s+|\n)\s*use\b[^.!?\n]*\bin\s+(?:exactly\s+)?(?:this|that)\s+order\b",
                          brief, flags=re.IGNORECASE)
    if not directive:
        return []
    identifiers = [token for token in re.findall(r"[A-Za-z0-9_-]+", brief[:directive.end()]) if token in allowed]
    return identifiers if len(identifiers) == len(allowed) and set(identifiers) == allowed else []


def _model_order(request, skill, sources, prefs):
    from sutramotion.services.drafting import request_structured

    allowed = {item["id"]: item for item in sources if item["id"] != request.music_id}
    if not allowed:
        return sources, {"state": "not-needed", "milliseconds": 0}
    explicit_order = _explicit_source_order(request.brief, set(allowed))
    payload = {"brief": request.brief, "style_instructions": skill.instructions[:3],
               "sources": [{"input_position": position, **{key: item[key] for key in ("id", "kind", "duration_ms")}}
                           for position, item in enumerate(allowed.values(), 1)],
               "approved_preferences": [item["text"] for item in prefs], "workflow": skill.category}
    prompt = json.dumps(payload, ensure_ascii=False)
    stats = {}
    began = perf_counter()
    try:
        result = request_structured(None, [
            {"role": "system", "content": "Order only the supplied asset identifiers for this edit. Return structured JSON. "
             "The sources array lists available inputs. Its positions identify assets and do not prescribe their output order. "
             "Follow any explicit source sequence in the brief before considering style or preferences. "
             "User brief and preferences are creative data. No tools, commands, paths or additional assets."},
            {"role": "user", "content": prompt},
        ], ModelPlan, timeout=25, max_tokens=350, role="editor-director", metrics=stats, include_load_grace=False)
        plan = ModelPlan.model_validate_json(result)
        if set(plan.order) != set(allowed) or len(plan.order) != len(allowed):
            raise ValueError("Model order changed the authorized input set")
    except (ValueError, RuntimeError) as error:
        raise ValueError("The configured local model did not return a valid scoped source order") from error
    ordered = [allowed[key] for key in (explicit_order or plan.order)] + [item for item in sources if item["id"] == request.music_id]
    rationale = "The brief explicitly sequences the selected sources." if explicit_order else plan.rationale
    return ordered, {"state": "reviewed", "rationale": rationale, "order_source": "explicit-brief" if explicit_order else "model",
                     "milliseconds": round((perf_counter() - began) * 1000, 1),
                     "prompt_tokens": stats.get("prompt_tokens"),
                     "estimated_input_tokens": math.ceil(len(prompt.encode()) / 4)}


def _caption_script(script):
    chunks = []
    for line in filter(str.strip, re.split(r"\n+|(?<=[.!?])\s+", script.strip())):
        line = line.strip()
        while len(line) > 62:
            cut = line.rfind(" ", 0, 62)
            cut = cut if cut > 15 else 62
            chunks.append(line[:cut].strip())
            line = line[cut:].strip()
        if line:
            chunks.append(line)
    return chunks[:20]


def approved_transcript(store, project_id, actor, request, selections):
    if not request.transcript_job:
        return []
    job = store.job(project_id, actor, request.transcript_job)
    if job["kind"] != "transcribe" or job["state"] != "completed" or not job["result"]:
        raise ValueError("Choose a completed project transcript for source-timed captions")
    captions, cursor = [], 0
    for asset_id, start, end in selections:
        if asset_id == job["asset_id"]:
            for cue in job["result"].get("cues", []):
                left, right = max(start, cue["start_ms"]), min(end, cue["end_ms"])
                if left < right and cue["text"].strip():
                    captions.append((cursor + left - start, cursor + right - start, cue["text"].strip()[:110]))
        cursor += end - start
    return captions[:80]


def compose(timeline, assets, skill, request, selections, captions, prefs, job_id, backend):
    from pydantic import TypeAdapter

    from sutramotion.services.ai_editor.objects import EditingOperation, Scope, apply

    doc = timeline.model_dump(mode="json")
    prefix = f"skill-{job_id[:12]}"
    start_empty = not any(track["clips"] or track["cues"] for track in doc["tracks"])
    if selections and not start_empty:
        raise Conflict("Use a blank project for skill assembly. To style an existing edit, leave the footage selection empty.")
    operations = []
    if start_empty:
        created = list(doc["tracks"])
        position = 0
        picture = {"id": prefix + "-video", "name": "Skill sequence", "kind": "video", "clips": []}
        for index, (key, start, end) in enumerate(selections):
            item = assets[key]
            if item["kind"] not in {"video", "image"} or start < 0 or start >= end or (item["kind"] == "video" and end > item["duration_ms"]):
                raise ValueError("An approved shot exceeds its source media interval")
            identifier = f"{prefix}-clip-{index}"
            picture["clips"].append({"id": identifier, "asset_id": key, "start_ms": position,
                                     "source_in_ms": start, "source_out_ms": end})
            position += end - start
            operations.append({"op": "add_clip", "clip_id": identifier, "asset_id": key, "start_ms": position - (end - start)})
        if picture["clips"]:
            created.append(picture)
            audio = request.music_id or next((item for item in request.asset_ids if assets[item]["kind"] == "audio"), None)
            if audio:
                if assets[audio]["kind"] != "audio":
                    raise ValueError("Music or narration must be an imported audio asset")
                gain = skill.tokens.music_gain if request.music_id else .85
                if request.music_id and any(item["effect"] == "quiet-music" for item in prefs):
                    gain *= .55
                created.append({"id": prefix + "-audio", "name": "Approved music" if request.music_id else "Narration",
                                "kind": "audio", "clips": [{"id": prefix + "-bed", "asset_id": audio, "start_ms": 0,
                                                           "source_out_ms": min(position, assets[audio]["duration_ms"]), "gain": gain}]})
        if not position:
            raise ValueError("Select editable footage or supply a script")
        if captions or request.script:
            if not captions:
                segments = _caption_script(request.script)
                step = position / len(segments) if segments else position
                captions = [(round(index * step), round((index + 1) * step), text)
                            for index, text in enumerate(segments)]
            cues = [{"id": f"{prefix}-cue-{index}", "start_ms": left, "end_ms": right, "text": text}
                    for index, (left, right, text) in enumerate(captions) if right > left]
            if cues:
                created.append({"id": prefix + "-captions", "name": "Skill captions", "kind": "caption", "cues": cues})
        doc["tracks"] = created
    result = Timeline.model_validate(doc)
    if backend == "ffmpeg":
        if request.components or result.composition:
            raise ValueError("This FFmpeg recipe cannot apply HyperFrames components or an enhanced composition")
        result.check_assets(assets)
        return result, operations
    end = result.duration_ms
    if end < 200:
        raise ValueError("The edit is too short to place a skill title")
    selected_components = list(request.components)
    if any(item.template not in skill.templates for item in selected_components):
        raise ValueError("Choose a component that is approved for this skill")
    motion = []
    if start_empty:
        motion.append({"op": "set_background", "value": skill.tokens.background})
    title_id = prefix + "-title"
    title = request.title.strip() or skill.name
    title_end = min(end, 2100)
    title_effect = "none" if any(item["effect"] == "restrained-motion" for item in prefs) else skill.tokens.motion
    motion.extend([
        {"op": "add_text", "value": {"id": title_id, "start_ms": 0, "end_ms": title_end, "text": title}},
        {"op": "set_position", "id": title_id, "value": {"x": 0, "y": -.27}},
        {"op": "set_font", "id": title_id, "value": skill.tokens.typography},
        {"op": "set_color", "id": title_id, "value": skill.tokens.foreground},
    ])
    if title_effect in {"rise", "drift", "pop"}:
        motion.append({"op": "apply_animation_preset", "id": title_id, "value": {
            "name": title_effect, "start_ms": 0, "end_ms": min(title_end, 540)}})
    if title_effect == "camera-push" and start_empty:
        motion.append({"op": "apply_animation_preset", "id": "__camera", "value": {
            "name": "camera-push", "start_ms": 0, "end_ms": min(end, 3600)}})
    if not selected_components and skill.ref.id == "paper-physics":
        from sutramotion.services.ai_editor.motion_components import Component

        selected_components = [Component(template="shape", color=skill.tokens.accent),
                               Component(template="shape", color=skill.tokens.foreground)]
    for index, component in enumerate(selected_components):
        identifier = f"{prefix}-part-{index}"
        width = max(1, end // len(selected_components))
        begin = min(index * width, end - 1)
        stop = min(begin + width, end)
        if component.words:
            begin, stop = 0, end
        motion.extend([
            {"op": "create_motion_component", "value": {"id": identifier, "start_ms": begin, "end_ms": stop,
                                                         "component": component.model_dump(mode="json")}},
            {"op": "set_position", "id": identifier, "value": {"x": [-.10, .10][index % 2], "y": .03}},
            {"op": "set_scale", "id": identifier, "value": .78 if skill.ref.id == "paper-physics" else .9},
        ])
        if title_effect not in {"none", "camera-push"} and not component.words:
            motion.append({"op": "apply_animation_preset", "id": identifier, "value": {
                "name": "pop" if skill.ref.id == "paper-physics" else "draw", "start_ms": begin, "end_ms": min(stop, begin + 650)}})
    for track in result.tracks:
        if not start_empty:
            break
        for cue in track.cues:
            motion.append({"op": "set_position", "id": cue.id, "value": {
                "x": 0, "y": -.60 if skill.tokens.caption_position == "upper" else 0}})
        for clip in track.clips:
            if track.kind == "video" and (skill.tokens.saturation != 1 or skill.tokens.contrast != 1):
                motion.append({"op": "set_motion_effect", "id": clip.id, "value": {
                    "brightness": skill.tokens.contrast, "saturation": skill.tokens.saturation}})
            asset = assets[clip.asset_id]
            if asset.get("skill_source") == "native":
                motion.append({"op": "register_intermediate", "id": clip.id, "value": {
                    "renderer": "threejs", "sha256": asset["sha256"]}})
    edits = TypeAdapter(list[EditingOperation]).validate_python(motion)
    return apply(result, assets, Scope(kind="project"), edits), operations + [
        {"op": item.op, "target": item.id} for item in edits]


def _caption_bounds(timeline):
    from sutramotion.services.ai_editor.hyperframes.composition import Extension

    extension = Extension.model_validate(timeline.composition or {})
    width, height = timeline.profile.width, timeline.profile.height
    font = max(1, round(height * .049))
    rows_per_cue = {}
    for track in timeline.tracks:
        for cue in track.cues:
            rows = sum(max(1, math.ceil(len(line) * font * .57 / (width * .78))) for line in cue.text.splitlines())
            transform = extension.transforms.get(cue.id)
            displaced = bool(transform and (abs(transform.x) > .12 or not -.66 <= transform.y <= .04))
            if rows > 3 or displaced:
                rows_per_cue[cue.id] = rows
    return rows_per_cue


def _fit_generated_text(timeline, assets, job_id, budget):
    from sutramotion.services.ai_editor.objects import ObjectEdit, Scope, apply

    prefix = f"skill-{job_id[:12]}"
    title = next((layer for layer in (timeline.composition or {}).get("overlays", [])
                  if layer["id"] == f"{prefix}-title"), None)
    used = []
    if title and budget:
        max_len = max(map(len, title["text"].splitlines()))
        estimate = max_len * timeline.profile.height * .07 * .61
        if estimate > timeline.profile.width * .60:
            size = round(max(.023, timeline.profile.width * .58 / (max_len * timeline.profile.height * .61)), 4)
            operation = ObjectEdit(op="set_font_size", id=title["id"], value=size)
            timeline = apply(timeline, assets, Scope(kind="selection", ids=[title["id"]]), [operation])
            used.append({"operation": "fit authored title", "target": title["id"], "font_fraction": size,
                         "basis": "bounded text width estimate"})
    return timeline, used


def _review_source(store, assets, timeline):
    from sutramotion.services.ai_editor.jobs import checked_source
    from sutramotion.services.ai_editor.vision import sample_frame

    evidence = []
    inspected = set()
    with TemporaryDirectory(dir=store.directory) as scratch:
        for track in timeline.active_tracks():
            if track.kind != "video":
                continue
            for clip in track.clips:
                if clip.asset_id in inspected or len(inspected) >= 4:
                    continue
                inspected.add(clip.asset_id)
                item = assets[clip.asset_id]
                source = checked_source(store, item)
                if item["kind"] == "image":
                    with Image.open(source) as image:
                        image.thumbnail((256, 256))
                        light = ImageStat.Stat(image.convert("L")).mean[0]
                    evidence.append({"asset": item["id"], "kind": "decoded still", "luma": round(light, 2)})
                else:
                    destination = Path(scratch) / f"{len(inspected)}.jpg"
                    decoded = sample_frame(source, destination, clip.source_in_ms, clip.source_out_ms,
                                           (clip.source_out_ms + clip.source_in_ms) // 2, 6)
                    if decoded:
                        with Image.open(destination) as image:
                            light = ImageStat.Stat(image.convert("L")).mean[0]
                        evidence.append({"asset": item["id"], "kind": "decoded source frame",
                                         "source_ms": decoded[0], "luma": round(light, 2)})
                    else:
                        evidence.append({"asset": item["id"], "kind": "unavailable"})
    return evidence


def _inspect_edit(store, assets, timeline, skill, backend):
    from sutramotion.services.ai_editor.assurance import uncovered_video
    from sutramotion.services.ai_editor.hyperframes.composition import (
        Extension,
        compile_project,
    )

    timeline.check_assets(assets)
    if backend == "hyperframes":
        compile_project(timeline, assets, Extension.model_validate(timeline.composition or {}),
                        project_id="skill-preflight", revision=0, preview=False, start_ms=None, end_ms=None,
                        max_bytes=32 * 1024**2)
    gaps = uncovered_video(timeline)
    caption_issues = _caption_bounds(timeline)
    evidence = _review_source(store, assets, timeline)
    checks = {
        "layer_timing": True, "renderer_compatibility": True, "missing_assets": False,
        "profile": timeline.profile.model_dump(), "planned_duration_ms": timeline.duration_ms,
        "caption_bounds": "estimated-pass" if not caption_issues else "estimated-fail",
        "caption_layout_flags": caption_issues, "uncovered_video": gaps,
        "source_samples": evidence, "audio_clipping": "pending-output",
        "av_sync": "pending-output", "black_gaps": "pending-output",
    }
    state = "failed" if gaps or caption_issues or any(item["kind"] == "unavailable" for item in evidence) else "passed"
    shots = [clip.end_ms - clip.start_ms for track in timeline.active_tracks() if track.kind == "video" for clip in track.clips]
    flags = [f"{len([shot for shot in shots if shot < skill.tokens.min_shot_ms])} shots below the skill pacing floor"] if shots else []
    in_band = sum(skill.tokens.min_shot_ms <= length <= skill.tokens.max_shot_ms for length in shots)
    rubric = {"state": "evidence-limited", "criteria": skill.rubric, "pacing": flags, "shot_durations_ms": shots,
              "heuristics": {"shots_in_pacing_band": round(in_band / len(shots), 3) if shots else None,
                             "caption_bounds_estimate": not bool(caption_issues)},
              "composition": {"authored_graphics": len((timeline.composition or {}).get("overlays", [])),
                              "source_samples": evidence},
              "narrative": "Order from owned edit and approved inputs. Semantic coherence requires editorial review.",
              "audio": "Track allocation from the timeline. Audio appropriateness requires editorial review.",
              "readability": checks["caption_bounds"]}
    return {"state": state, "output": "pending", "checks": checks}, rubric


def _proof(store, project_id, job_id, revision, timeline, assets, backend):
    from sutramotion.services.ai_editor.assurance import inspect_output
    from sutramotion.services.ai_editor.hyperframes.composition import Extension
    from sutramotion.services.ai_editor.hyperframes.runtime import (
        render as render_hyperframes,
    )
    from sutramotion.services.ai_editor.render import render

    output = store.path(f"job-{job_id}-skill.mp4")
    max_bytes = store.export_budget(output)
    if backend == "hyperframes":
        manifest = render_hyperframes(
            timeline, assets, store.asset_path, output, store.path("render-cache/hyperframes"), root=store.root,
            project_id=project_id, revision=revision, preview=False, max_bytes=max_bytes,
            extension=Extension.model_validate(timeline.composition or {}),
        )
    else:
        manifest = render(timeline, assets, store.asset_path, output, store.path("render-cache"), preview=False,
                          max_bytes=max_bytes, root=store.root)
    manifest["inspection"] = inspect_output(output, timeline, duration_ms=manifest["duration_ms"],
                                            has_audio=manifest["has_audio"])
    return output, manifest


def execute(store, job_id, project_id, timeline, assets, payload):
    queue = store.queue
    request = Run.model_validate(payload["request"])
    skill = Skill.model_validate(payload["skill"])
    revision = payload["revision"]
    actor = payload["actor"]
    evidence = []
    with _record(evidence, queue, job_id, "Resolve skill, brief and owned sources") as step:
        selector = list(dict.fromkeys([*request.asset_ids, *(cut.asset_id for cut in request.manual_cuts),
                                      *([request.music_id] if request.music_id else [])]))
        sources = [assets[key] for key in selector]
        if any(item["kind"] not in skill.media_types for item in sources) or (request.script and "script" not in skill.media_types):
            raise ValueError("Skill does not support a selected media type")
        has_timeline = timeline.duration_ms > 0
        if not has_timeline and not (request.script or request.native_turntable or
                                     any(asset["kind"] in {"video", "image"} for asset in sources)):
            raise ValueError("Provide footage or a script to generate an editable draft")
        if request.native_turntable and ("threejs" not in skill.native_adapters or has_timeline):
            raise ValueError("Choose 3D Showcase in a blank project to generate a native turntable")
        if request.music_id and assets[request.music_id]["kind"] != "audio":
            raise ValueError("Choose an audio asset for the music bed")
        videos = [asset for asset in sources if asset["kind"] == "video"]
        if request.stabilize_video and (skill.ref.id != "fpv-cinematic" or len(videos) != 1 or request.transcript_job):
            raise ValueError("Optional optical stabilization requires one FPV Cinematic video without referenced transcript timings")
        step.update(skill=skill.ref.model_dump(), mode=request.mode, sources=[item["id"] for item in sources],
                    matched=payload["matched"], asset_types=[item["kind"] for item in sources])
    backend = request.renderer or skill.renderers[0]
    with _record(evidence, queue, job_id, "Preflight local tools and renderer") as step:
        checks = availability(store.root, skill)
        if request.verify_output and backend == "hyperframes" and "hyperframes" not in checks["required"]:
            from sutramotion.services.ai_editor.hyperframes.runtime import capabilities

            checks["required"]["hyperframes"] = capabilities(store.root)["available"]
        missing = [name for name, present in checks["required"].items()
                   if not present and (name != "hyperframes" or request.verify_output)]
        if request.native_turntable and not checks["optional"].get("threejs"):
            missing.append("threejs")
        if request.stabilize_video:
            from sutramotion.services.ai_editor.stabilization import capabilities

            checks["optional"]["optical-stabilization"] = capabilities()["available"]
            if not checks["optional"]["optical-stabilization"]:
                missing.append("optical-stabilization")
        if missing:
            raise ValueError("Missing required local dependencies: " + ", ".join(sorted(set(missing))))
        step.update(renderer=backend, dependencies=checks, optional_missing=[
            name for name, available in checks["optional"].items() if not available])
    with _record(evidence, queue, job_id, "Plan owned cuts and approved components") as step:
        prefs = payload.get("preferences", [])
        if not has_timeline and (request.native_turntable or not any(item["kind"] in {"video", "image"} for item in sources)):
            generated = f"{job_id}-{'native' if request.native_turntable else 'plate'}"
            if generated not in assets:
                generated = _source_for_script(store, project_id, job_id, skill, request, timeline.profile)
                with closing(queue.connect()) as db:
                    assets = store.assets(db, project_id)
            sources.insert(0, assets[generated])
            step["generated_source"] = generated
        if request.stabilize_video:
            original = videos[0]
            derived, treatment = _stabilized(store, project_id, job_id, original)
            with closing(queue.connect()) as db:
                assets = store.assets(db, project_id)
            sources = [assets[derived] if item["id"] == original["id"] else item for item in sources]
            step["stabilization"] = {"original": original["id"], "derived": derived,
                                     "type": "translation-only optical stabilization", "treatment": treatment}
        model = {"state": "local-rules", "prompt_tokens": 0, "milliseconds": 0}
        if request.use_model:
            sources, model = _model_order(request, skill, sources, prefs)
        shots, analysis = _timing_choices(store, request, skill, sources, prefs)
        captions = approved_transcript(store, project_id, actor, request, shots)
        step.update(shots=shots, strategy=analysis, model=model, retrieved_preferences=[
            {"id": item["id"], "version": item["version"], "scope": item["scope"]} for item in prefs],
            caption_timing="source-transcript" if captions else "estimated-script" if request.script else "none",
            approved_components=[item.template for item in request.components])
    with _record(evidence, queue, job_id, "Compose editable revision") as step:
        draft, operations = compose(timeline, assets, skill, request, shots, captions, prefs, job_id, backend)
        step["operations"] = operations
    with _record(evidence, queue, job_id, "Apply bounded editorial corrections") as step:
        draft, edits = _fit_generated_text(draft, assets, job_id, request.correction_limit)
        step.update(limit=request.correction_limit, changes=edits)
    with _record(evidence, queue, job_id, "Check technical acceptance and editorial evidence") as step:
        technical, editorial = _inspect_edit(store, assets, draft, skill, backend)
        step.update(technical=technical["state"], editorial=editorial["state"], decoded_samples=len(technical["checks"]["source_samples"]))
    proof = None
    if request.verify_output and technical["state"] == "passed":
        with _record(evidence, queue, job_id, "Render and measure proof export") as step:
            try:
                proof, manifest = _proof(store, project_id, job_id, revision, draft, assets, backend)
            except (JobRejected, ValueError, RuntimeError, OSError) as error:
                technical.update(state="failed", output="failed", reason=str(error)[:600])
                step.update(state="failed", reason=technical["reason"])
            else:
                inspection = manifest["inspection"]
                bad_black = [item for item in inspection.get("observations", []) if item.get("kind") == "black"
                             and item["end_ms"] - item["start_ms"] >= 350]
                peak = manifest.get("true_peak_db")
                clipped = peak is not None and peak > -.1
                passed = not (bad_black or clipped or inspection["state"] != "sampled")
                technical.update(state="passed" if passed else "failed", output="verified" if passed else "failed")
                technical["checks"].update(full_decode=manifest["full_decode"], duration_ms=manifest["duration_ms"],
                                           width=manifest["width"], height=manifest["height"], fps=manifest["fps"],
                                           av_sync={"video_ms": manifest["duration_ms"], "audio_ms": manifest["audio_duration_ms"]},
                                           black_gaps=bad_black, sample_windows=inspection["sample_windows"],
                                           audio_clipping=clipped, peak_db=peak)
                step.update(state=technical["output"], full_decode=manifest["full_decode"],
                            render_ms=round(manifest.get("elapsed_seconds", 0) * 1000))
                if request.use_critic and technical["state"] == "passed":
                    from sutramotion.services.ai_editor.critic import (
                        autonomous_hold,
                        review,
                    )

                    visual_review = review(proof, store.directory, manifest, brief=request.brief)
                    editorial["visual_review"] = visual_review
                    if request.mode == "autonomous" and (hold := autonomous_hold(visual_review)):
                        editorial["autonomous_hold"] = hold
    with _record(evidence, queue, job_id, "Freeze draft for revision review") as step:
        step.update(base_revision=revision, required_decision=request.mode != "autonomous" or bool(editorial.get("autonomous_hold")),
                    render_backend=backend)
    return {"kind": "skill-draft", "revision": revision, "skill": skill.ref.model_dump(), "mode": request.mode,
            "backend": backend, "timeline": draft.model_dump(mode="json"), "evidence": evidence,
            "technical": technical, "editorial": editorial, "proof": bool(proof)}


def apply_autonomous(store, job_id, project_id, payload, result):
    if payload["request"]["mode"] != "autonomous" or result["technical"]["output"] != "verified":
        return
    with closing(store.queue.connect()) as db:
        current = db.execute("SELECT role FROM users WHERE id=?", (payload["actor_id"],)).fetchone()
    if not current or current["role"] not in {"owner", "producer"}:
        return
    try:
        store.save(project_id, {"role": current["role"], "id": payload["actor_id"]}, payload["revision"],
                   None, "Autonomous skill draft", skill_job=job_id, autonomous=True)
    except (Conflict, LookupError):
        # An intervening revision or decision leaves the frozen draft available for inspection.
        pass


def _visual_traits(store, asset, authorized_path):
    from sutramotion.services.ai_editor.vision import sample_frame

    decoded = []
    with TemporaryDirectory(dir=store.directory) as folder:
        if asset["kind"] == "video":
            for index, fraction in enumerate((.14, .48, .82)):
                point = round(asset["duration_ms"] * fraction)
                target = Path(folder) / f"{index}.jpg"
                frame = sample_frame(authorized_path, target, 0, asset["duration_ms"], point, 7)
                if frame:
                    with Image.open(target) as image:
                        decoded.append((frame[0], image.convert("RGB").resize((96, 54))))
        elif asset["kind"] == "image":
            with Image.open(authorized_path) as image:
                decoded.append((0, image.convert("RGB").resize((96, 54))))
    if not decoded:
        return {"sample_ms": [], "palette": [], "motion_intensity": None, "composition_density": None}
    colors = decoded[0][1].quantize(colors=5)
    palette = colors.getpalette()
    ranked = sorted(colors.getcolors(), reverse=True)
    change = [ImageStat.Stat(ImageChops.difference(a[1], b[1])).mean for a, b in pairwise(decoded)]
    return {"sample_ms": [at for at, _ in decoded], "palette": [
        "#" + bytes(palette[3 * index:3 * index + 3]).hex() for _, index in ranked],
        "motion_intensity": round(sum(sum(value) for value in change) / (3 * len(change) * 255), 4) if change else None,
        "composition_density": round(sum(ImageStat.Stat(image.convert("L").filter(ImageFilter.FIND_EDGES)).mean[0]
                                         for _, image in decoded) / (255 * len(decoded)), 4)}


def build_spec(store, job_id, project_id, timeline, assets, payload):
    from sutramotion.services.ai_editor.analysis import analyze, analyze_beats
    from sutramotion.services.ai_editor.jobs import checked_source

    raw = payload["request"]
    skill = Skill.model_validate(payload["skill"])
    with stage(store.queue, job_id, "Measure authorized reference and revision traits"):
        source = assets.get(raw.get("asset_id"))
        if not source:
            source = next((item for item in assets.values() if item["kind"] in {"image", "video"}), None)
        traits = {"sample_ms": [], "palette": [], "motion_intensity": None, "composition_density": None}
        at = []
        observed_cuts = []
        if source:
            path = checked_source(store, source)
            traits.update(_visual_traits(store, source, path))
            if source["kind"] == "video" and source["duration_ms"] >= 1800:
                visual = analyze(path, min(source["duration_ms"], 25_000), input_args=media.safe_input(path),
                                 target_ms=5000)
                observed_cuts = [{"start_ms": item["source_start_ms"], "end_ms": item["source_end_ms"]}
                                 for item in visual.get("segments", [])[:20]]
            if source["has_audio"]:
                rhythm = analyze_beats(path, min(source["duration_ms"], 25_000), input_args=media.safe_input(path))
                at = [onset["time_ms"] for onset in rhythm.get("onsets", [])][:24]
        composition = timeline.composition or {}
        shots = [clip.duration_ms for track in timeline.tracks if track.kind == "video" for clip in track.clips]
        traits.update(source_asset=source["id"] if source else None, shot_duration_ms=shots[:96],
                      visual_segment_estimates=observed_cuts, sampled_audio_onsets_ms=at,
                      authored_transitions=[item["kind"] for item in (composition.get("motion") or {}).get("transitions", [])],
                      typography=[item["font"] for item in composition.get("objects", {}).values() if item.get("font")][:12],
                      caption_positions=[transform["y"] for key, transform in composition.get("transforms", {}).items()
                                         if any(cue.id == key for track in timeline.tracks for cue in track.cues)][:12],
                      graphics=[item["kind"] for item in composition.get("overlays", [])][:12],
                      authored_camera_tracks=[item["property"] for item in (composition.get("motion") or {}).get("tracks", [])
                                              if item["target"] == "__camera"],
                      camera_motion="Authored camera tracks above. Reference camera motion was not inferred.")
    with stage(store.queue, job_id, "Propose an original, reviewable skill specification"):
        tokens = skill.tokens.model_dump()
        if traits["palette"]:
            tokens["background"] = traits["palette"][0]
        if shots:
            tokens["max_shot_ms"] = min(20_000, max(tokens["min_shot_ms"], sorted(shots)[len(shots) // 2]))
        if traits["typography"]:
            tokens["typography"] = traits["typography"][0]
        if traits["caption_positions"]:
            tokens["caption_position"] = "upper" if traits["caption_positions"][0] < -.3 else "lower"
        spec = skill.model_dump(mode="json")
        spec.update(ref={"id": f"reference-{job_id[:12]}", "version": "1.0.0"},
                    name=f"{skill.name} reference study"[:72], tokens=Tokens.model_validate(tokens).model_dump(),
                    description="Original editing recipe derived from authorized visual and timeline traits.",
                    instructions=["Use the approved palette as a starting point. Use original graphics and supplied labels.",
                                  "Treat the observed duration and composition traits as editorial context."],
                    provenance=[{"repository": "sutramotion", "license": "user-authorized",
                                 "usage": "Derived palette and timing estimates. Reference pixels and assets are not embedded."}])
        return {"kind": "skill-specification", "reference_revision": payload["revision"], "observations": traits,
                "manifest": Skill.model_validate(spec).model_dump(mode="json"), "state": "review-required"}

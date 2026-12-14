from __future__ import annotations

import json
import hashlib
import math
import os
import sqlite3
from contextlib import closing
from contextlib import contextmanager
from contextvars import copy_context
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

import numpy as np
import soundfile as sf
from PIL import Image
from ruamel.yaml import YAML

from sutramotion.avatar.compositor import render_avatar
from sutramotion.avatar.rig import validate_rig
from sutramotion.avatar.states import amplitude_visemes
from sutramotion.compile.loader import load_project
from sutramotion.compile.planner import compile_plan
from sutramotion.compile.privacy import load_denylist, scan
from sutramotion.engine.hashing import file_sha256, stable_hash
from sutramotion.engine.cache import Cache
from sutramotion.jobs.queue import JobQueue
from sutramotion.jobs.cancellation import JobCancelled, checkpoint
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.media.loudness import measure, normalize_master
from sutramotion.models.cuemap import CueMap, SAMPLES_PER_FRAME
from sutramotion.nodes.ass import render_ass
from sutramotion.nodes.captions import Caption, captions_from_words, make_captions, render_srt, render_vtt, stamp
from sutramotion.nodes.chapter_marks import chapter_marks, ffmetadata
from sutramotion.nodes.qc import check_video
from sutramotion.nodes.scene_audio import create_scene_audio
from sutramotion.nodes.visual import audit_layout, draw_card, render_brand_clip, render_scene
from sutramotion.nodes.visual_cues import resolve_visual_cues
from sutramotion.providers.align.proportional import align_proportional
from sutramotion.providers.tts.kokoro import narration_session
from sutramotion.services.bundles import register
from sutramotion.services.projects import rooted_project


def enqueue(root: Path, db_path: Path, project_id: str, formats: list[str],
            payload: dict | None = None, priority: int = 0) -> str:
    directory = rooted_project(root, project_id)
    if not formats or set(formats) - {"youtube", "reel"}:
        raise ValueError("formats must include youtube and/or reel")
    from sutramotion.motion_engine.revisions import revision

    options = dict(payload or {})
    options.pop("motion_revision", None)
    if pinned := revision(directory):
        options["motion_revision"] = pinned
    return JobQueue(db_path).enqueue(project_id, formats, options, priority)


def _timelines(ordered: list[str], audio: dict) -> tuple[list[Caption], list[dict], int]:
    captions, words = [], []
    offset = 0
    for scene_id in ordered:
        _, meta = audio[scene_id]
        cuemap = CueMap.model_validate(meta["cuemap"])
        texts = meta["text_by_segment"]
        alignment = meta.get("words", ()) or align_proportional(texts, cuemap)
        blocks = (captions_from_words(alignment) if meta.get("alignment_source") in {"kokoro", "whisperx", "faster-whisper"}
                  else make_captions(texts, meta["cuemap"]["segments"]))
        captions.extend(
            Caption(block.start + offset, block.end + offset, block.text)
            for block in blocks
        )
        words.extend(
            {"text": word.text, "segment_id": f"{scene_id}/{word.segment_id}",
             "start": word.start + offset, "end": word.end + offset}
            for word in alignment
        )
        offset += cuemap.total_frames
    return captions, words, offset


@contextmanager
def build_step(progress, name: str):
    checkpoint()
    if progress:
        progress(name, "running")
    try:
        yield
    except JobCancelled:
        if progress:
            progress(name, "cancelled")
        raise
    except Exception as exc:
        if progress:
            progress(name, "failed", str(exc)[-1000:])
        raise
    else:
        if progress:
            progress(name, "completed")


def _render_format(work: Path, destination: Path, config: dict, order: list[str],
                   scene_data: dict, audio: dict, project, storyboard, plan: dict, fmt: str,
                   warnings: list[str], root: Path, cache: Cache,
                   *, scene_workers: int = 1, audio_seconds: float = 0., progress=None,
                   programmable=None, motion_revision: str | None = None) -> dict:
    work.mkdir()
    destination.mkdir()
    warnings = list(warnings)
    layout_warnings = []
    captions, words, frames = _timelines(order, audio)
    mastering_started = perf_counter()
    brand = YAML(typ="safe").load((root / "projects" / project.id / project.brand).resolve())
    intro_frames = round(config.get("sting_seconds", 0) * 30)
    outro_frames = 4 * 30 if intro_frames else 0
    frames += intro_frames + outro_frames
    chapter_list = chapter_marks(order, scene_data, audio, intro_frames, frames) if fmt == "youtube" else []
    captions = [Caption(item.start + intro_frames, item.end + intro_frames, item.text) for item in captions]
    words = [{**word, "start": word["start"] + intro_frames, "end": word["end"] + intro_frames}
             for word in words]
    total_samples = frames * SAMPLES_PER_FRAME
    narration = np.concatenate([
        np.zeros(intro_frames * SAMPLES_PER_FRAME, dtype=np.float32),
        *(audio[scene_id][0] for scene_id in order),
        np.zeros(outro_frames * SAMPLES_PER_FRAME, dtype=np.float32),
    ])
    if len(narration) != total_samples:
        raise ValueError("assembled narration length does not match the video timeline")
    project_dir = root / "projects" / project.id
    music = project_dir / "media" / "music.wav"
    music = music if project.motion_style and music.is_file() else None
    sparse_audio = False
    if project.motion_style:
        from sutramotion.nodes.film_audio import marked_cue_samples, mix_film_audio

        cue_samples = []
        if project.explainer_audio in {"cues", "score_and_cues"}:
            offset = intro_frames
            for scene_id in order:
                cues = CueMap.model_validate(audio[scene_id][1]["cuemap"])
                beats = scene_data[scene_id]["params"].get("visual_beats", [])
                cue_samples.extend(marked_cue_samples(cues, beats, offset))
                offset += cues.total_frames
        narration = mix_film_audio(narration, project.explainer_audio, cue_samples, music,
                                   silent=project.explainer_silent, duck_music=any(
                                       scene_data[s]["params"].get("layout") in {"hero", "focus", "split"}
                                       for s in order
                                   ))
        sparse_audio = project.explainer_silent and (
            not narration.any() or (music is None and project.explainer_audio in {"voice", "cues"})
        )
    raw_audio, master_target = work / "source.wav", work / "master.wav"
    sf.write(raw_audio, narration, 48000, subtype="FLOAT")
    lufs, peak = project.loudness.lufs, project.loudness.true_peak_dbtp
    if sparse_audio:
        master = raw_audio
    else:
        pcm_hash = hashlib.sha256(memoryview(np.ascontiguousarray(narration)).cast("B")).hexdigest()
        loudness_impl = file_sha256(Path(__file__).parents[1] / "media/loudness.py")

        def master_for(target_peak: float) -> Path:
            key = stable_hash({"pcm": pcm_hash, "samples": total_samples, "lufs": lufs,
                               "peak": target_peak, "implementation": loudness_impl})
            with cache.lock("audio_master", key):
                if not cache.valid("audio_master", key):
                    normalize_master(raw_audio, master_target, total_samples, lufs, target_peak)
                    cache.commit("audio_master", key, work, [master_target.name])
            return cache.entry("audio_master", key) / master_target.name

        master = master_for(peak)

    mastering_seconds = perf_counter() - mastering_started
    pictures_started = perf_counter()
    draft = plan["build_class"] == "draft"
    export_title = f"{project.title} {'Reel' if fmt == 'reel' else 'YouTube'}"
    videos = []
    node_keys = {}
    source = Path(__file__).parents[1] / "nodes"
    visual_source = file_sha256(source / "visual.py")
    if project.motion_style:
        visual_source = stable_hash([visual_source, file_sha256(source / "film_graphics.py"),
                                     file_sha256(source / "delivery_graphics.py"),
                                     file_sha256(source / "recruiting_graphics.py")])
        if any(scene.get("params", {}).get("math_diagram") for scene in scene_data.values()):
            visual_source = stable_hash([visual_source, file_sha256(source / "math_graphics.py")])
    photo_path = project_dir / "media" / "photo.png"
    photo_hash = file_sha256(photo_path) if project.motion_style and photo_path.is_file() else None
    footage = {}
    if project.explainer_footage:
        footage = {name: file_sha256(media) for name in ("presenter", "screen")
                   if (media := project_dir / "media" / f"{name}.mp4").is_file()}
        if "presenter" not in footage:
            raise ValueError("The explainer is missing its original footage")
    rig = (root / "projects" / project.id / project.avatar.get("rig", "missing")).resolve()
    assets = root / "assets"
    logo_path = root / "web" / "assets" / "emblem.png"
    logo = logo_path if logo_path.is_file() else None
    logo_hash = file_sha256(logo) if logo else None
    def brand_video(kind: str, count: int) -> Path:
        key = stable_hash({"visual": visual_source, "kind": kind, "frames": count, "format": config,
                           "brand": brand, "logo": logo_hash, "draft": draft})
        path = work / f"brand-{kind}.mp4"
        from shutil import copyfile

        with cache.lock("brand", key):
            if not cache.valid("brand", key):
                folder = work / f"brand-{kind}"
                folder.mkdir()
                render_brand_clip(kind, config, count, folder / "clip.mp4", draft, logo, brand)
                cache.commit("brand", key, folder, ["clip.mp4"])
            copyfile(cache.entry("brand", key) / "clip.mp4", path)
        node_keys[f"brand:{kind}"] = key
        return path

    if intro_frames:
        videos.append(brand_video("intro", intro_frames))
    rig_info = validate_rig(rig) if rig.is_relative_to(assets) and (rig / "rig.yaml").is_file() else None
    rig_hash = stable_hash({
        path.name: file_sha256(path) for path in rig.iterdir()
        if path.is_file() and path.suffix in {".png", ".yaml"}
    }) if rig_info else None
    three_source, three_devices, three_look = None, [], None
    if project.explainer_renderer == "threejs":
        from sutramotion.nodes import three_film
        from sutramotion.nodes.three_looks import LOOKS, read_version

        three_source = three_film.fingerprint()
        three_look = read_version(project_dir)
    motion_scenes = {}
    if programmable:
        from sutramotion.motion_engine import render as motion_render
        from sutramotion.motion_engine.timeline import compile_scene

        motion_source = motion_render.fingerprint()

    def render_picture(scene_id):
        scene = scene_data[scene_id]
        motion = programmable is not None and scene["template"] == "Explainer"
        native = not motion and three_source is not None and scene["template"] == "Explainer"
        text = " ".join(segment["display_text"] for segment in scene["segments"])
        path = work / f"{scene_id}.mp4"
        cuemap = CueMap.model_validate(audio[scene_id][1]["cuemap"])
        scene_frames = cuemap.total_frames
        avatar_data = None
        if rig_info and scene["avatar_mode"] != "off" and not native:
            avatar_data = amplitude_visemes(audio[scene_id][0], cuemap)
        scene_photo, scene_photo_hash = photo_path, photo_hash if scene["params"].get("photo") else None
        if project.motion_style:
            from sutramotion.services.comfy_art import existing_art

            art = existing_art(project_dir, scene)
            if art.is_file():
                scene_photo, scene_photo_hash = art, file_sha256(art)
        scene_config = {**config, "film_photo": str(scene_photo)} if scene_photo_hash else config
        if native and three_look:
            scene_config = {**scene_config, "three_look": three_look}
        if scene.get("source_clips"):
            scene_config = {**scene_config, **{
                f"{name}_video": str(project_dir / "media" / f"{name}.mp4") for name in footage
            }}
        notes = (audit_layout(scene, text, scene_config, draft, logo, avatar_data is not None)
                 if project.motion_style and not native and not motion
                 and scene["template"] in {"Explainer", "FootageExplainer"} else [])
        picture = {name: value for name, value in scene.items() if name != "chapter"}
        item_marks = (three_film.spoken_marks(scene, cuemap, audio[scene_id][1].get("words") or
                                              align_proportional(audio[scene_id][1]["text_by_segment"], cuemap))
                      if native else None)
        visual_key = stable_hash({"source": visual_source, "scene": picture, "format": config,
                                  **({"three_look": [three_look, LOOKS[three_look][project.motion_style.preset]]}
                                     if native and three_look and project.motion_style else {}),
                                  "cuemap": cuemap.model_dump(mode="json"), "draft": draft, "visemes": avatar_data,
                                  "rig": rig_hash, "logo": logo_hash, "photo": scene_photo_hash, "footage": footage if scene.get("source_clips") else {},
                                  "compositor": file_sha256(Path(__file__).parents[1] / "avatar/compositor.py"),
                                  **({"three": three_source, "device": project.video_device,
                                      "marks": item_marks} if native else {})})
        namespace = "motion_visual_v1" if motion else "visual"
        outputs = ["scene.mp4", "scene.png", *(["device.txt"] if native else [])]
        if motion:
            from sutramotion.jobs.worker import JobRejected
            from sutramotion.motion_engine.assets import prepare_art
            from sutramotion.motion_engine.assurance import model as critic_model

            words_for_scene = audio[scene_id][1].get("words") or align_proportional(audio[scene_id][1]["text_by_segment"], cuemap)
            try:
                frame_plan = compile_scene(scene, programmable, cuemap, words_for_scene, config,
                                           draft=draft, avatar=bool(avatar_data), project=project_dir)
                if scene_photo_hash:
                    frame_plan["art"] = prepare_art(project_dir, scene_photo)
            except (ValueError, OSError) as exc:
                raise JobRejected(f"{scene_id} motion plan failed: {exc}") from exc
            visual_key = stable_hash({"motion": frame_plan, "renderer": motion_source, "format": config,
                                      "rig": rig_hash, "visemes": avatar_data, "photo": scene_photo_hash,
                                      "critic": critic_model() if programmable.visual_review else None})
            outputs.append("scene.qa.json")
        with cache.lock(namespace, visual_key):
            cached = cache.valid(namespace, visual_key)
            if not cached:
                folder = work / scene_id
                folder.mkdir()
                rendered = folder / "scene.mp4"
                avatar = None
                if avatar_data:
                    avatar = folder / "avatar.mkv"
                    band = config.get("avatar_band")
                    target = band[1] - band[0] if band else min(400, config["height"] // 3)
                    scale = target / max(rig_info["canvas"])
                    render_avatar(rig, avatar_data, scene_id, scene["avatar_expression"], avatar, scale)
                if motion:
                    try:
                        if programmable.visual_review:
                            motion_render.render_reviewed(frame_plan, rendered, config, root=root, avatar=avatar, cache=cache)
                        else:
                            motion_render.render(frame_plan, rendered, config, avatar=avatar, cache=cache)
                    except (ValueError, RuntimeError) as exc:
                        from sutramotion.jobs.worker import JobRejected

                        raise JobRejected(f"{scene_id} motion render failed: {exc}") from exc
                elif native:
                    device = three_film.render(scene, scene_config, cuemap, rendered, draft,
                                               device="cpu" if project.video_device == "cpu" else "auto",
                                               item_marks=item_marks)
                    (folder / "device.txt").write_text(device, encoding="utf-8")
                else:
                    render_scene(scene, text, scene_config, scene_frames, rendered, draft,
                                 avatar=avatar, logo=logo, cuemap=cuemap)
                cache.commit(namespace, visual_key, folder, outputs)
            from shutil import copyfile

            entry = cache.entry(namespace, visual_key)
            copyfile(entry / "scene.mp4", path)
            copyfile(entry / "scene.png", path.with_suffix(".png"))
            if native:
                three_devices.append((entry / "device.txt").read_text(encoding="utf-8"))
            if motion:
                style = frame_plan["style"]
                motion_scenes[scene_id] = {
                    "style": style["id"], "version": style["version"], "seed": frame_plan["seed"],
                    "component": frame_plan["component"]["component"], "component_version": frame_plan["component_version"],
                    "qa": json.loads((entry / "scene.qa.json").read_text(encoding="utf-8")),
                }
        return path, visual_key, notes, cached

    def frame_scene(scene_id):
        with build_step(progress, f"scene_render:{fmt}:{scene_id}"):
            return render_picture(scene_id)

    if scene_workers > 1 and len(order) > 1:
        with ThreadPoolExecutor(max_workers=scene_workers) as pool:
            jobs = [pool.submit(copy_context().run, frame_scene, scene_id) for scene_id in order]
            pictures = [job.result() for job in jobs]
    else:
        pictures = [frame_scene(scene_id) for scene_id in order]
    for scene_id, (path, visual_key, notes, _) in zip(order, pictures):
        node_keys[f"visual:{scene_id}"] = visual_key
        node_keys.update({f"tts:{key}": value for key, value in audio[scene_id][1].get("node_keys", {}).items()})
        layout_warnings.extend(notes)
        videos.append(path)
    if outro_frames:
        videos.append(brand_video("outro", outro_frames))
    pictures_seconds = perf_counter() - pictures_started
    mux_started = perf_counter()
    # Scene IDs are validated slugs and paths are relative to this concat list.
    concat = work / "concat.txt"
    concat.write_text("".join(f"file '{path.name}'\n" for path in videos), encoding="utf-8")
    body = work / "body.mp4"
    run_ffmpeg(["-f", "concat", "-safe", "1", "-i", str(concat), "-c", "copy", str(body)])

    srt, vtt = destination / "captions.srt", destination / "captions.vtt"
    srt.write_text(render_srt(captions), encoding="utf-8")
    vtt.write_text(render_vtt(captions), encoding="utf-8")
    filters = None
    if config["captions"].get("burn"):
        color = "#F58A07"
        if project.motion_style:
            from sutramotion.nodes.film_graphics import PALETTES, _readable

            color = _readable(project.motion_style.accent or PALETTES[project.motion_style.preset][3],
                              "#2B0A12", "#FFD182")
        (work / "captions.ass").write_text(
            render_ass(words, width=config["width"], height=config["height"],
                       band=config.get("caption_band"), color=color,
                       animate_scale=project.motion_style is None), encoding="utf-8",
        )
        # The motion clips already carry 30 fps timestamps. Changing color metadata
        # between a brand card and a scene can reinitialize the filter graph and
        # restart the setpts frame counter, dropping frames at the boundaries.
        filters = "ass=captions.ass" if motion_scenes else "setpts=N/(30*TB),ass=captions.ass"
    final = destination / "final.mp4"
    from sutramotion.gpu.video_encode import encode_video

    inputs = ["-i", str(body), "-i", str(master)]
    maps = ["-map", "0:v:0", "-map", "1:a:0"]
    if chapter_list:
        chapter_file = work / "chapters.ffmeta"
        chapter_file.write_text(ffmetadata(chapter_list), encoding="utf-8")
        inputs.extend(["-f", "ffmetadata", "-i", str(chapter_file), "-i", str(srt)])
        maps.extend(["-map", "3:s:0"])
        (destination / "chapters.txt").write_text("".join(
            f"{stamp(chapter['start'])[:8]} {chapter['title']}\n" for chapter in chapter_list), encoding="utf-8")
    subtitle_args = ["-map_chapters", "2", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng"] if chapter_list else []
    # The Windows FFmpeg 9.1 build can stall at 192 kb/s on a mono PCM master.
    bitrate = "160k" if os.name == "nt" and sf.info(master).channels == 1 else "192k"
    encoder, encoder_gpu, used_fallback = encode_video(
        root, fmt, work=work, filters=filters,
        inputs=[*inputs, *maps],
        prefer_gpu=project.video_device == "auto",
        output_args=[
        "-c:a", "aac", "-b:a", bitrate, "-ar", "48000", "-map_metadata",
        "2" if chapter_list else "-1", *subtitle_args,
        "-metadata", f"title={export_title}", "-movflags", "+faststart", str(final),
        ],
    )

    cover = destination / "cover.png"
    cover_config = storyboard.thumbnails.get(fmt)
    scene_id = cover_config.from_.scene if cover_config and cover_config.from_.scene in order else order[0]
    cover_size = (config["cover"]["width"], config["cover"]["height"])
    if cover_config:
        style_config = {"motion_style": config["motion_style"]} if project.motion_style else None
        cover_scene = scene_data[scene_id] if project.motion_style else None
        cover_body = "" if cover_scene else cover_config.title
        draw_card(cover_config.title, cover_body, *cover_size, draft=draft, logo=logo,
                  config=style_config, scene=cover_scene).save(cover)
    else:
        with Image.open(work / f"{scene_id}.png") as image:
            image.resize(cover_size, Image.Resampling.LANCZOS).save(cover)

    readings = measure(final, lufs, peak)
    audio_remastered = not sparse_audio and readings["input_tp"] > peak
    if audio_remastered:
        # AAC can overshoot the PCM master. Add measured headroom, keeping the rendered pictures.
        margin = max(1.75, readings["input_tp"] - peak + .75)
        remaster = master_for(max(-8., peak - margin))
        repaired = work / "remastered.mp4"
        run_ffmpeg(["-i", str(final), "-i", str(remaster), "-map", "0:v:0", "-map", "1:a:0",
                    "-map", "0:s?", "-map_chapters", "0", "-c", "copy", "-c:a", "aac",
                    "-b:a", bitrate, "-ar", "48000", "-movflags", "+faststart", str(repaired)])
        repaired.replace(final)
        readings = measure(final, lufs, peak)

    graphics = "gpu" if three_devices and set(three_devices) == {"gpu"} else "cpu"
    if motion_scenes:
        modes = {entry["qa"]["mode"] for entry in motion_scenes.values()}
        graphics = "mixed" if len(modes) > 1 else "browser auto" if modes == {"auto"} else "cpu"
    manifest = {
        "project_id": project.id, "build_class": plan["build_class"], "class_reasons": plan["class_reasons"],
        "format": fmt, "title": export_title, "fact_snapshot": project.fact_snapshot, "scenes": order,
        "config_hash": stable_hash({"project": project.model_dump(mode="json"), "format": config}),
        "git_commit": None, "tools": {"sutramotion": "0.4.0"}, "model_hashes": {},
        "gpu_uuids": [encoder_gpu] if encoder_gpu else [], "video_encoder": encoder,
        "render_devices": {"motion_graphics": graphics,
                           "final_encode": "gpu" if encoder_gpu else "cpu"},
        "audio_remastered": audio_remastered,
        "visual_cache_hits": sum(picture[-1] for picture in pictures),
        "stage_seconds": {"scene_audio": round(audio_seconds, 2), "audio_mastering": round(mastering_seconds, 2),
                          "scene_render": round(pictures_seconds, 2), "export_and_peak_check": round(perf_counter() - mux_started, 2)},
        "node_keys": node_keys, "warnings": [*warnings, *layout_warnings, *(
            [f"{fmt} GPU encoder was unavailable; used CPU export"] if used_fallback else []
        )], "duration_frames": frames,
        "brand_intro_frames": intro_frames, "brand_outro_frames": outro_frames,
        "created_at": datetime.now(UTC).isoformat(),
    }
    if chapter_list:
        manifest["chapters"] = chapter_list
    if motion_scenes:
        manifest["programmable_motion"] = {"revision":motion_revision, "renderer_hash":motion_source, "scenes":motion_scenes}
    if project.motion_style:
        manifest["motion_style"] = config["motion_style"]
        manifest["sound_design"] = project.explainer_audio
        manifest["narrated"] = not project.explainer_silent
        manifest["media_hashes"] = {"photo": photo_hash, "music": file_sha256(music) if music else None, **footage}
    manifest_path = destination / "manifest.public.json"
    manifest_text = json.dumps(manifest, indent=2)
    manifest_path.write_text(manifest_text, encoding="utf-8")
    cover_title = cover_config.title if cover_config else scene_data[scene_id]["title"]
    configured = project.privacy.get("denylist", Path("../../private/denylist.txt"))
    location = (root / "projects" / project.id / configured).resolve()
    denylist = load_denylist(root, location.relative_to(root / "private").as_posix())
    if scan(srt.read_text(encoding="utf-8") + manifest_text + project.title + cover_title, root=root, denylist=denylist,
            allow_percentages=project.explainer_script):
        raise ValueError("privacy re-scan failed on output text")

    qc = check_video(final, config["width"], config["height"])
    streams = {stream["codec_type"]: stream for stream in qc["probe"]["streams"]}
    video_frames = int(streams["video"]["nb_frames"])
    encoded_samples = round(float(streams["audio"]["duration"]) * 48000)
    qc["audio_metrics"] = {
        "lufs": readings["input_i"] if math.isfinite(readings["input_i"]) else None,
        "true_peak_dbtp": readings["input_tp"] if math.isfinite(readings["input_tp"]) else None,
    }
    if layout_warnings:
        qc["layout_warnings"] = layout_warnings
    qc["checks"].update(
        expected_frames=video_frames == frames,
        av_sync=abs(encoded_samples - total_samples) <= 1024,
        loudness=sparse_audio or abs(readings["input_i"] - lufs) <= 1,
        true_peak=readings["input_tp"] <= peak,
        caption_timeline=all(0 <= block.start < block.end <= frames for block in captions),
    )
    if chapter_list:
        found = qc["probe"].get("chapters", [])
        qc["checks"]["chapter_timeline"] = len(found) == len(chapter_list) and all(
            entry.get("tags", {}).get("title") == chapter["title"]
            and abs(float(entry["start_time"]) * 30 - chapter["start"]) <= 1
            and abs(float(entry["end_time"]) * 30 - chapter["end"]) <= 1
            for entry, chapter in zip(found, chapter_list)
        )
    qc["passed"] = all(qc["checks"].values())
    (destination / "qc.json").write_text(json.dumps(qc, indent=2), encoding="utf-8")
    if not qc["passed"]:
        failed = ", ".join(name for name, passed in qc["checks"].items() if not passed)
        raise RuntimeError(f"QC failed for {fmt}: {failed} (frames {video_frames}/{frames}, "
                           f"samples {encoded_samples}/{total_samples})")
    files = (final, srt, vtt, cover, manifest_path)
    if chapter_list:
        files += (destination / "chapters.txt",)
    (destination / "SHA256SUMS").write_text(
        "".join(f"{file_sha256(path)}  {path.name}\n" for path in files), encoding="utf-8",
    )
    return qc


def run_build(root: Path, project_id: str, formats: list[str] | None = None, *,
              preview: bool = False, scene: str | None = None, until: str | None = None,
              hook: str | None = None, db_path: Path | None = None, progress=None,
              motion_revision: str | None = None) -> dict:
    root = root.resolve()
    project_dir = rooted_project(root, project_id)
    project, storyboard, facts, lexicon = load_project(project_dir)
    from sutramotion.motion_engine.registry import read_manifest
    from sutramotion.motion_engine.revisions import revision

    programmable = read_manifest(project_dir) if motion_revision != "" else None
    pinned = revision(project_dir, project) if programmable else None
    if motion_revision and motion_revision != pinned:
        raise ValueError("Programmable Motion inputs changed after queueing. Queue a fresh build.")
    if programmable:
        explainer_ids = {item.id for item in storyboard.scenes if item.template == "Explainer"}
        if not explainer_ids or set(programmable.overrides) - explainer_ids:
            raise ValueError("Programmable Motion must address Explainer scenes in the current storyboard")
    plan, issues = compile_plan(project, storyboard, facts, lexicon, project_dir, draft=preview)
    if any(issue.code == "E_DRAFT_FACT" for issue in issues) and not preview:
        plan, issues = compile_plan(project, storyboard, facts, lexicon, project_dir, draft=True)
    blocking = [issue for issue in issues if issue.severity == "error"]
    if blocking:
        raise ValueError("compile failed: " + "; ".join(
            f"{issue.code} {issue.where}: {issue.message}" for issue in blocking
        ))
    selected = formats or project.formats
    if not selected or set(selected) - set(project.formats):
        raise ValueError("requested format is not enabled in project.yaml")
    if until not in {None, "plan", "scene_audio", "qc"}:
        raise ValueError("supported --until stages are plan, scene_audio, and qc")
    scenes = {item["id"]: item for item in plan["scenes"]}
    orders = {fmt: [item.id for item in storyboard.scenes_for(fmt, hook)] for fmt in selected}
    if scene is not None:
        orders = {fmt: [scene] for fmt, order in orders.items() if scene in order}
        if not orders:
            raise ValueError(f"scene {scene!r} is not in the requested cuts")
        plan["build_class"] = "draft"
        plan["class_reasons"].append("partial scene build")
    if any(not order for order in orders.values()):
        raise ValueError("a requested format has no scenes")
    summary = {"project_id": project.id, "plan_hash": plan["plan_hash"], "build_class": plan["build_class"]}
    if until == "plan":
        from sutramotion.compile.compiler import write_report

        write_report(project_dir, plan, issues)
        return summary
    profile = YAML(typ="safe").load((root / "config/formats.yaml").read_text(encoding="utf-8"))
    cache = Cache(root / "cache")
    settings = {"path": str(project_dir), "providers": project.providers.model_dump(), "cache": cache,
                "defaults": project.defaults.model_dump(), "silent": project.explainer_silent}
    build_root = project_dir / "build"
    build_root.mkdir(exist_ok=True)
    warnings = [issue.message for issue in issues]
    stages = {}
    with TemporaryDirectory(prefix=".render-", dir=build_root) as directory:
        work = Path(directory)
        audio = {}
        scene_ids = tuple(dict.fromkeys(scene_id for order in orders.values() for scene_id in order))
        audio_started = perf_counter()

        def prepare_audio(scene_id):
            with build_step(progress, f"scene_audio:{scene_id}"):
                path, meta, notes = create_scene_audio(scenes[scene_id], settings, work / "audio" / scene_id)
                samples, rate = sf.read(path, dtype="float32")
                if rate != 48000:
                    raise ValueError("scene audio must use 48 kHz")
                return samples, meta, notes

        with narration_session():
            if project.providers.align.name == "whisperx" and (os.cpu_count() or 1) >= 12 and len(scene_ids) > 1:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    jobs = [pool.submit(copy_context().run, prepare_audio, scene_id) for scene_id in scene_ids]
                    audio_results = [job.result() for job in jobs]
            else:
                audio_results = [prepare_audio(scene_id) for scene_id in scene_ids]
        for scene_id, (samples, meta, notes) in zip(scene_ids, audio_results):
            audio[scene_id] = samples, meta
            warnings.extend(notes)
            scenes[scene_id], cue_notes = resolve_visual_cues(scenes[scene_id], meta)
            warnings.extend(cue_notes)
        audio_seconds = perf_counter() - audio_started
        run_id = uuid4().hex[:12]
        if until == "scene_audio":
            output = build_root / "audio" / run_id
            output.parent.mkdir(exist_ok=True)
            (work / "audio").rename(output)
            return {**summary, "audio": str(output), "warnings": warnings}

        staging = work / "output"
        staging.mkdir()
        from sutramotion.gpu.video_encode import parallel_formats

        dual_format = not programmable and project.video_device == "auto" and parallel_formats(root, list(orders))
        worker_limit = 1 if programmable else min(4, max(1, (os.cpu_count() or 1) // (12 if dual_format else 6)))

        def render_one(fmt: str) -> dict:
            with build_step(progress, f"export:{fmt}"):
                config = dict(profile[fmt])
                if project.motion_style:
                    config["motion_style"] = project.motion_style.model_dump(exclude_none=True)
                    if scene:
                        config["sting_seconds"] = 0
                    if project.explainer_silent or project.explainer_footage:
                        config["captions"] = {**config["captions"], "burn": True}
                        if fmt == "youtube":
                            config.setdefault("content_band", (config["safe"]["top"], 815))
                            config.setdefault("caption_band", (815, 1035))
                return _render_format(work / fmt, staging / fmt, config, orders[fmt],
                                      scenes, audio, project, storyboard, plan, fmt, warnings, root, cache,
                                      scene_workers=worker_limit, audio_seconds=audio_seconds, progress=progress,
                                      programmable=programmable, motion_revision=pinned)

        if dual_format:
            with ThreadPoolExecutor(max_workers=2) as exports:
                pending = {fmt: exports.submit(copy_context().run, render_one, fmt) for fmt in orders}
                stages = {fmt: task.result() for fmt, task in pending.items()}
        else:
            stages = {fmt: render_one(fmt) for fmt in orders}
        if pinned and revision(project_dir, project) != pinned:
            raise ValueError("Programmable Motion inputs changed during rendering. Queue a fresh build.")
        output = build_root / "output" / plan["build_class"] / date.today().isoformat() / run_id
        output.parent.mkdir(parents=True, exist_ok=True)
        checkpoint()
        staging.rename(output)
    results = {}
    database = db_path or root / "data/sutramotion.db"
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database, timeout=10)) as db:
        db.executescript((Path(__file__).parents[1] / "db/schema.sql").read_text(encoding="utf-8"))
        for fmt, qc in stages.items():
            folder = output / fmt
            files = {"video": folder / "final.mp4", "captions": folder / "captions.srt",
                     "cover": folder / "cover.png", "manifest_public": folder / "manifest.public.json"}
            if project.motion_style:
                files["captions_vtt"] = folder / "captions.vtt"
            if (folder / "chapters.txt").is_file():
                files["chapters"] = folder / "chapters.txt"
            bundle_id = register(db, project.id, fmt, plan["build_class"], files, file_sha256(folder / "qc.json"))
            results[fmt] = {**{role: str(path) for role, path in files.items()},
                            "manifest": str(files["manifest_public"]), "qc": qc,
                            "class": plan["build_class"], "bundle_id": bundle_id}
    return {**summary, "formats": results, "warnings": warnings}

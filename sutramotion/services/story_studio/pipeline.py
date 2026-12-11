from __future__ import annotations

import math
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf

from sutramotion.engine.hashing import file_sha256, stable_hash
from sutramotion.jobs.cancellation import checkpoint
from sutramotion.jobs.queue import JobQueue
from sutramotion.jobs.worker import JobRejected, stage
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.media.probe import probe
from sutramotion.media.wav import assemble_scene, normalize
from sutramotion.models.cuemap import SAMPLES_PER_FRAME
from sutramotion.nodes.captions import FPS, make_captions, render_srt, render_vtt
from sutramotion.providers.tts import kokoro
from sutramotion.services.story_studio.art import keyframe
from sutramotion.services.story_studio.assurance import speech_review, visual_review
from sutramotion.services.story_studio.contracts import Channel, Script, Shot
from sutramotion.services.story_studio.planning import (
    ATTEMPTS,
    channel_of,
    discover,
    finding,
    plan,
    spoken,
)
from sutramotion.services.story_studio.store import Store, dump, now, requirements

RENDER_VERSION = "1"
CANVAS = {"youtube": (1920, 1080), "reel": (1080, 1920)}
DELIVERY_FILES = {"video": "episode.mp4", "captions": "captions.vtt", "subtitles": "captions.srt",
                  "cover": "cover.png", "manifest": "manifest.json"}


def files_ok(folder: Path, files: dict) -> bool:
    return bool(files) and all((folder / name).is_file() and file_sha256(folder / name) == digest
                               for name, digest in files.items())


def promote(staging: Path, folder: Path, names) -> dict:
    files = {}
    for name in names:
        checkpoint()
        files[name] = file_sha256(staging / name)
        os.replace(staging / name, folder / name)
    return files


def voice_scene(store: Store, folder: Path, episode_id: str, index: int,
                channel: Channel, scene: Shot, cast: dict) -> dict:
    name = f"audio-{index}.wav"
    key = stable_hash({"version": RENDER_VERSION, "mode": channel.audio, "lines": scene.model_dump()["lines"],
                       "texts": [spoken(channel, line) for line in scene.lines],
                       "voices": [cast[line.speaker]["voice"] for line in scene.lines]})
    saved = store.get(episode_id, f"voice:{index}")
    if saved and saved["key"] == key and files_ok(folder, saved["files"]):
        return saved
    with TemporaryDirectory(prefix=".voice-", dir=folder) as scratch:
        staging = Path(scratch)
        clips = []
        for sequence, line in enumerate(scene.lines, 1):
            checkpoint()
            text = spoken(channel, line)
            if channel.audio == "kokoro":
                wave = staging / "voice.wav"
                kokoro.synthesize(text, wave, cast[line.speaker]["voice"])
                samples, sample_rate = sf.read(wave, dtype="float32")
                if sample_rate != 48000 or samples.ndim != 1:
                    raise JobRejected(f"Scene {index} narration has an unexpected audio format")
                samples, warnings = normalize(samples)
                if not samples.size or warnings or not np.any(samples):
                    raise JobRejected(f"Scene {index} narration is silent or clipped")
                samples = samples * (0.72 / float(np.max(np.abs(samples))))
            else:
                seconds = max(1.2, len(text.split()) / 2.6)
                samples = np.zeros(round(48000 * seconds), dtype=np.float32)
            clips.append((str(sequence), samples))
        samples, timeline = assemble_scene(clips, head_frames=8, gap_frames=7, tail_frames=10)
        sf.write(staging / name, samples, 48000, subtype="FLOAT")
        result = {"key": key, "name": name, "timeline": timeline, "files": promote(staging, folder, [name])}
    store.put(episode_id, f"voice:{index}", result)
    return result


def render_scene(store: Store, folder: Path, episode_id: str, index: int,
                 channel: Channel, cast: dict, scene: Shot, voice: dict, frames: int, variant: int = 1) -> dict:
    suffix = str(index) if variant == 1 else f"{index}-{variant}"
    image, video = f"scene-{suffix}.png", f"scene-{suffix}.mp4"
    width, height = CANVAS[channel.format]
    motion_key = {}
    if channel.animation != "existing":
        from sutramotion.motion_engine import render as motion_render
        from sutramotion.motion_engine.story import plan as story_plan

        motion_key = {"animation": channel.animation, "motion_engine": motion_render.fingerprint()}
    key = stable_hash({"version": RENDER_VERSION, "scene": scene.model_dump(),
                       "cast": [cast[slug] for slug in scene.cast], "voice": voice["files"], "frames": frames,
                       "canvas": [width, height], "palette": channel.palette, "background": channel.background,
                       "variant": variant, **motion_key,
                       "checkpoint": os.environ.get("SUTRAMOTION_COMFYUI_CHECKPOINT") if channel.background == "comfyui" else None})
    saved = store.get(episode_id, f"render:{suffix}")
    if saved and saved["key"] == key and files_ok(folder, saved["files"]):
        return saved
    with TemporaryDirectory(prefix=".scene-", dir=folder) as scratch:
        staging = Path(scratch)
        attempt = 1
        if channel.animation in {"existing", "hybrid"}:
            for attempt in range(1, 3):
                try:
                    keyframe(store.root, channel, cast, scene, (width, height), staging / image, variant)
                    break
                except (RuntimeError, OSError):
                    if attempt == 2:
                        raise
                    checkpoint()
        if motion_key:
            payload = story_plan(staging / image, channel, cast, scene, voice["timeline"], frames, (width, height))
            try:
                qa = motion_render.render(payload, staging / video, {})
            except (ValueError, RuntimeError) as exc:
                raise JobRejected(f"Scene {index} animation failed: {exc}") from exc
        else:
            # Oversample the input to avoid visible integer-pixel steps during the push-in.
            amount = .07 if scene.framing == "close" else .045
            zoom = (f"scale={width * 2}:{height * 2}:flags=bicubic,"
                    f"zoompan=z='1+{amount}*on/{frames}':x='iw/2-iw/zoom/2':"
                    f"y='ih/2-ih/zoom/2':d={frames}:s={width}x{height}:fps={FPS}")
            run_ffmpeg(["-v", "error", "-filter_threads", "2", "-i", image, "-vf", zoom,
                        "-frames:v", str(frames), "-c:v", "libx264", "-threads", "3",
                        "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "19", video],
                       cwd=staging, timeout=180)
        result = {"key": key, "image": image, "video": video, "frames": frames,
                  "files": promote(staging, folder, [image, video]), "art_attempts": attempt}
        if motion_key:
            result["motion"] = qa
    store.put(episode_id, f"render:{suffix}", result)
    return result


def technical_checks(path: Path, channel: Channel, expected_frames: int) -> list[dict]:
    media = probe(path)
    video = next((item for item in media["streams"] if item["codec_type"] == "video"), {})
    audio = next((item for item in media["streams"] if item["codec_type"] == "audio"), {})
    duration = float(media["format"].get("duration", 0))
    timing = (math.isfinite(duration)
              and abs(duration - expected_frames / FPS) <= 2 / FPS
              and channel.min_seconds - 2/FPS <= duration <= channel.max_seconds + 2/FPS)
    width, height = CANVAS[channel.format]
    format_ok = (video.get("width"), video.get("height"), video.get("r_frame_rate"),
                 video.get("codec_name"), audio.get("codec_name"), audio.get("sample_rate")) == (
                     width, height, f"{FPS}/1", "h264", "aac", "48000")
    # A broken stream can pass a metadata probe. Decode all frames and samples.
    run_ffmpeg(["-v", "error", "-xerror", "-threads", "3", "-i", str(path), "-map", "0:v:0",
                "-map", "0:a:0", "-f", "null", "-"], timeout=180)
    return [
        finding("format", format_ok, f"{width}×{height}, {FPS} fps, H.264 and 48 kHz AAC",
                "Media streams do not match the channel format"),
        finding("duration", timing, f"Measured {duration:.2f} seconds", f"Measured {duration:.2f} seconds outside target"),
        finding("decode", True, "Video and audio fully decoded", ""),
    ]


def deliver(store: Store, folder: Path, episode_id: str, channel: Channel,
            snapshot: dict, approved: dict, script: Script, voice: list[dict], renders: list[dict]) -> None:
    key = stable_hash({"version": RENDER_VERSION, "script": approved, "scenes": renders})
    previous = store.get(episode_id, "delivery")
    if previous and previous["key"] == key and files_ok(folder, previous["files"]):
        return
    names = DELIVERY_FILES
    with TemporaryDirectory(prefix=".delivery-", dir=folder) as scratch:
        staging = Path(scratch)
        listing = folder / "concat.txt"
        listing.write_text("".join(f"file '{item['video']}'\n" for item in renders), encoding="utf-8")
        # Encode the complete soundtrack once so codec priming occurs only at the start.
        mix = []
        captions, offset = [], 0
        for scene, audio, render in zip(script.scenes, voice, renders):
            checkpoint()
            texts = {str(sequence): spoken(channel, line) for sequence, line in enumerate(scene.lines, 1)}
            timings = [{**segment, "start": segment["start"] + offset} for segment in audio["timeline"]["segments"]]
            captions.extend(make_captions(texts, timings))
            data, _ = sf.read(folder / audio["name"], dtype="float32")
            mix.append(np.pad(data, (0, render["frames"] * SAMPLES_PER_FRAME - len(data))))
            offset += render["frames"]
        sf.write(staging / "mix.wav", np.concatenate(mix), 48000, subtype="FLOAT")
        run_ffmpeg(["-v", "error", "-f", "concat", "-safe", "1", "-i", str(listing),
                    "-i", "mix.wav", "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
                    "-b:a", "160k", "-movflags", "+faststart", names["video"]], cwd=staging, timeout=180)
        checks = technical_checks(staging / names["video"], channel, offset)
        visual_scores = [item["visual"] for item in renders if "visual" in item]
        checks.append(finding("visual", True, " · ".join(item["observation"] for item in visual_scores), "")
                      if visual_scores else {"id": "visual", "outcome": "unverified",
                                             "observation": "Independent visual review is disabled", "scenes": []})
        if channel.verify_speech:
            checks.append(speech_review(store.root, staging, channel, script))
        elif channel.audio == "kokoro":
            checks.append({"id": "speech", "outcome": "unverified",
                           "observation": "Transcription-based dialogue verification is disabled", "scenes": []})
        store.put(episode_id, "technical", checks)
        if any(item["outcome"] == "fail" for item in checks):
            raise JobRejected("The rendered episode failed its media checks")
        (staging / names["captions"]).write_text(render_vtt(captions), encoding="utf-8")
        (staging / names["subtitles"]).write_text(render_srt(captions), encoding="utf-8")
        shutil.copyfile(folder / renders[0]["image"], staging / names["cover"])
        used_claims = {line.claim_id for scene in script.scenes for line in scene.lines if line.claim_id}
        manifest = {"episode_id": episode_id, "title": script.title, "created_at": now(),
                    "channel": {"id": channel.id, "version": snapshot["channel"]["version"]},
                    "characters": [{"id": item["id"], "version": item["version"]} for item in snapshot["cast"]],
                    "format": channel.format, "duration_seconds": offset / FPS, "audio": channel.audio,
                    "background": channel.background, "render_version": RENDER_VERSION,
                    "script_score": approved["score"], "models": {k: approved[k] for k in ("writer", "critic")},
                    "prompt_version": approved["prompt_version"], "requirements": requirements(channel, snapshot["brief"], snapshot["topic"]),
                    "findings": approved["findings"] + checks,
                    "sources": [item.model_dump(exclude={"quotation"}) for item in channel.evidence if item.id in used_claims]}
        manifest["sha256"] = {name: file_sha256(staging / name) for name in names.values() if name != names["manifest"]}
        if channel.animation != "existing":
            manifest["programmable_motion"] = {"mode":channel.animation, "scenes":[item["motion"] for item in renders]}
        (staging / names["manifest"]).write_text(dump(manifest), encoding="utf-8")
        files = promote(staging, folder, names.values())
    store.put(episode_id, "delivery", {"key": key, "files": files, "manifest": manifest})


def run_episode(root: Path, queue: JobQueue, job: dict) -> None:
    store = Store(root, queue)
    episode_id = job["project_id"]
    snapshot = store.episode(episode_id)["snapshot"]
    channel = channel_of(snapshot)
    cast = {item["id"]: item for item in snapshot["cast"]}
    history = store.history(episode_id, channel.id)
    folder = store.directory(episode_id)
    folder.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(folder).free < 512 * 1024**2:
        raise RuntimeError("Story Studio requires at least 512 MB of free disk space")
    job_id = job["id"]
    with stage(queue, job_id, "Concepts"):
        concepts = discover(store, episode_id, channel, snapshot, history)
    while True:
        with stage(queue, job_id, "Script and evidence"):
            approved = plan(store, episode_id, channel, snapshot, concepts, history)
            script = Script.model_validate(approved["script"])
        voice = []
        for index, scene in enumerate(script.scenes, 1):
            with stage(queue, job_id, f"Scene {index} audio"):
                voice.append(voice_scene(store, folder, episode_id, index, channel, scene, cast))
        frames = [item["timeline"]["total_frames"] for item in voice]
        total_frames = sum(frames)
        if total_frames <= channel.max_seconds * FPS:
            break
        message = (f"Dialogue runs {total_frames / FPS:.1f} seconds. Shorten the spoken lines to fit "
                   f"the {channel.max_seconds}-second maximum.")
        store.put(episode_id, "technical", [finding("duration", False, "", message)])
        store.return_script(episode_id, approved, message)
        if approved["attempt"] >= ATTEMPTS:
            raise JobRejected(message)
    extra, remainder = divmod(max(0, channel.min_seconds * FPS - total_frames), len(frames))
    renders = []
    for index, (scene, audio, count) in enumerate(zip(script.scenes, voice, frames), 1):
        with stage(queue, job_id, f"Scene {index} animation"):
            renders.append(render_scene(store, folder, episode_id, index, channel, cast, scene, audio,
                                        count + extra + (index <= remainder)))
        if channel.review_visuals:
            with stage(queue, job_id, f"Scene {index} visual review"):
                result = visual_review(store, episode_id, index, folder, channel, cast, scene, renders[-1])
                if result["outcome"] != "pass" and channel.background == "comfyui":
                    renders[-1] = render_scene(store, folder, episode_id, index, channel, cast, scene, audio,
                                               count + extra + (index <= remainder), variant=2)
                    result = visual_review(store, episode_id, index, folder, channel, cast, scene, renders[-1])
                if result["outcome"] != "pass":
                    store.put(episode_id, "technical", [result])
                    raise JobRejected(result["observation"])
                renders[-1]["visual"] = result
    with stage(queue, job_id, "Export and full decode"):
        deliver(store, folder, episode_id, channel, snapshot, approved, script, voice, renders)

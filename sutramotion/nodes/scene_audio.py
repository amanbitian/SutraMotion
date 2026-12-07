from __future__ import annotations

import json
import hashlib
from pathlib import Path
import subprocess
from functools import lru_cache

import numpy as np
import soundfile as sf

from sutramotion.engine.cache import Cache
from sutramotion.engine.hashing import file_sha256, stable_hash
from sutramotion.media.wav import assemble_scene, lead_seconds, normalize
from sutramotion.models.cuemap import Words
from sutramotion.nodes.timing import make_cuemap
from sutramotion.providers.align.proportional import align_proportional, fit_words
from sutramotion.providers.tts import espeak, kokoro
from sutramotion.providers.tts.recorded import load_recording
from sutramotion.services.takes import accepted_take, all_takes


@lru_cache(maxsize=16)
def _digest(path: Path, size: int, modified: int) -> str:
    return file_sha256(path)


def _fingerprint(path: Path) -> str | None:
    if not path.is_file():
        return None
    stat = path.stat()
    return _digest(path, stat.st_size, stat.st_mtime_ns)


def _synthesis_inputs(provider: dict, project: Path, scene_id: str, segment_id: str) -> dict:
    name = provider["name"]
    if name == "kokoro":
        voice = provider.get("voice") or "am_michael"
        paths = [kokoro.MODEL / "kokoro-v1_0.pth", kokoro.MODEL / "config.json",
                 kokoro.MODEL / "voices" / f"{voice}.pt", Path(kokoro.__file__),
                 Path(kokoro.__file__).with_name("kokoro_worker.py")]
    elif name == "espeak":
        executable = espeak.executable()
        paths = [Path(executable)] if executable else []
    elif name == "recorded":
        paths = [project / "recordings" / scene_id / f"{segment_id}.wav"]
    else:
        return {}
    return {"provider": provider, "implementation": _fingerprint(Path(__file__)),
            "files": [_fingerprint(path) for path in paths]}


def _align_cached(path, audio, cuemap, spoken, texts, align, cache):
    from sutramotion.providers.align import whisperx

    if not cache:
        return whisperx.align_words(path, cuemap, spoken, texts, align)
    model = whisperx.model_path()
    pcm = hashlib.sha256(memoryview(np.ascontiguousarray(audio)).cast("B")).hexdigest()
    key = stable_hash({"pcm": pcm, "cue_map": cuemap.model_dump(),
                       "spoken": spoken, "display": texts, "provider": align,
                       "files": [_fingerprint(item) for item in (
                           Path(whisperx.__file__), Path(whisperx.__file__).with_name("whisperx_worker.py"),
                           model / "model.safetensors", model / "config.json")]})
    with cache.lock("alignment", key):
        if not cache.valid("alignment", key):
            words = whisperx.align_words(path, cuemap, spoken, texts, align)
            (path.parent / "aligned.json").write_text(
                Words(scene_id=cuemap.scene_id, source="whisperx", words=words).model_dump_json(), encoding="utf-8")
            cache.commit("alignment", key, path.parent, ["aligned.json"])
        return Words.model_validate_json((cache.entry("alignment", key) / "aligned.json").read_text(
            encoding="utf-8")).words


def synthesize_segment(project: Path, scene_id: str, segment: dict, provider: dict,
                       output: Path) -> tuple[str, list[str]]:
    name = provider["name"]
    text = segment["spoken_text"]
    output.parent.mkdir(parents=True, exist_ok=True)
    warnings: list[str] = []
    if name == "recorded":
        raw = load_recording(project / "recordings" / scene_id / f"{segment['id']}.wav")
    else:
        raw_wav = output.with_suffix(".raw.wav")
        try:
            if name == "kokoro":
                try:
                    kokoro.synthesize(text, raw_wav, provider.get("voice") or "am_michael")
                except (RuntimeError, subprocess.TimeoutExpired) as exc:
                    try:
                        espeak.synthesize(text, raw_wav)
                    except (RuntimeError, subprocess.TimeoutExpired):
                        raise RuntimeError(f"Kokoro and espeak-ng could not generate draft narration. {str(exc)[-300:]}") from exc
                    name = "espeak"
                    warnings.append("Kokoro failed; used espeak-ng for draft narration")
            elif name == "espeak":
                espeak.synthesize(text, raw_wav, provider.get("voice") or "en-us")
            elif name == "qwen3tts":
                from sutramotion.providers.tts.qwen import synthesize

                synthesize(project, text, raw_wav, provider)
            elif name == "voxcpm":
                from sutramotion.providers.tts.voxcpm import synthesize

                synthesize(project, text, raw_wav, provider)
            else:
                raise ValueError(f"unsupported TTS provider: {name}")
            raw, rate = sf.read(raw_wav, dtype="float32", always_2d=True)
            if rate != 48000:
                raise ValueError("TTS worker must return 48 kHz audio")
            raw = raw.mean(axis=1)
        finally:
            raw_wav.unlink(missing_ok=True)
    samples, notes = normalize(raw)
    if not len(samples) or not samples.any():
        raise ValueError(f"narration is silent for {scene_id}/{segment['id']}")
    sf.write(output, samples, 48000, subtype="FLOAT")
    spoken = output.with_suffix(".raw.words.json")
    if spoken.is_file():
        cut = lead_seconds(raw)
        output.with_suffix(".words.json").write_text(json.dumps(
            [[word, max(0, start - cut), max(0, end - cut)] for word, start, end in
             json.loads(spoken.read_text(encoding="utf-8"))]), encoding="utf-8")
        spoken.unlink()
    return name, [*warnings, *notes]


def create_scene_audio(scene: dict, project: dict, workdir: Path) -> tuple[Path, dict, list[str]]:
    workdir.mkdir(parents=True, exist_ok=True)
    project_dir = Path(project["path"])
    recorded_takes = all_takes(project_dir)
    provider = project["providers"]["tts"]
    segments, texts, warnings, gaps = [], {}, [], []
    node_keys = {}
    voice_times = {}  # segment id -> [word, start, end] in seconds, when the voice engine reports them
    cache = project.get("cache")
    clips = scene.get("source_clips", [])
    if clips:
        from sutramotion.services.footage import Clip

        clips = [Clip.model_validate(clip) for clip in clips]
    for segment in scene["segments"]:
        segment_id = segment["id"]
        texts[segment_id] = segment["display_text"]
        if clips:
            from sutramotion.services.footage import clip_audio

            source = project_dir / "media" / "presenter.wav"
            samples = clip_audio(source, clips[len(segments)])
            segments.append((segment_id, samples))
            gaps.append(segment.get("gap_frames", project["defaults"]["gap_frames"]))
            continue
        if project.get("silent"):
            duration = max(1.1, len(texts[segment_id].split()) / 1.9)
            segments.append((segment_id, np.zeros(round(48000 * duration), dtype=np.float32)))
            gaps.append(segment.get("gap_frames", project["defaults"]["gap_frames"]))
            continue
        key = f'{scene["id"]}/{segment_id}'
        saved = accepted_take(project_dir, recorded_takes.get(key), segment["spoken_text"], provider["name"])
        if saved:
            output = saved[1]
        else:
            output = workdir / f"{segment_id}.wav"
            inputs = _synthesis_inputs(provider, project_dir, scene["id"], segment_id) if cache else {}
            if inputs:
                inputs["spoken_text"] = segment["spoken_text"]
                audio_key = stable_hash(inputs)
                with cache.lock("tts", audio_key):
                    if cache.valid("tts", audio_key):
                        output = cache.entry("tts", audio_key) / "clip.wav"
                    else:
                        folder = workdir / segment_id
                        folder.mkdir()
                        output = folder / "clip.wav"
                        actual, notes = synthesize_segment(project_dir, scene["id"], segment, provider, output)
                        warnings.extend(notes)
                        if actual == provider["name"] and not notes:
                            made = [name for name in ("clip.wav", "clip.words.json") if (folder / name).is_file()]
                            cache.commit("tts", audio_key, folder, made, inputs=inputs)
                        else:
                            audio_key = None
                if audio_key:
                    node_keys[key] = audio_key
            else:
                _, notes = synthesize_segment(project_dir, scene["id"], segment, provider, output)
                warnings.extend(notes)
        segments.append((segment_id, load_recording(output)))
        if output.with_suffix(".words.json").is_file():
            voice_times[segment_id] = json.loads(output.with_suffix(".words.json").read_text(encoding="utf-8"))
        gaps.append(segment.get("gap_frames", project["defaults"]["gap_frames"]))
    head, tail = scene["head_frames"], scene["tail_frames"]
    audio, meta = assemble_scene(segments, head, gaps, tail)
    path = workdir / "scene.wav"
    sf.write(path, audio, 48000, subtype="FLOAT")
    cues = {segment["id"]: segment["cue"] for segment in scene["segments"]}
    timings = [(item["id"], cues[item["id"]], item["samples"]) for item in meta["segments"]]
    cuemap = make_cuemap(scene["id"], timings, head, gaps, tail)
    (workdir / "cuemap.json").write_text(cuemap.model_dump_json(indent=2), encoding="utf-8")
    align = project["providers"].get("align", {"name": "none"})
    source = "proportional"
    words = []
    if clips:
        from sutramotion.services.footage import aligned_clip_words

        words = aligned_clip_words(clips, cuemap.segments)
        source = "faster-whisper" if words else "proportional"
    elif voice_times:
        # The voice engine knows exactly when it said each word; nothing needs to listen for it afterwards.
        words = fit_words(texts, cuemap, {
            item.id: [(item.start / 30 + start, item.start / 30 + end) for _, start, end in voice_times.get(item.id, [])]
            for item in cuemap.segments})
        source = "kokoro"
    elif align["name"] == "whisperx" and not project.get("silent"):
        try:
            spoken = {segment["id"]: segment["spoken_text"] for segment in scene["segments"]}
            words = _align_cached(path, audio, cuemap, spoken, texts, align, cache)
            source = "whisperx"
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
            warnings.append("WhisperX alignment unavailable; caption timings are proportional")
    elif not project.get("silent") and align["name"] not in {"none", "proportional"}:
        warnings.append("Unknown alignment provider; caption timings are proportional")
    if not words:
        words = align_proportional(texts, cuemap)
    word_map = Words(scene_id=scene["id"], source=source, words=words)
    (workdir / "words.json").write_text(word_map.model_dump_json(indent=2), encoding="utf-8")
    return path, {"cuemap": cuemap.model_dump(mode="json"), "text_by_segment": texts,
                  "audio_meta": meta, "words": words, "alignment_source": source, "node_keys": node_keys}, warnings

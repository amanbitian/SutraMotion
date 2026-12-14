"""Compile a validated timeline to a bounded local FFmpeg composition."""
from __future__ import annotations

import hashlib
import json
import math
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path, PurePath
from tempfile import TemporaryDirectory

from sutramotion.gpu.editor_video import (
    Encoder,
    Encoding,
    Lane,
    encode_graph,
    video_role,
)
from sutramotion.jobs.worker import JobRejected
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.media.loudness import measure
from sutramotion.services.ai_editor import media
from sutramotion.services.ai_editor.hud_cleanup import hud_filters
from sutramotion.services.ai_editor.store import write_json
from sutramotion.services.ai_editor.timeline import Clip, Cue, Profile, Timeline

RENDER_VERSION = 8


@dataclass(frozen=True)
class Span:
    clip: Clip
    start: int
    end: int
    source_ms: int
    clip_offset_ms: int


def seconds(ms: float) -> str:
    return f"{ms / 1000:.6f}"


def spans(timeline: Timeline, left: int, right: int):
    for track in timeline.active_tracks():
        for clip in track.clips:
            begin, end = max(left, clip.start_ms), min(right, clip.end_ms)
            if begin < end:
                source_ms = clip.source_in_ms + round((begin - clip.start_ms) * Fraction(str(clip.speed)))
                yield track.kind, Span(clip, begin - left, end - left, source_ms, begin - clip.start_ms)


def atempo(speed: float) -> list[str]:
    factors = []
    while speed > 2:
        factors.append("atempo=2")
        speed /= 2
    while speed < .5:
        factors.append("atempo=.5")
        speed *= 2
    return [*factors, f"atempo={speed:.9f}"]


def fades(span: Span, *, audio: bool) -> list[str]:
    """Evaluate fade timing against the original clip clock, including sliced previews."""
    clip = span.clip
    if not (clip.fade_in_ms or clip.fade_out_ms):
        return []
    if audio:
        # All inputs were already resampled to exactly 48 kHz.
        filters = ["asettb=1/48000", f"asetpts=N+{span.clip_offset_ms * 48}"]
        effect, modifier = "afade", "curve=tri"
    else:
        filters = ["settb=AVTB", f"setpts=PTS-STARTPTS+{span.clip_offset_ms * 1000}"]
        effect, modifier = "fade", "alpha=1"
    if clip.fade_in_ms:
        filters.append(f"{effect}=t=in:st=0:d={seconds(clip.fade_in_ms)}:{modifier}")
    if clip.fade_out_ms:
        start = seconds(clip.duration_ms - clip.fade_out_ms)
        filters.append(f"{effect}=t=out:st={start}:d={seconds(clip.fade_out_ms)}:{modifier}")
    if audio:
        filters.append("asetpts=N")
    return filters


def caption_time(ms: int, separator: str = ".") -> str:
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}{separator}{ms % 1000:03}"


def write_captions(folder: Path, profile: Profile, cues: list[Cue], left: int, right: int) -> None:
    dialogues, srt, vtt = [], [], ["WEBVTT\n"]
    for cue in sorted(cues, key=lambda value: value.start_ms):
        start, end = max(cue.start_ms, left) - left, min(cue.end_ms, right) - left
        if start >= end:
            continue
        plain = cue.text.replace("\r", "").replace("\x00", "").strip()
        plain = "\n".join(line for line in plain.splitlines() if line.strip())
        encoded = plain.translate(str.maketrans({"{": "｛", "}": "｝", "\\": "＼"})).replace("\n", r"\N")
        tag = lambda value: caption_time(value)[:-1]
        dialogues.append(f"Dialogue: 0,{tag(start)},{tag(end)},Default,,0,0,0,,{encoded}")
        srt.append(f"{len(dialogues)}\n{caption_time(start, ',')} --> {caption_time(end, ',')}\n{plain}")
        vtt.append(f"{caption_time(start)} --> {caption_time(end)}\n{plain.replace('&', '&amp;').replace('<', '&lt;')}")
    style = (f"Style: Default,Arial,{round(profile.height * .049)},&H00FFFFFF,&H00FFFFFF,&H00000000,"
             f"&H78000000,-1,0,0,0,100,100,0,0,1,2,1,2,{round(profile.width*.09)},"
             f"{round(profile.width*.09)},{round(profile.height*.10)},1")
    header = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {profile.width}\nPlayResY: {profile.height}\nWrapStyle: 0\n"
              "[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,"
              "Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,"
              "MarginR,MarginV,Encoding\n" + style + "\n[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n")
    (folder / "captions.ass").write_text(header + "\n".join(dialogues) + "\n", encoding="utf-8")
    (folder / "captions.srt").write_text("\n\n".join(srt) + "\n", encoding="utf-8")
    (folder / "captions.vtt").write_text("\n\n".join(vtt) + "\n", encoding="utf-8")


def compile_graph(timeline: Timeline, assets: dict, source: Callable[[dict], PurePath], profile: Profile,
                  left: int, right: int, has_captions: bool, *, audio_only: bool = False, motion=None) -> tuple[list[str], str, bool]:
    from sutramotion.services.ai_editor.motion import audio_volume
    width, height, fps = profile.width, profile.height, profile.fps
    length = seconds(right - left)
    graph = [] if audio_only else [f"color=c=0x101216:s={width}x{height}:r={fps}:d={length},format=yuv420p[base]"]
    command = ["-v", "error", "-nostdin", "-filter_complex_threads", "2"]
    video, audio = "base", []
    for index, (kind, span) in enumerate(spans(timeline, left, right)):
        clip = span.clip
        asset = assets[clip.asset_id]
        path = source(asset)
        picture = kind == "video" and not audio_only
        still = asset["kind"] == "image"
        source_length = min(clip.source_out_ms - span.source_ms, math.ceil((span.end - span.start) * clip.speed))
        if source_length <= 0:
            raise ValueError("Selected range cannot be mapped to its source")
        duration = seconds(span.end - span.start)
        command += [*media.safe_input(path), "-threads", "1"]
        if not still:
            command += ["-ss", seconds(span.source_ms), "-t", seconds(source_length + 250)]
        command += ["-i", str(path)]
        if picture:
            if asset.get("color_transfer") in {"smpte2084", "arib-std-b67"}:
                raise ValueError("HDR source needs a local tone-mapped SDR copy for this renderer")
            filters = ([] if still else [f"trim=duration={seconds(source_length)}"])
            filters += [f"setpts=(PTS-STARTPTS)/{clip.speed:.9f}"]
            if clip.hud_cleanup:
                filters += hud_filters(clip.hud_cleanup, asset["width"], asset["height"])
            if clip.crop:
                crop = clip.crop
                filters += [f"crop=iw*{crop.width:.9f}:ih*{crop.height:.9f}:iw*{crop.x:.9f}:ih*{crop.y:.9f}"]
            ratio = "increase" if clip.fit == "cover" else "decrease"
            filters += ["scale=ceil(iw*sar/2)*2:ih", "setsar=1",
                        f"scale={width}:{height}:force_original_aspect_ratio={ratio}:force_divisible_by=2"]
            if clip.fit == "cover":
                filters += [f"crop={width}:{height}"]
            filters.append("format=yuva420p")
            if clip.grade:
                grade = clip.grade
                # Preserve alpha and leave channels at their original values when their controls are neutral.
                channels = []
                if grade.brightness != 0 or grade.contrast != 1:
                    channels.append(f"y=(val-125.5)*{grade.contrast:.9f}+125.5+{grade.brightness * 219:.9f}")
                if grade.saturation != 1:
                    chroma = f"(val-128)*{grade.saturation:.9f}+128"
                    channels.extend([f"u={chroma}", f"v={chroma}"])
                filters.append("lutyuv=" + ":".join(channels))
            filters += ["fps=" + str(fps), f"tpad=stop_mode=clone:stop_duration={duration}",
                        f"trim=duration={duration}", *fades(span, audio=False), f"setpts=PTS-STARTPTS+{seconds(span.start)}/TB"]
            if clip.opacity != 1:
                filters += [f"colorchannelmixer=aa={clip.opacity:.9f}", "format=yuva420p"]
            # Hold the last decoded frame inside the clip if its millisecond span
            # ends between output frames. The interval below still gates the overlay.
            graph += [f"[{index}:{asset['video_index']}]{','.join(filters)}[v{index}]",
                      (f"[{video}][v{index}]overlay=(W-w)/2:(H-h)/2:eof_action=repeat:repeatlast=1:"
                       f"enable='gte(t,{seconds(span.start)})*lt(t,{seconds(span.end)})'[out{index}]")]
            video = f"out{index}"
        audio_lengths = asset.get("audio_durations_ms", [])
        if (asset["has_audio"] and clip.gain > 0
                and (not audio_lengths or audio_lengths[clip.audio_stream] > span.source_ms)):
            filters = [f"atrim=duration={seconds(source_length)}", "asetpts=PTS-STARTPTS", *atempo(clip.speed),
                       "aresample=48000", "aformat=sample_fmts=fltp:channel_layouts=stereo",
                       audio_volume(motion, clip.id, left + span.start, clip.gain),
                       f"apad,atrim=duration={duration}", *fades(span, audio=True),
                       # Some retimed inputs leave FFmpeg's synthetic delay packets without valid PTS.
                       # The sample count includes the inserted silence and gives each packet a continuous clock.
                       f"adelay={span.start}:all=1", "asetpts=N/SR/TB", f"apad,atrim=duration={length}"]
            graph += [f"[{index}:a:{clip.audio_stream}]{','.join(filters)}[a{index}]"]
            audio.append(f"[a{index}]")
    if not audio_only:
        if has_captions:
            graph += [f"[{video}]subtitles=captions.ass[vout]"]
        else:
            graph += [f"[{video}]null[vout]"]
    if audio:
        graph += [(f"{''.join(audio)}amix=inputs={len(audio)}:duration=longest:normalize=0,"
                   f"alimiter=limit=0.82:level=false:latency=true,apad,atrim=duration={length}[aout]")]
    return command, ";\n".join(graph), bool(audio)


def verify(path: Path, profile: Profile, duration_ms: int, audio: bool, timeout: float) -> dict:
    try:
        info = media.inspect(path)
        if (info["width"], info["height"]) != (profile.width, profile.height) or Fraction(info["fps"]) != profile.fps:
            raise ValueError("Export size or frame rate differs from the profile")
        tolerance = math.ceil(1000 / profile.fps) + 28
        if abs(info["duration_ms"] - duration_ms) > tolerance or info["has_audio"] != audio:
            raise ValueError("Export duration or audio streams differ from the timeline")
        if audio and abs(info["audio_durations_ms"][0] - info["duration_ms"]) > tolerance:
            raise ValueError("Export audio and video durations differ beyond tolerance")
        run_ffmpeg(["-v", "error", "-xerror", "-nostdin", *media.safe_input(path), "-threads", "2", "-i", str(path),
                    "-map", "0:v", "-map", "0:a?", "-f", "null", "-"], timeout=timeout)
        loudness = measure(path, timeout=timeout) if audio else {}
        peak = loudness.get("input_tp", float("-inf"))
        integrated = loudness.get("input_i", float("-inf"))
        if math.isnan(peak) or peak >= 0 or math.isnan(integrated):
            raise ValueError("Export audio failed the decoded clipping limit")
        return {"full_decode": True, "has_audio": audio, "duration_ms": info["duration_ms"],
                "fps": profile.fps, "width": profile.width, "height": profile.height,
                "video_time_base": info["time_base"], "av_tolerance_ms": tolerance,
                "audio_duration_ms": info["audio_durations_ms"][0] if audio else None,
                "codec": info["codec"], "true_peak_db": peak if math.isfinite(peak) else None,
                "integrated_lufs": integrated if math.isfinite(integrated) else None}
    except (RuntimeError, ValueError, TypeError) as exc:
        raise JobRejected("FFmpeg export did not pass media verification") from exc


def render(timeline: Timeline, assets: dict, source: Callable[[dict], Path], output: Path, cache: Path,
           *, preview: bool, start_ms: int | None = None, end_ms: int | None = None,
           max_bytes: int = 12 * 1024**3,
           progress: Callable[[float], None] = lambda value: None,
           root: Path | None = None, encoder: Encoder = "cpu", gpu_lane: Lane = "auto") -> dict:
    if encoder == "vaapi" and preview:
        raise ValueError("Leased VAAPI is available for final FFmpeg exports. Previews use the CPU.")
    timeline.check_assets(assets)
    left, right = start_ms or 0, timeline.duration_ms if end_ms is None else end_ms
    if preview and end_ms is None:
        right = min(right, left + 30_000)
    if not 0 <= left < right <= timeline.duration_ms or (preview and right - left > 60_000):
        raise ValueError("Choose a preview range of at most 60 seconds inside the timeline")
    profile = timeline.profile
    if preview:
        scale = min(1, 640 / max(profile.width, profile.height))
        profile = profile.model_copy(update={"width": max(2, round(profile.width * scale / 2) * 2),
                                             "height": max(2, round(profile.height * scale / 2) * 2)})
    role = video_role(gpu_lane, portrait=profile.height > profile.width)
    cues = [cue for track in timeline.active_tracks() for cue in track.cues if cue.end_ms > left and cue.start_ms < right]
    selected = {span.clip.asset_id for _, span in spans(timeline, left, right)}
    ffmpeg = run_ffmpeg(["-version"], timeout=5).stdout.splitlines()[0]
    hashes = {key: assets[key]["sha256"] for key in selected}
    for key in sorted(selected):
        if media.sha256(source(assets[key])) != hashes[key]:
            raise ValueError("An original no longer matches its import checksum. Reimport it as a new asset.")
    signatures = [(kind, span.clip.model_dump(exclude={"id"} if span.clip.grade else {"id", "grade"}),
                   span.start, span.end, span.source_ms, span.clip_offset_ms)
                  for kind, span in spans(timeline, left, right)]
    identity = [RENDER_VERSION, ffmpeg, preview, profile.model_dump(), right - left, signatures, hashes,
                [(max(cue.start_ms, left) - left, min(cue.end_ms, right) - left, cue.text) for cue in cues]]
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    cached = cache / (key + ".mp4")
    cached_report = cached.with_suffix(".json")
    # An opt-in request must reach the current lease decision even when a CPU rendition is cached.
    use_cache = encoder == "cpu"
    timeout = min(7200, max(90, (right - left) * .025))
    estimate = max(32 * 1024**2, (right - left) * profile.width * profile.height // 10000)
    if shutil.disk_usage(output.parent).free < estimate + 64 * 1024**2:
        raise ValueError("Free disk space is too low to start this export")
    with TemporaryDirectory(prefix="render-", dir=output.parent) as temporary:
        folder = Path(temporary)
        staged = folder / "video.mp4"
        report = {}
        progress(.12)
        if use_cache and cached.is_file() and cached_report.is_file() and cached.stat().st_size <= max_bytes:
            report = json.loads(cached_report.read_text(encoding="utf-8"))
            if report["sha256"] == media.sha256(cached):
                shutil.copyfile(cached, staged)
            else:
                report = {}
        if not report:
            if cues:
                write_captions(folder, profile, cues, left, right)
            args, graph, audio = compile_graph(timeline, assets, source, profile, left, right, bool(cues))
            (folder / "graph.txt").write_text(graph, encoding="utf-8")
            # Older CLI builds use the script flag. FFmpeg 9 removed it in favor of file-backed options.
            major = ffmpeg.split()[2].lstrip("n").split(".")[0]
            graph_option = "-filter_complex_script" if major.isdecimal() and int(major) < 7 else "-/filter_complex"
            audio_options = ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"] if audio else ["-an"]
            cpu_options = ["-c:v", "libx264", "-preset", "veryfast" if preview else "fast",
                           "-crf", "25" if preview else "19", "-threads", "3", "-pix_fmt", "yuv420p"]
            output_options = ["-t", seconds(right - left), "-map_metadata", "-1", "-movflags", "+faststart",
                              "-fs", str(max_bytes), staged.name]

            def encode(requested: Encoder) -> Encoding:
                return encode_graph(root=root, work=folder, inputs=args, graph_option=graph_option,
                                    audio_options=audio_options, cpu_options=cpu_options, output_options=output_options,
                                    encoder=requested, role=role, timeout=timeout)

            def verify_output() -> dict:
                if not staged.is_file():
                    raise JobRejected("FFmpeg did not produce an output file")
                if staged.stat().st_size > max_bytes:
                    raise JobRejected("Export output reached its disk quota")
                return verify(staged, profile, right - left, audio, timeout)

            encoding = encode(encoder)
            progress(.72)
            try:
                verified = verify_output()
            except JobRejected:
                if encoding.gpu_uuid is None:
                    raise
                encode("cpu")
                encoding = Encoding("vaapi", role=role, reason="Hardware output failed media verification.")
                verified = verify_output()
            report = {**verified, **encoding.report(), "sha256": media.sha256(staged)}
            output_size = staged.stat().st_size
            if (use_cache and output_size <= 512 * 1024**2
                    and shutil.disk_usage(output.parent).free > output_size + 64 * 1024**2):
                cache.mkdir(exist_ok=True)
                # The shared worker serializes renders. Only keep a bounded number of cache entries.
                cached_entries = sorted(cache.glob("*.mp4"), key=lambda path: path.stat().st_mtime)
                while len(cached_entries) >= 16:
                    stale = cached_entries.pop(0)
                    stale.unlink(missing_ok=True)
                    stale.with_suffix(".json").unlink(missing_ok=True)
                shutil.copyfile(staged, cached)
                write_json(cached_report, report)
            cache_hit = False
        else:
            cache_hit = True
        if cues:
            write_captions(folder, profile, cues, left, right)
            for extension in ("ass", "srt", "vtt"):
                (folder / f"captions.{extension}").replace(output.with_suffix("." + extension))
        staged.replace(output)
    progress(1)
    return {**report, "ffmpeg": ffmpeg, "cache_hit": cache_hit, "cache_key": key if use_cache else None,
            "source_checksums": hashes, "range": {"start_ms": left, "end_ms": right},
            "captions": bool(cues), "bytes": output.stat().st_size}

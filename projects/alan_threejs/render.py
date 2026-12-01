"""Render the Alan film with SutraMotion's narration, timing and captions."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

import soundfile as sf

from sutramotion.media.wav import assemble_scene, normalize
from sutramotion.nodes.captions import make_captions, render_srt, render_vtt

PROJECT = Path(__file__).resolve().parent
ROOT = PROJECT.parents[1]


def ffmpeg_binary() -> str:
    if binary := shutil.which("ffmpeg"):
        return binary
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_dir", type=Path, help="Local Kokoro model directory, including voices/")
    parser.add_argument("--voice", default="af_heart")
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--render-only", action="store_true")
    args = parser.parse_args()
    output = PROJECT / "build"
    output.mkdir(exist_ok=True)
    ffmpeg = ffmpeg_binary()
    if not args.render_only:
        beats = json.loads((PROJECT / "beats.json").read_text(encoding="utf-8"))
        segments = []
        env = {**os.environ, "HF_HUB_OFFLINE": "1", "OMP_NUM_THREADS": "2", "MKL_NUM_THREADS": "2"}
        for beat in beats:
            beat_id = beat["id"]
            raw = output / f"{beat_id}.raw.wav"
            aligned = output / f"{beat_id}.wav"
            print(f"Narrating {beat_id}", flush=True)
            subprocess.run([
                sys.executable, "-m", "sutramotion.providers.tts.kokoro_worker",
                str(args.model_dir.resolve()), args.voice, str(raw), beat["narration"],
            ], cwd=ROOT, env=env, check=True)
            subprocess.run([
                ffmpeg, "-loglevel", "error", "-y", "-i", str(raw),
                "-ac", "1", "-ar", "48000", "-c:a", "pcm_f32le", str(aligned),
            ], check=True)
            samples, _ = sf.read(aligned, dtype="float32")
            samples, _ = normalize(samples)
            segments.append((beat_id, samples))

        narration, timing = assemble_scene(segments, head_frames=10, gap_frames=17, tail_frames=33)
        for i, beat in enumerate(beats):
            beat["firstFrame"] = timing["segments"][i]["start"] - 10 if i else 0
        captions = make_captions(
            {beat["id"]: beat["narration"] for beat in beats}, timing["segments"], max_chars=58,
        )
        sf.write(output / "narration.wav", narration, 48_000, subtype="PCM_24")
        (output / "timeline.json").write_text(json.dumps({
            "beats": beats, "captions": [asdict(caption) for caption in captions],
            "totalFrames": timing["total_frames"],
        }), encoding="utf-8")
        (output / "captions.srt").write_text(render_srt(captions), encoding="utf-8")
        (output / "captions.vtt").write_text(render_vtt(captions), encoding="utf-8")

    if not args.prepare_only:
        subprocess.run(["node", str(PROJECT / "render.mjs"), ffmpeg, str(output)], cwd=PROJECT, check=True)


if __name__ == "__main__":
    main()

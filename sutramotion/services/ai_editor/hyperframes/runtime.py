"""Run the verified producer in a local, CPU-only, network-disabled container."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from PIL import Image

from sutramotion.engine.cache import Cache
from sutramotion.engine.hashing import file_sha256, stable_hash
from sutramotion.jobs.cancellation import checkpoint, run_process
from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.media.probe import probe
from sutramotion.services.ai_editor import media
from sutramotion.services.ai_editor.hyperframes.composition import (
    VERSION,
    Compiled,
    Extension,
    compile_project,
)
from sutramotion.services.ai_editor.render import verify, write_captions
from sutramotion.services.ai_editor.store import write_json
from sutramotion.services.ai_editor.timeline import Clip, Profile, Timeline, Track

IMAGE = f"sutramotion-hyperframes:{VERSION}"
MAX_INPUT_BYTES = 4 * 1024**3
MAX_OUTPUT_BYTES = 512 * 1024**2
ASSETS = Path(__file__).parent
DIGEST = re.compile(r"sha256:[a-f0-9]{64}\Z")


def _docker() -> list[str]:
    binary = shutil.which("docker")
    if not binary:
        raise ValueError("Install Docker with a local Linux engine for HyperFrames")
    socket = "npipe:////./pipe/dockerDesktopLinuxEngine" if os.name == "nt" else "unix:///var/run/docker.sock"
    return [binary, "--host", socket]


def _image_id() -> str:
    try:
        result = run_process([*_docker(), "image", "inspect", "--format", "{{.Id}}", IMAGE], timeout=5)
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("The local Linux Docker engine is unavailable") from exc
    image = result.stdout.strip()
    if result.returncode or not DIGEST.fullmatch(image):
        raise ValueError(f"Build the local {IMAGE} image before using HyperFrames")
    return image


def _stamp(root: Path) -> Path:
    return root / "data" / "ai-editor" / "hyperframes-runtime.json"


def _fingerprint() -> str:
    from sutramotion.services.ai_editor.hyperframes.composition import MOTION_SCRIPT

    return stable_hash([file_sha256(ASSETS / name) for name in (
        "composition.py", "runtime.py", "runner.mjs", "Dockerfile", "package-lock.json",
    )] + [file_sha256(MOTION_SCRIPT), file_sha256(ASSETS.parent / "hud_cleanup.py"), file_sha256(ASSETS.parent / "motion.py"),
          file_sha256(ASSETS.parent / "motion_components.py")])


def capabilities(root: Path) -> dict:
    report = {"available": False, "version": VERSION, "experimental": True,
              "status": "Not installed", "detail": "Build and smoke-test the optional isolated renderer."}
    try:
        image = _image_id()
    except ValueError as exc:
        return {**report, "detail": str(exc)}
    report.update(status="Experimental · verification required",
                  detail="Run the HyperFrames verification command before enabling rendering.")
    try:
        saved = json.loads(_stamp(root).read_text(encoding="utf-8"))
        if saved.get("image") == image and saved.get("fingerprint") == _fingerprint() and saved.get("version") == VERSION:
            report.update(available=True, status="Available · experimental", image=image,
                          detail="Verified CPU-only, isolated preview and MP4 export.",
                          runtime={key: saved[key] for key in ("node", "chromium", "ffmpeg")})
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        pass
    return report


def require_runtime(root: Path) -> dict:
    report = capabilities(root)
    if not report["available"]:
        raise ValueError(f"HyperFrames unavailable. {report['detail']}")
    return report


def _mount(source: Path, target: str, *, readonly: bool = False) -> str:
    if any(char in str(source) for char in ('"', ',', '\n', '\r')):
        raise ValueError("HyperFrames working paths must not contain commas, quotes or line breaks")
    return f"type=bind,src={source.resolve()},dst={target}" + (",readonly" if readonly else "")


def _run(input_dir: Path, output: Path, image: str, progress: Callable[[float], None]) -> dict:
    if not DIGEST.fullmatch(image):
        raise ValueError("Invalid verified HyperFrames image ID")
    docker = _docker()
    name = "sutramotion-hf-" + uuid4().hex
    progress_path = output.with_name("progress")
    for file in (output, progress_path):
        file.touch(exist_ok=False)
        file.chmod(0o666)
    last = 0.

    def poll() -> None:
        nonlocal last
        with progress_path.open(encoding="ascii", errors="ignore") as stream:
            try:
                portion = float(stream.read(16))
            except ValueError:
                return
        if last < portion <= .9:
            last = portion
            progress(portion)

    args = [*docker, "run", "--name", name, "--rm", "--pull=never", "--network=none", "--read-only",
            "--user=1000:1000", "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--cpus=2", "--memory=3g", "--memory-swap=3g", "--pids-limit=192", "--shm-size=128m",
            "--tmpfs=/tmp:rw,nosuid,nodev,size=512m,mode=1777",
            "--tmpfs=/work:rw,nosuid,nodev,size=1536m,mode=1777",
            # The only writable host objects are these two regular files.
            "--ulimit", f"fsize={MAX_OUTPUT_BYTES}:{MAX_OUTPUT_BYTES}", "--log-driver=none",
            "--mount", _mount(input_dir, "/input", readonly=True),
            "--mount", _mount(output, "/out/result" + output.suffix),
            "--mount", _mount(progress_path, "/out/progress"), image]
    try:
        completed = run_process(args, timeout=600, on_poll=poll)
        if completed.returncode:
            log = (completed.stderr or completed.stdout).strip()
            errors = [line for line in log.splitlines() if re.search(r"Error[:\]]|\[ERROR\]|Caused by", line)]
            note = ("\n".join(errors) or log)[:1700]
            raise ValueError(f"HyperFrames render failed (exit {completed.returncode}). {note}")
        for line in completed.stdout.splitlines():
            if line.startswith('{"version":'):
                runtime = json.loads(line)
                if runtime.get("version") == VERSION and runtime.get("adapter") == file_sha256(ASSETS / "runner.mjs"):
                    return runtime
        raise ValueError("HyperFrames runtime diagnostics did not match this adapter. Rebuild the image.")
    except subprocess.TimeoutExpired as exc:
        raise ValueError("HyperFrames exceeded the isolated render timeout") from exc
    finally:
        try:
            subprocess.run([*docker, "rm", "-f", name], capture_output=True, timeout=10, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass


def _copy(source: Path, destination: Path, expected: str, left: int) -> int:
    digest = hashlib.sha256()
    with source.open("rb") as original, destination.open("xb") as staged:
        while chunk := original.read(1024**2):
            checkpoint()
            left -= len(chunk)
            if left < 0:
                raise ValueError("HyperFrames originals exceed the 4 GiB staging budget")
            digest.update(chunk)
            staged.write(chunk)
    if digest.hexdigest() != expected:
        raise ValueError("Original changed on disk. Reimport it as a new asset.")
    return left


def _produce(compiled: Compiled, folder: Path, sources: dict[str, Path], image: str, progress) -> tuple[Path, dict]:
    input_dir = folder / "input"
    input_dir.mkdir()
    (input_dir / "index.html").write_text(compiled.html, encoding="utf-8")
    write_json(input_dir / "plan.json", compiled.plan)
    left = MAX_INPUT_BYTES
    for key, name in compiled.assets.items():
        left = _copy(sources[key], input_dir / name, compiled.document["assets"][key], left)
    input_dir.chmod(0o755)
    for staged in input_dir.iterdir():
        staged.chmod(0o644)
    suffix = ".png" if compiled.plan["format"] == "png-sequence" else "." + compiled.plan["format"]
    result = folder / ("result" + suffix)
    runtime = _run(input_dir, result, image, progress)
    if not 0 < result.stat().st_size < compiled.plan["maxBytes"]:
        raise ValueError("HyperFrames returned an empty output or exceeded its disk quota")
    if suffix == ".png":
        with Image.open(result) as frame:
            frame.load()
            if frame.size != (compiled.profile.width, compiled.profile.height):
                raise ValueError("HyperFrames captured an unexpected frame size")
        verified = {"full_decode": True, "width": compiled.profile.width, "height": compiled.profile.height}
    else:
        duration = round(compiled.document["duration_frames"] * 1000 / compiled.profile.fps)
        verified = verify(result, compiled.profile, duration, compiled.plan["audio"], 90)
        video = next(stream for stream in probe(result, input_options=media.safe_input(result), timeout=20)["streams"]
                     if stream["codec_type"] == "video")
        if int(video.get("nb_frames", 0)) != compiled.document["duration_frames"]:
            raise ValueError("HyperFrames output frame count differs from the compiled revision")
        if suffix == ".mov":
            run_ffmpeg(["-v", "error", "-xerror", "-i", str(result), "-vf", "alphaextract",
                        "-map", "0:v", "-f", "null", "-"], timeout=90)
    return result, {**verified, "runtime": runtime, "sha256": media.sha256(result)}


def render(timeline, assets, source, output: Path, cache: Path, *, root: Path, project_id: str, revision: int,
           preview: bool, start_ms: int | None = None, end_ms: int | None = None, extension: Extension | None = None,
           max_bytes: int = MAX_OUTPUT_BYTES, progress=lambda value: None, format="mp4", image_id=None) -> dict:
    if format not in {"mp4", "mov", "png-sequence"} or output.suffix != (".png" if format == "png-sequence" else "." + format):
        raise ValueError("HyperFrames output must match the MP4, MOV or single PNG format")
    runtime = require_runtime(root)
    image = runtime["image"]
    if image_id is not None and image != image_id:
        raise ValueError("HyperFrames image changed after queueing. Queue a fresh render to use the verified image.")
    compiled = compile_project(timeline, assets, extension or Extension(), project_id=project_id, revision=revision,
                               preview=preview, start_ms=start_ms, end_ms=end_ms,
                               max_bytes=min(max_bytes, MAX_OUTPUT_BYTES), output=format)
    sources = {key: source(assets[key]) for key in compiled.assets}
    size = sum(path.stat().st_size for path in sources.values())
    if size > MAX_INPUT_BYTES or size + 64 * 1024**2 > shutil.disk_usage(output.parent).free:
        raise ValueError("HyperFrames originals exceed the staging budget or available disk space")
    for key, path in sources.items():
        if media.sha256(path) != compiled.document["assets"][key]:
            raise ValueError("Original changed on disk. Reimport it as a new asset.")
    key = stable_hash([_fingerprint(), image, compiled.document, compiled.html, compiled.plan])
    caches = Cache(cache)
    namespace = "hyperframes-v1"
    started = perf_counter()
    with caches.lock("quota", stable_hash(namespace)), TemporaryDirectory(prefix="hf-", dir=output.parent) as scratch:
        folder = Path(scratch)
        entry = caches.entry(namespace, key)
        cache_hit = caches.valid(namespace, key)
        if cache_hit:
            report = json.loads((entry / "report.json").read_text(encoding="utf-8"))
            result = folder / ("result" + output.suffix)
            shutil.copyfile(entry / result.name, result)
        else:
            result, report = _produce(compiled, folder, sources, image, progress)
            write_json(folder / "report.json", report)
            checkpoint()
            entries = sorted(caches.gc(), key=lambda item: (item[0] / "meta.json").stat().st_mtime)
            while len(entries) >= 12:
                stale, _ = entries.pop(0)
                if stale.resolve().is_relative_to((caches.root / namespace).resolve()):
                    shutil.rmtree(stale)
            caches.commit(namespace, key, folder, [result.name, "report.json"])
        checkpoint()
        if compiled.cues and format == "mp4":
            write_captions(folder, compiled.profile, compiled.cues, *compiled.document["range_ms"])
            for ext in (".ass", ".srt", ".vtt"):
                (folder / ("captions" + ext)).replace(output.with_suffix(ext))
        result.chmod(0o644)
        result.replace(output)
    progress(1.)
    left, right = compiled.document["range_ms"]
    return {**report, "backend": "hyperframes", "encoder": "CPU", "renderer_version": VERSION,
            "composition": compiled.document, "source_checksums": compiled.document["assets"],
            "cache_key": key, "cache_hit": cache_hit, "elapsed_seconds": round(perf_counter() - started, 3),
            "range": {"start_ms": left, "end_ms": right}, "captions": bool(compiled.cues), "bytes": output.stat().st_size}


def capture_frame(timeline, assets, source, output: Path, cache: Path, *, frame: int, **context) -> dict:
    fps = timeline.profile.fps
    if frame < 0 or frame * 1000 >= timeline.duration_ms * fps:
        raise ValueError("Frame is outside the saved timeline")
    return render(timeline, assets, source, output, cache, start_ms=frame * 1000 // fps,
                  end_ms=min(timeline.duration_ms, (frame + 1) * 1000 // fps), format="png-sequence", **context)


def smoke_test(root: Path) -> dict:
    """Enable a specific image only after real Chromium capture and FFmpeg decoding."""
    image = _image_id()
    stamp = _stamp(root)
    stamp.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="hf-smoke-", dir=stamp.parent) as scratch:
        folder = Path(scratch)
        source = folder / "fixture.png"
        Image.new("RGB", (320, 180), "#16455e").save(source)
        asset = {"fixture": {**media.inspect(source), "id": "fixture", "extension": ".png", "sha256": media.sha256(source)}}
        timeline = Timeline(profile=Profile(width=320, height=180), tracks=[
            Track(id="picture", name="Picture", kind="video",
                  clips=[Clip(id="still", asset_id="fixture", start_ms=0, source_out_ms=400)]),
        ])
        extension = Extension.model_validate({"overlays": [{"kind": "text", "id": "title", "start_ms": 0,
                                                            "end_ms": 400, "text": "HyperFrames", "animation": "fade"}]})
        compiled = compile_project(timeline, asset, extension, project_id="smoke", revision=0, preview=False,
                                   start_ms=None, end_ms=None, max_bytes=32 * 1024**2)
        result, report = _produce(compiled, folder, {"fixture": source}, image, lambda value: None)
        preview = folder / "verify.png"
        run_ffmpeg(["-v", "error", "-ss", "0.24", "-i", str(result), "-frames:v", "1",
                    "-threads", "1", str(preview)], timeout=15)
        with Image.open(preview) as decoded:
            image_pixels = decoded.convert("RGB")
            corner = image_pixels.getpixel((0, 0))
            if max(abs(a - b) for a, b in zip(corner, (22, 69, 94))) > 18 or image_pixels.getextrema()[0][1] < 100:
                raise ValueError("HyperFrames smoke test could not verify both source pixels and the animated title")
    record = {**report["runtime"], "image": image, "fingerprint": _fingerprint(), "smoke_sha256": report["sha256"]}
    write_json(stamp, record)
    return record

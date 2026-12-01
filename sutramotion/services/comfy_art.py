from __future__ import annotations

import ipaddress
import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from sutramotion.compile.loader import load_project
from sutramotion.compile.privacy import scan
from sutramotion.engine.hashing import stable_hash
from sutramotion.gpu.config import load_config
from sutramotion.gpu.scheduler import exclusive
from sutramotion.gpu.training import read_claim
from sutramotion.jobs.cancellation import checkpoint
from sutramotion.models.motion_style import STYLES
from sutramotion.services.drafting import _NoRedirect
from sutramotion.services.explainers import _image
from sutramotion.services.projects import rooted_project

DEFAULT_CHECKPOINT = "DreamShaper_8_pruned.safetensors"


def configured() -> bool:
    return bool(os.environ.get("SUTRAMOTION_COMFYUI_URL"))


def art_path(project: Path, scene: dict) -> Path:
    key = stable_hash({"title": scene["title"], "segments": scene["segments"]})[:16]
    return project / "media" / f"art-{scene['id']}-{key}.png"


def existing_art(project: Path, scene: dict) -> Path:
    path = art_path(project, scene)
    if path.is_file():
        return path
    params = {key: value for key, value in scene["params"].items() if key != "artwork_layout"}
    if "math_diagram" in params:
        params["math_diagram"] = {key: value for key, value in params["math_diagram"].items()
                                  if key != "details" or value is not None}
    if "visual_beats" in params:
        params["visual_beats"] = [{key: value for key, value in beat.items() if key not in {"focus", "phrase"}}
                                  for beat in params["visual_beats"]]
    legacy = stable_hash({"title": scene["title"], "segments": scene["segments"], "params": params})[:16]
    return project / "media" / f"art-{scene['id']}-{legacy}.png"


def _workflow(checkpoint_name: str, prompt: str) -> dict:
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": checkpoint_name}},
        "2": {"class_type": "EmptyLatentImage", "inputs": {"width": 640, "height": 512, "batch_size": 1}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": prompt}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": "text, logo, watermark, letters"}},
        "5": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "latent_image": ["2", 0],
              "positive": ["3", 0], "negative": ["4", 0], "seed": int(stable_hash(prompt)[:12], 16),
              "steps": 22, "cfg": 6.0, "sampler_name": "euler", "scheduler": "normal", "denoise": 1.0}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage", "inputs": {"filename_prefix": "SutraMotion/art", "images": ["6", 0]}},
    }


def _make_image(prompt: str, root: Path) -> bytes:
    url = os.environ.get("SUTRAMOTION_COMFYUI_URL", "")
    parsed = urlsplit(url)
    try:
        local = parsed.hostname == "localhost" or ipaddress.ip_address(parsed.hostname or "").is_loopback
    except ValueError:
        local = False
    if parsed.scheme != "http" or not local or parsed.username or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ValueError("Set SUTRAMOTION_COMFYUI_URL to a local ComfyUI HTTP origin")
    model = os.environ.get("SUTRAMOTION_COMFYUI_CHECKPOINT", DEFAULT_CHECKPOINT)
    if not re.fullmatch(r"[A-Za-z0-9_. -]+\.safetensors", model):
        raise ValueError("Use an installed ComfyUI checkpoint filename")
    opener = build_opener(ProxyHandler({}), _NoRedirect())

    def request(route: str, payload: dict | None = None, limit: int = 2_000_000) -> bytes:
        data = None if payload is None else json.dumps(payload).encode()
        req = Request(url.rstrip("/") + route, data, headers={"Content-Type": "application/json"})
        try:
            with opener.open(req, timeout=10) as response:
                content = response.read(limit + 1)
        except (URLError, OSError) as exc:
            raise RuntimeError("Local ComfyUI did not accept the illustration request. Check the server and checkpoint.") from exc
        if len(content) > limit:
            raise ValueError("ComfyUI output exceeds the supported size")
        return content

    gpu = load_config(root)
    with exclusive(gpu.lease_dir / "comfyui-art.lock") as lock:
        if lock is None:
            raise RuntimeError("Another SutraMotion artwork request is in progress")
        if read_claim(gpu):
            raise RuntimeError("A training claim is active. ComfyUI artwork is paused.")
        result = json.loads(request("/prompt", {"prompt": _workflow(model, prompt)}))
        job = result.get("prompt_id", "")
        if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", job):
            raise RuntimeError("ComfyUI did not return a prompt ID")
        until = monotonic() + 300
        while monotonic() < until:
            checkpoint()
            record = json.loads(request("/history/" + job)).get(job)
            if record:
                images = record.get("outputs", {}).get("7", {}).get("images", [])
                if not images:
                    raise RuntimeError("ComfyUI completed without producing an image")
                output = images[0]
                query = urlencode({key: output[key] for key in ("filename", "subfolder", "type")})
                return request("/view?" + query, limit=12 * 1024**2)
            sleep(1)
    raise RuntimeError("ComfyUI did not finish the artwork within five minutes")


def generate(root: Path, project_id: str, scene_id: str) -> None:
    directory = rooted_project(root, project_id)
    project, story, facts, lexicon = load_project(directory)
    from sutramotion.compile.planner import compile_plan

    plan, issues = compile_plan(project, story, facts, lexicon, directory, draft=True)
    if not project.motion_style or any(issue.severity == "error" for issue in issues):
        raise ValueError("Choose a validated explainer scene")
    scene = next((s for s in plan["scenes"] if s["id"] == scene_id and s["template"] in {"Explainer", "FootageExplainer"}), None)
    if scene is None:
        raise ValueError("Scene not found")
    style = STYLES[project.motion_style.preset]
    context = " ".join(segment["display_text"] for segment in scene["segments"])
    prompt = f"Original editorial illustration, {style['description']} {scene['title']}. {context} No text or letters."
    if scan(prompt, root=root):
        raise ValueError("The source scene contains private text")
    image = _image(_make_image(prompt, root))
    path = art_path(directory, scene)
    path.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix=".art-", dir=path.parent) as work:
        staging = Path(work) / "art.png"
        image.save(staging)
        staging.replace(path)

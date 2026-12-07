from __future__ import annotations

import copy
import ipaddress
import json
import os
import re
from contextlib import suppress
from math import ceil
from pathlib import Path
from time import monotonic, sleep
from typing import BinaryIO
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

from sutramotion.engine.hashing import stable_hash
from sutramotion.gpu.config import load_config
from sutramotion.gpu.gateway import NoRedirect
from sutramotion.gpu.scheduler import exclusive
from sutramotion.gpu.training import read_claim
from sutramotion.jobs.cancellation import JobCancelled, checkpoint

VIDEO_LIMIT = 120 * 1024**2
TICKET = re.compile(r"[A-Za-z0-9-]{1,64}")


def configured() -> bool:
    return bool(os.environ.get("SUTRAMOTION_COMFYUI_URL"))


def native_workflow(orientation: str, seconds: int) -> dict:
    """Native ComfyUI H3 nodes with the published Ref2VA INT8 weights."""
    width, height = (768, 448) if orientation == "landscape" else (448, 768)
    length = max(124, 5 + 17 * ceil((seconds * 24 - 5) / 17))
    steps = int(os.environ.get("SUTRAMOTION_H3_STEPS", "20"))
    if not 6 <= steps <= 30:
        raise ValueError("SUTRAMOTION_H3_STEPS must be between 6 and 30")
    nodes = {
        "1": ("LoadVideo", {"file": "guide.mp4"}),
        "2": ("GetVideoComponents", {"video": ["1", 0]}),
        "3": ("UNETLoader", {"unet_name": "minimax_h3_ref2va_pruned_int8_convrot.safetensors",
                             "weight_dtype": "default"}),
        "4": ("CLIPLoader", {"clip_name": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
                             "type": "minimax", "device": "default"}),
        "5": ("VAELoader", {"vae_name": "minimax_h3_video_vae_fp16.safetensors"}),
        "6": ("VAELoader", {"vae_name": "minimax_h3_audio_vae_fp32.safetensors"}),
        "7": ("MiniMaxH3ReferenceToVideo", {"clip": ["4", 0], "vae": ["5", 0], "audio_vae": ["6", 0],
              "prompt": "", "width": width, "height": height, "length": length,
              "ref_image_size": "match", "ref_videos.ref_video_0": ["2", 0]}),
        "8": ("RandomNoise", {"noise_seed": 81277}),
        "9": ("BasicGuider", {"model": ["3", 0], "conditioning": ["7", 0]}),
        "10": ("KSamplerSelect", {"sampler_name": "res_multistep"}),
        "11": ("BasicScheduler", {"model": ["3", 0], "scheduler": "simple", "steps": steps, "denoise": 1.0}),
        "12": ("SamplerCustomAdvanced", {"noise": ["8", 0], "guider": ["9", 0], "sampler": ["10", 0],
                "sigmas": ["11", 0], "latent_image": ["7", 1]}),
        "13": ("LTXVSeparateAVLatent", {"av_latent": ["12", 0]}),
        "14": ("VAEDecode", {"samples": ["13", 0], "vae": ["5", 0]}),
        "15": ("VAEDecodeAudio", {"samples": ["13", 1], "vae": ["6", 0]}),
        "16": ("CreateVideo", {"images": ["14", 0], "audio": ["15", 0], "fps": 24.0, "bit_depth": 8}),
        "17": ("SaveVideo", {"video": ["16", 0], "filename_prefix": "SutraMotion/cinematic",
                             "format": "mp4", "format.codec": "h264"}),
    }
    return {"prompt": {key: {"class_type": name, "inputs": inputs} for key, (name, inputs) in nodes.items()},
            "guide_node": "1", "text_node": "7", "text_field": "prompt", "output_node": "17"}


def workflow(orientation: str = "landscape", seconds: int = 4) -> dict:
    file = os.environ.get("SUTRAMOTION_H3_WORKFLOW")
    if not file:
        return native_workflow(orientation, seconds)
    try:
        source = Path(file)
        if source.stat().st_size > 2_000_000:
            raise ValueError("workflow size")
        document = json.loads(source.read_text(encoding="utf-8-sig"))
        graph = document["prompt"]
        if not isinstance(graph, dict) or not graph or not all(
            isinstance(node, dict) and isinstance(node.get("inputs"), dict) for node in graph.values()
        ):
            raise ValueError("API workflow required")
        guide, text, output = (document[key] for key in ("guide_node", "text_node", "output_node"))
        if graph[guide]["class_type"] != "LoadVideo" or "file" not in graph[guide]["inputs"]:
            raise ValueError("guide node must load the video")
        field = document.get("text_field", "text")
        if field not in {"text", "prompt", "value"} or not isinstance(graph[text]["inputs"].get(field), str) or graph[output]["class_type"] not in {
            "SaveVideo", "VHS_VideoCombine",
        }:
            raise ValueError("text and output bindings must identify their input and video output")
        pending, seen = [output], set()
        while pending:
            node = pending.pop()
            if node in seen:
                continue
            seen.add(node)
            pending.extend(value[0] for value in graph[node]["inputs"].values()
                           if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str)
                           and value[0] in graph and isinstance(value[1], int))
        if not {guide, text} <= seen:
            raise ValueError("the guide and prompt must feed the output")
        return document
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise ValueError("The H3 workflow must export a ComfyUI API graph with connected guide, text, and video output bindings") from exc


def _origin() -> str:
    origin = os.environ.get("SUTRAMOTION_COMFYUI_URL", "").rstrip("/")
    parsed = urlsplit(origin)
    try:
        host = parsed.hostname
        local = host == "localhost" or bool(host and ipaddress.ip_address(host).is_loopback)
    except ValueError:
        local = False
    if parsed.scheme != "http" or not local or parsed.username or parsed.path or parsed.query or parsed.fragment:
        raise ValueError("Set SUTRAMOTION_COMFYUI_URL to a loopback ComfyUI HTTP origin")
    return origin


def _request(path: str, *, data: bytes | None = None, content_type: str = "application/json",
             limit: int = 2_000_000, timeout: float = 40, destination: BinaryIO | None = None) -> bytes:
    request = Request(_origin() + path, data, headers={"Content-Type": content_type})
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=timeout) as response:
            if destination is None:
                raw = response.read(limit + 1)
                if len(raw) > limit:
                    raise RuntimeError("ComfyUI returned more data than this render supports")
                return raw
            while True:
                checkpoint()
                chunk = response.read(min(1024**2, limit + 1))
                if not chunk:
                    return b""
                limit -= len(chunk)
                if limit < 0:
                    raise RuntimeError("ComfyUI returned more data than this render supports")
                try:
                    destination.write(chunk)
                except OSError as exc:
                    raise RuntimeError("Unable to save the H3 video to local storage") from exc
    except HTTPError as exc:
        raise RuntimeError(f"ComfyUI rejected the H3 request (HTTP {exc.code}). Check its workflow validation log.") from exc
    except (OSError, URLError) as exc:
        raise RuntimeError("ComfyUI stopped responding during the H3 render. Check its process log before retrying.") from exc


def _post(path: str, payload: dict, *, timeout: float = 40) -> dict:
    return json.loads(_request(path, data=json.dumps(payload).encode("utf-8"), timeout=timeout))


def _start(document: dict, guide: Path, direction: str) -> str:
    name = f"sutramotion-{uuid4().hex}.mp4"
    boundary = uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{name}\"\r\n"
            "Content-Type: video/mp4\r\n\r\n").encode() + guide.read_bytes()
    body += f"\r\n--{boundary}--\r\n".encode()
    received = json.loads(_request("/upload/image", data=body, content_type=f"multipart/form-data; boundary={boundary}"))
    if received.get("name") != name or received.get("subfolder") or received.get("type") != "input":
        raise RuntimeError("ComfyUI did not accept the playblast as an input video")
    graph = copy.deepcopy(document["prompt"])
    graph[document["guide_node"]]["inputs"]["file"] = name
    graph[document["text_node"]]["inputs"][document.get("text_field", "text")] = direction
    graph[document["output_node"]]["inputs"]["filename_prefix"] = "SutraMotion/cinematic"
    ticket = _post("/prompt", {"prompt": graph}).get("prompt_id", "")
    if not isinstance(ticket, str) or not TICKET.fullmatch(ticket):
        raise RuntimeError("ComfyUI did not return a valid H3 prompt ID")
    return ticket


def _history(ticket: str) -> dict | None:
    return json.loads(_request(f"/history/{ticket}")).get(ticket)


def _queued(ticket: str) -> bool:
    queue = json.loads(_request("/queue"))
    queued = [*queue.get("queue_running", []), *queue.get("queue_pending", [])]
    return any(isinstance(job, list) and len(job) > 1 and job[1] == ticket for job in queued)


def known_ticket(ticket: str) -> bool:
    record = _history(ticket)
    if record is None and _queued(ticket):
        return True
    if record is None:
        record = _history(ticket)
    return record is not None and record.get("status", {}).get("status_str") != "error"


def _wait_for_video(ticket: str, output_node: str, target: Path, receipt: Path) -> None:
    deadline = monotonic() + 2100
    next_queue_check = monotonic() + 20
    while monotonic() < deadline:
        checkpoint()
        record = _history(ticket)
        if record is None and monotonic() >= next_queue_check:
            if not _queued(ticket):
                record = _history(ticket)  # It may have finished between the history and queue lookups.
                if record is None:
                    receipt.unlink(missing_ok=True)
                    raise RuntimeError("ComfyUI lost the H3 render. Retry to submit it again.")
            next_queue_check = monotonic() + 20
        if record is None:
            sleep(2)
            continue
        output = record.get("outputs", {}).get(output_node, {})
        clips = output.get("videos") or output.get("gifs") or output.get("images") or []
        video = next((item for item in clips if item.get("type") == "output"
                      and Path(item.get("filename", "")).suffix.lower() in {".mp4", ".webm", ".mov"}), None)
        if video is None:
            receipt.unlink(missing_ok=True)
            raise RuntimeError("The H3 workflow finished without a video. Check the ComfyUI execution report.")
        query = urlencode({field: video.get(field, "") for field in ("filename", "subfolder", "type")})
        with target.open("wb") as destination:
            _request("/view?" + query, limit=VIDEO_LIMIT, destination=destination)
        return
    raise RuntimeError("ComfyUI is still processing the H3 shot. Retry to reconnect to the same request.")


def refine(root: Path, document: dict, guide: Path, direction: str, target: Path, receipt: Path) -> None:
    config = load_config(root)
    key = stable_hash({"workflow": document, "origin": _origin()})
    with exclusive(config.lease_dir / "comfyui-art.lock") as granted:
        if granted is None or read_claim(config):
            raise RuntimeError("The ComfyUI lane is busy or reserved by training")
        saved = {}
        with suppress(FileNotFoundError, ValueError):
            contents = json.loads(receipt.read_text(encoding="utf-8"))
            if isinstance(contents, dict):
                saved = contents
        ticket = saved.get("ticket") if saved.get("key") == key else None
        checkpoint()
        if (not isinstance(ticket, str) or not TICKET.fullmatch(ticket)
                or not known_ticket(ticket)):
            ticket = _start(document, guide, direction)
            partial = receipt.with_suffix(".tmp")
            partial.write_text(json.dumps({"key": key, "ticket": ticket}), encoding="utf-8")
            partial.replace(receipt)
        try:
            _wait_for_video(ticket, document["output_node"], target, receipt)
        except JobCancelled:
            with suppress(RuntimeError, ValueError, OSError):
                if _post(f"/api/jobs/{ticket}/cancel", {}, timeout=3).get("cancelled"):
                    receipt.unlink(missing_ok=True)
            raise

"""Optional VAAPI encoding for editor graphs under the existing video leases."""
from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from ruamel.yaml.error import YAMLError

from sutramotion.gpu.config import load_config
from sutramotion.gpu.scheduler import RoleSkipped, read_calibration
from sutramotion.gpu.service import scheduler
from sutramotion.gpu.video_encode import (
    VAAPI_UPLOAD,
    vaapi_encoder_args,
    valid_vaapi_bus,
)
from sutramotion.jobs.cancellation import checkpoint
from sutramotion.media.ffmpeg import _binary, run_ffmpeg

Encoder = Literal["cpu", "vaapi"]
Lane = Literal["auto", "youtube", "reel"]
VideoRole = Literal["video_youtube", "video_reel"]


def video_role(lane: Lane, *, portrait: bool) -> VideoRole:
    return "video_reel" if lane == "reel" or (lane == "auto" and portrait) else "video_youtube"


def capability(root: Path) -> dict:
    """Evaluate current configuration and calibration metadata without probing devices."""
    lanes = {name: {"available": False, "card": None} for name in ("youtube", "reel")}
    if sys.platform != "linux":
        return {"available": False, "detail": "Editor VAAPI uses the calibrated Linux scheduler.", "lanes": lanes}
    try:
        config = load_config(root)
    except (OSError, ValueError, YAMLError):
        return {"available": False, "detail": "The GPU scheduler configuration could not be loaded.", "lanes": lanes}
    if not config.enabled:
        return {"available": False, "detail": "GPU scheduling is disabled in the workspace configuration.", "lanes": lanes}

    calibration = read_calibration(root)
    for lane, assignment in ((name, config.roles.get(f"video_{name}")) for name in lanes):
        if assignment is not None:
            card = config.cards[assignment.card]
            lanes[lane] = {"available": valid_vaapi_bus(calibration.get(card.identifier)), "card": card.name_hint}
    available = any(lane["available"] for lane in lanes.values())
    detail = ("Final FFmpeg exports can request a current lease on a calibrated video lane."
              if available else "The configured video lanes have no calibration for the current boot.")
    return {"available": available, "detail": detail, "lanes": lanes}


@dataclass(frozen=True)
class Encoding:
    requested: Encoder
    role: VideoRole | None = None
    gpu_uuid: str | None = None
    reason: str | None = None

    def report(self) -> dict:
        return {
            "backend": "ffmpeg-vaapi" if self.gpu_uuid else "ffmpeg-cpu",
            "encoder": "h264_vaapi" if self.gpu_uuid else "libx264",
            "requested_encoder": self.requested,
            "encoder_role": self.role,
            "gpu_uuid": self.gpu_uuid,
            "encoder_fallback": self.requested == "vaapi" and self.gpu_uuid is None,
            "encoder_fallback_reason": self.reason,
        }


def encode_graph(*, root: Path | None, work: Path, inputs: list[str], graph_option: str,
                 audio_options: list[str], cpu_options: list[str], output_options: list[str],
                 encoder: Encoder, role: VideoRole, timeout: float) -> Encoding:
    cpu = [*inputs, graph_option, "graph.txt", "-map", "[vout]", *audio_options, *cpu_options, *output_options]
    if encoder == "cpu":
        run_ffmpeg(cpu, cwd=work, timeout=timeout)
        return Encoding("cpu")

    def fallback(reason: str) -> Encoding:
        checkpoint()
        run_ffmpeg(cpu, cwd=work, timeout=timeout)
        return Encoding("vaapi", role=role, reason=reason)

    if root is None:
        return fallback("A workspace is required for leased VAAPI encoding.")
    ready = capability(root)
    if not ready["lanes"][role.removeprefix("video_")]["available"]:
        detail = ("The requested video lane has no calibration for the current boot."
                  if ready["available"] else ready["detail"])
        return fallback(detail)

    (work / "graph-vaapi.txt").write_text(
        (work / "graph.txt").read_text(encoding="utf-8") + f";\n[vout]{VAAPI_UPLOAD}[vhw]", encoding="utf-8",
    )
    tried_hardware = False
    try:
        engine = scheduler(root)

        def command(uuid: str | None) -> list[str]:
            nonlocal tried_hardware
            prefix = [_binary("ffmpeg"), "-hide_banner", "-y"]
            if uuid is None:
                return [*prefix, *cpu]
            init, gpu = vaapi_encoder_args(engine.calibrated.get(uuid, ""))
            tried_hardware = True
            return [*prefix, *init, *inputs, graph_option, "graph-vaapi.txt", "-map", "[vhw]",
                    *audio_options, *gpu, *output_options]

        result, uuid = engine.run(role, command, cwd=work, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        if not tried_hardware or "h264_vaapi" not in exc.cmd:
            raise RuntimeError("Editor FFmpeg encoding exceeded its time limit") from exc
        return fallback("Hardware encoding exceeded its time limit.")
    except (OSError, RoleSkipped, ValueError, YAMLError):
        return fallback("The configured scheduler could not launch VAAPI encoding.")

    if result.returncode:
        if uuid is not None:
            return fallback("VAAPI encoding failed under the granted lease.")
        raise RuntimeError(f"FFmpeg CPU fallback failed: {result.stderr[-2000:].strip()}")
    reason = None if uuid else (
        "The scheduler retried on CPU after a failed or revoked hardware attempt." if tried_hardware
        else "The scheduler declined the hardware lease for the requested lane."
    )
    return Encoding("vaapi", role=role, gpu_uuid=uuid, reason=reason)

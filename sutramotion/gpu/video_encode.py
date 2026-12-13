from __future__ import annotations

import re
import sys
from pathlib import Path

from sutramotion.gpu.config import load_config
from sutramotion.gpu.scheduler import read_calibration
from sutramotion.gpu.service import scheduler
from sutramotion.gpu.training import read_claim
from sutramotion.media.ffmpeg import _binary, run_ffmpeg

_PCI_BUS = re.compile(r"^[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$", re.IGNORECASE)
VAAPI_UPLOAD = "format=nv12,hwupload"


def parallel_formats(root: Path, formats: list[str]) -> bool:
    if sys.platform != "linux" or set(formats) != {"youtube", "reel"}:
        return False
    config = load_config(root)
    if not config.enabled or not config.concurrent_lanes_allowed:
        return False
    roles = [config.roles.get(f"video_{name}") for name in formats]
    if any(role is None for role in roles):
        return False
    uuids = {config.cards[role.card].identifier for role in roles if role is not None}
    if len(uuids) != 2 or not uuids.issubset(read_calibration(root)):
        return False
    return read_claim(config) is None


def valid_vaapi_bus(bus: object) -> bool:
    return isinstance(bus, str) and bool(_PCI_BUS.fullmatch(bus))


def vaapi_encoder_args(bus: str) -> tuple[list[str], list[str]]:
    if not valid_vaapi_bus(bus):
        raise ValueError("the calibrated GPU has no valid PCI address")
    device = f"/dev/dri/by-path/pci-{bus}-render"
    return (
        ["-init_hw_device", f"vaapi=sutra:{device}", "-filter_hw_device", "sutra"],
        ["-c:v", "h264_vaapi", "-profile:v", "high",
         "-rc_mode", "CQP", "-qp", "20", "-g", "30", "-bf", "0"],
    )


def vaapi_args(bus: str, filters: str | None) -> tuple[list[str], list[str]]:
    init, encode = vaapi_encoder_args(bus)
    graph = f"{filters},{VAAPI_UPLOAD}" if filters else VAAPI_UPLOAD
    return init, ["-vf", graph, *encode]


def encode_video(root: Path, format_name: str, *, work: Path, inputs: list[str],
                 filters: str | None, output_args: list[str],
                 prefer_gpu: bool = True) -> tuple[str, str | None, bool]:
    """Run the export encoder on the assigned, calibrated GPU when permitted."""
    role = f"video_{format_name}"
    cpu_options = ["-c:v", "copy"] if filters is None else [
        "-vf", filters, "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "18", "-pix_fmt", "yuv420p", "-threads", "4",
    ]
    cpu_encoder = "copy" if filters is None else "libx264"
    config = load_config(root) if prefer_gpu and sys.platform == "linux" else None
    if config is None or not config.enabled or role not in config.roles:
        run_ffmpeg([*inputs, *cpu_options, *output_args], cwd=work)
        return cpu_encoder, None, False

    engine = scheduler(root)

    def command(uuid: str | None) -> list[str]:
        init, encode = vaapi_args(engine.calibrated[uuid], filters) if uuid else ([], cpu_options)
        return [_binary("ffmpeg"), "-hide_banner", "-y", *init, *inputs, *encode, *output_args]

    result, uuid = engine.run(role, command, cwd=work, timeout=900)
    if result.returncode:
        raise RuntimeError(f"video encoding failed: {result.stderr[-1200:].strip()}")
    return ("h264_vaapi" if uuid else cpu_encoder), uuid, uuid is None

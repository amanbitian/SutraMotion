"""GPU admission for local speech, face and voice-training subprocesses."""
from __future__ import annotations

import os
import re
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from threading import Event, Thread

from sutramotion.gpu import gateway
from sutramotion.gpu.config import VISIBILITY, load_config
from sutramotion.gpu.scheduler import exclusive
from sutramotion.gpu.training import read_claim
from sutramotion.jobs.cancellation import JobCancelled, cancellable, run_process

GIB = 1024**3
REQUIRED_VRAM = {"tts": 12, "lipsync": 10, "voice_training": 14}


def _hip_inventory(env: dict[str, str]) -> dict[int, str]:
    binary = Path(os.environ.get("HIP_PATH", "")) / "bin/hipInfo.exe"
    if not binary.is_file():
        raise RuntimeError("Set HIP_PATH to the installed AMD ROCm SDK")
    result = run_process([str(binary)], env=env, timeout=15)
    if result.returncode:
        raise RuntimeError("HIP could not read the AMD devices")
    cards = {}
    for block in re.split(r"^-{10,}\s*$", result.stdout, flags=re.MULTILINE):
        fields = {}
        for line in block.splitlines():
            match = re.fullmatch(r"(device#|pciDomainID:|pciBusID:|pciDeviceID:)\s+(\d+)\s*", line)
            if match:
                fields[match[1].rstrip(":")] = int(match[2])
        if len(fields) == 4:
            cards[fields["device#"]] = f'{fields["pciDomainID"]:04x}:{fields["pciBusID"]:02x}:{fields["pciDeviceID"]:02x}.0'
    if not cards:
        raise RuntimeError("HIP returned no verified PCI addresses")
    return cards


def _windows_headroom(config, card, role, *, running: bool = False) -> None:
    gateway._confirm_gateway("presenter")
    status = gateway._request("/api/hardware", 5, role="presenter")
    inventory = status.get("hardware") or {}
    matches = [item for item in inventory.get("gpus", []) if item.get("pci_bus") == card.windows_pci_bus]
    if not inventory.get("available") or len(matches) != 1:
        raise RuntimeError("Dual GPU Studio has no verified telemetry for the presenter GPU")
    hardware = matches[0]
    latest = hardware.get("latest") or {}
    try:
        timestamp, total, used, temperature, busy = (float(latest[field]) for field in (
            "ts", "vram_total_bytes", "vram_used_bytes", "temp_junction_c", "gpu_busy_pct"))
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("Dual GPU Studio did not report current GPU capacity and temperature") from exc
    if (not 0 <= time.time() - timestamp <= 15 or not 0 <= used < total or not 0 <= busy <= 100
            or not 0 <= temperature < config.thermal_pause_c
            or not .90 <= total / (card.vram_gb_hint * GIB) <= 1.10
            or card.name_hint.casefold() not in hardware.get("name", "").casefold()):
        raise RuntimeError("Presenter GPU telemetry is stale, unexpected or above its thermal limit")
    holders = status.get("lane_holders")
    lane = hardware.get("lane")
    if not isinstance(holders, dict) or not lane or holders.get(lane) or read_claim(config):
        raise RuntimeError("The presenter GPU is reserved by another job")
    if not running:
        if busy > 15 or total - used < REQUIRED_VRAM[role] * GIB:
            raise RuntimeError(f"{card.name_hint} has {(total-used)/GIB:.1f} GiB free. {role} requires "
                               f"{REQUIRED_VRAM[role]} GiB and an idle GPU")
        system = gateway._request("/api/status", 5, role="presenter").get("metrics", {}).get("system", {})
        free_ram = system.get("ram_available_bytes")
        if not isinstance(free_ram, int) or free_ram < 10 * GIB:
            raise RuntimeError("Presenter models need at least 10 GiB of available system memory")


def run(root: Path, role: str, command: list[str], *, env: dict[str, str], cwd: Path, timeout: int):
    if sys.platform == "linux":
        from sutramotion.gpu.service import scheduler

        runtime = scheduler(root)
        if not runtime.config.enabled or role not in runtime.config.roles:
            raise RuntimeError(f"Configure and calibrate the {role} GPU lane")
        runtime.config = runtime.config.model_copy(deep=True)
        runtime.config.roles[role].fallback = "skip"
        result, gpu = runtime.run(role, command, cwd=cwd, env=env, timeout=timeout)
        if not gpu:
            raise RuntimeError(f"No GPU was granted for {role}")
        return result
    if sys.platform != "win32":
        raise RuntimeError("Presenter models require a configured Linux or Windows AMD GPU")
    config = load_config(root)
    if not config.enabled or role not in config.roles:
        raise RuntimeError(f"Configure the {role} GPU lane")
    card = config.cards[config.roles[role].card]
    if not card.windows_pci_bus:
        raise RuntimeError("The presenter GPU needs a verified Windows PCI address in config/gpu.yaml")
    base_env = {key:value for key,value in {**env, **config.env}.items() if key not in VISIBILITY}
    with ExitStack() as locks:
        for lock in ("single.lock", card.identifier + ".lease"):
            if locks.enter_context(exclusive(config.lease_dir / lock)) is None:
                raise RuntimeError("A SutraMotion GPU job is already running")
        _windows_headroom(config, card, role)
        candidates = [index for index, bus in _hip_inventory(base_env).items() if bus == card.windows_pci_bus]
        if len(candidates) != 1:
            raise RuntimeError("HIP did not find the configured presenter GPU")
        base_env["HIP_VISIBLE_DEVICES"] = str(candidates[0])
        if list(_hip_inventory(base_env).values()) != [card.windows_pci_bus]:
            raise RuntimeError("HIP could not isolate the configured presenter GPU")
        _windows_headroom(config, card, role)
        failure = None

        def revoked():
            nonlocal failure
            try:
                _windows_headroom(config, card, role, running=True)
            except RuntimeError as exc:
                failure = exc
            return failure is not None

        # Network and subprocess checks inside the revocation callback must not call
        # that same callback again through the cancellation context.
        stop = Event()

        def monitor():
            while not stop.wait(config.poll_seconds) and not revoked():
                continue

        watcher = Thread(target=monitor, daemon=True)
        watcher.start()
        try:
            with cancellable(lambda: failure is not None):
                return run_process(command, cwd=cwd, env=base_env, timeout=timeout)
        except JobCancelled:
            if failure:
                raise RuntimeError(f"Presenter GPU admission was revoked: {failure}") from failure
            raise
        finally:
            stop.set()
            watcher.join(timeout=12)

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

from sutramotion.engine.locking import file_lock
from sutramotion.gpu.config import CPU_FALLBACK_ROLES, VISIBILITY, GpuConfig
from sutramotion.gpu.devices import Backend, Device
from sutramotion.gpu.training import read_claim
from sutramotion.jobs.cancellation import JobCancelled, cancellable, checkpoint, run_process


@dataclass
class Grant:
    uuid: str | None
    reason: str
    worker_pid: int | None = None
    lease_fds: tuple[int, ...] = ()


class RoleSkipped(RuntimeError):
    pass


@contextmanager
def exclusive(path: Path) -> Iterator[int | None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with ExitStack() as locks:
        try:
            fd = locks.enter_context(file_lock(path, blocking=False))
        except BlockingIOError:
            yield None
            return
        yield fd


def worker_environment(config: GpuConfig, uuid: str | None, base: dict[str, str]) -> dict[str, str]:
    environment = {**base, **config.env}
    for name in VISIBILITY:
        environment.pop(name, None)
    environment["ROCR_VISIBLE_DEVICES"] = uuid or "-1"
    environment["SUTRAMOTION_DEVICE"] = "gpu" if uuid else "cpu"
    environment["SUTRAMOTION_GPU_UUID"] = uuid or ""
    return environment


def read_calibration(root: Path) -> dict[str, str]:
    try:
        data = json.loads((root / "data/gpu_calibration.json").read_text())
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        if data["boot_id"] == boot and isinstance(data["buses"], dict):
            return data["buses"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


class Scheduler:
    def __init__(self, config: GpuConfig, backend: Backend, calibrated: dict[str, str]):
        self.config = config
        self.backend = backend
        self.calibrated = calibrated
        self.hot: set[str] = set()

    def _devices(self) -> dict[str, Device]:
        try:
            return {device.uuid: device for device in self.backend.list()}
        except (OSError, RuntimeError, ValueError, TypeError):
            return {}

    def reason(self, uuid: str, max_vram_pct: int, own_pid: int | None = None,
               devices: dict[str, Device] | None = None) -> str:
        claim = read_claim(self.config)
        if claim and claim.includes(uuid):
            return "claimed_training"
        if uuid not in self.calibrated:
            return "uncalibrated"
        device = (self._devices() if devices is None else devices).get(uuid)
        if device is None or device.bus != self.calibrated[uuid] or not device.total_mb:
            return "offline"
        temp = device.temperature_c
        if temp is None:
            return "offline"
        if temp >= self.config.thermal_pause_c or (uuid in self.hot and temp >= self.config.thermal_pause_c - 5):
            self.hot.add(uuid)
            return "paused_thermal"
        self.hot.discard(uuid)
        if any(pid != own_pid and (mb < 0 or mb > self.config.external_vram_mb_threshold)
               for pid, mb in device.pids.items()):
            return "occupied_external"
        if 100 * device.used_mb / device.total_mb >= max_vram_pct:
            return "vram_limit"
        return ""

    @contextmanager
    def lease(self, role: str) -> Iterator[Grant]:
        config = self.config
        assignment = config.roles.get(role)
        reason = "disabled" if not config.enabled else "unassigned"
        if config.enabled and assignment:
            uuid = config.cards[assignment.card].identifier
            reason = self.reason(uuid, assignment.max_vram_pct)
            if not reason:
                with ExitStack() as locks:
                    allow_concurrent = config.concurrent_lanes_allowed and all(
                        card.identifier in self.calibrated for card in config.cards.values()
                    )
                    single = None if allow_concurrent else locks.enter_context(exclusive(config.lease_dir / "single.lock"))
                    allowed = allow_concurrent or single is not None
                    card_lock = locks.enter_context(exclusive(config.lease_dir / f"{uuid}.lease")) if allowed else None
                    if allowed and card_lock is not None:
                        reason = self.reason(uuid, assignment.max_vram_pct)
                        if not reason:
                            fds = (card_lock,) if single is None else (single, card_lock)
                            yield Grant(uuid, "", lease_fds=fds)
                            return
                    else:
                        reason = "busy"
        fallback = assignment.fallback if assignment else ("cpu" if role in CPU_FALLBACK_ROLES else "skip")
        if fallback != "cpu":
            raise RoleSkipped(f"{role} skipped: {reason}")
        yield Grant(None, reason)

    def run(self, role: str, argv: list[str] | Callable[[str | None], list[str]], *,
            env: dict[str, str] | None = None, **kwargs):
        def command(uuid: str | None) -> list[str]:
            return argv(uuid) if callable(argv) else argv

        base = dict(os.environ if env is None else env)
        stopped = False
        with self.lease(role) as grant:
            if not grant.uuid:
                return run_process(command(None), env=worker_environment(self.config, None, base), **kwargs), None
            next_check = monotonic() + self.config.poll_seconds

            def revoked() -> bool:
                nonlocal next_check, stopped
                if monotonic() < next_check:
                    return False
                next_check = monotonic() + self.config.poll_seconds
                assignment = self.config.roles[role]
                stopped = bool(self.reason(grant.uuid, assignment.max_vram_pct, grant.worker_pid))
                return stopped

            try:
                with cancellable(revoked):
                    result = run_process(command(grant.uuid), env=worker_environment(self.config, grant.uuid, base),
                                         on_start=lambda pid: setattr(grant, "worker_pid", pid),
                                         pass_fds=grant.lease_fds, **kwargs)
                if not result.returncode or self.config.roles[role].fallback != "cpu":
                    return result, grant.uuid
            except JobCancelled:
                if not stopped:
                    raise
        checkpoint()
        if self.config.roles[role].fallback != "cpu":
            raise RoleSkipped(f"{role} skipped: lease revoked")
        return run_process(command(None), env=worker_environment(self.config, None, base), **kwargs), None

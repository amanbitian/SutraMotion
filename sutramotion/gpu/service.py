from __future__ import annotations

import json
import os
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event
from time import monotonic, sleep

from sutramotion.gpu.config import CPU_FALLBACK_ROLES, GpuConfig, load_config
from sutramotion.gpu.devices import RocmBackend
from sutramotion.gpu.scheduler import Scheduler, exclusive, read_calibration, worker_environment
from sutramotion.gpu.training import read_claim, write_claim
from sutramotion.jobs.cancellation import run_process


def scheduler(root: Path) -> Scheduler:
    config = load_config(root)
    if sys.platform != "linux":
        config = config.model_copy(update={"enabled": False})
    return Scheduler(config, RocmBackend(), read_calibration(root))


def status(root: Path) -> dict:
    config = load_config(root)
    result = {"state": "protected", "lanes": [
        {"uuid": card.identifier, "name": card.name_hint, "state": "disabled",
         "roles": [role for role, assignment in config.roles.items() if assignment.card == alias]}
        for alias, card in config.cards.items()
    ]}
    if sys.platform != "linux":
        result["state"] = "cpu_only"
    elif config.enabled:
        owner = scheduler(root)
        result["state"] = "enabled"
        devices = owner._devices() if owner.calibrated else {}
        for lane in result["lanes"]:
            lane["state"] = owner.reason(lane["uuid"], 100, devices=devices) or "available"
            if device := devices.get(lane["uuid"]):
                lane.update(pci_bus=device.bus, vram_total_mb=device.total_mb,
                            vram_used_mb=device.used_mb, temperature_c=device.temperature_c)
    return result


def update_roles(root: Path, updates: dict[str, str]) -> dict:
    from ruamel.yaml import YAML

    path = root / "config/gpu.yaml"
    yaml = YAML(typ="rt")
    with exclusive(root / "data/gpu-config.lock") as lock:
        if lock is None:
            raise ValueError("GPU configuration is being updated")
        document = yaml.load(path)
        config = GpuConfig.model_validate(document)
        if not config.enabled:
            raise PermissionError("GPU configuration is locked while GPU scheduling is disabled")
        document.setdefault("roles", {})
        for role, card in updates.items():
            existing = document["roles"].setdefault(role, {
                "fallback": "cpu" if role in CPU_FALLBACK_ROLES else "skip",
            })
            existing["card"] = card
        GpuConfig.model_validate(document)
        pending = None
        try:
            with NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf-8") as stream:
                pending = Path(stream.name)
                yaml.dump(document, stream)
            pending.replace(path)
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)
    return {"roles": updates}


def monitor(root: Path, database: Path, stop: Event) -> None:
    config = load_config(root)
    if sys.platform != "linux" or not config.enabled:
        return
    while not stop.is_set():
        lanes = status(root)["lanes"]
        now = datetime.now(UTC).isoformat()
        with closing(sqlite3.connect(database, timeout=10)) as db, db:
            for lane in lanes:
                previous = db.execute("SELECT payload FROM gpu_status WHERE card_uuid=?",
                                      (lane["uuid"],)).fetchone()
                payload = json.dumps(lane, sort_keys=True)
                db.execute(
                    "INSERT INTO gpu_status(card_uuid,state,payload,updated_at) VALUES(?,?,?,?) "
                    "ON CONFLICT(card_uuid) DO UPDATE SET state=excluded.state, payload=excluded.payload, "
                    "updated_at=excluded.updated_at", (lane["uuid"], lane["state"], payload, now),
                )
                if previous is None or previous[0] != payload:
                    db.execute("INSERT INTO events(type,payload,created_at) VALUES('gpu.update',?,?)",
                               (payload, now))
        stop.wait(config.poll_seconds)


def claim(root: Path, uuids: list[str], pid: int, *, wait_seconds: float = 120, note: str = "") -> None:
    config = load_config(root)
    claim = write_claim(config, uuids, pid, note)
    deadline = monotonic() + wait_seconds
    for uuid in sorted(claim.uuids or ()):
        while True:
            with exclusive(config.lease_dir / f"{uuid}.lease") as free:
                if free is not None:
                    break
            if monotonic() >= deadline:
                raise ValueError("training claim is active, but a lease has not released")
            sleep(0.25)


def release(root: Path, pid: int | None, *, force: bool = False) -> None:
    config = load_config(root)
    claim = read_claim(config, include_external=False)
    if claim is None:
        return
    if claim.pid is None:
        raise ValueError("legacy or unrecognized claim; inspect the training lock before clearing it")
    if claim.stale and not force:
        raise ValueError("a stale training claim requires --force")
    if not claim.stale and pid != claim.pid:
        raise ValueError("the claim belongs to another active process")
    config.training_claim_file.unlink(missing_ok=True)


def calibrate(root: Path, interpreter: Path) -> dict[str, str]:
    if sys.platform != "linux":
        raise ValueError("AMD hardware encoding calibration requires Linux")
    config = load_config(root)
    if not config.enabled or not config.cards:
        raise ValueError("configure and enable the GPU service after training before calibration")
    if read_claim(config):
        raise ValueError("calibration is blocked while training has a claim")
    # Invalidate earlier calibration before attempting replacements.
    target = root / "data/gpu_calibration.json"
    target.unlink(missing_ok=True)
    devices = {device.uuid: device for device in RocmBackend().list()}
    buses = {}
    with exclusive(config.lease_dir / "single.lock") as free:
        if free is None:
            raise ValueError("wait for the current GPU lane to finish before calibration")
        for card in config.cards.values():
            uuid = card.identifier
            device = devices.get(uuid)
            if device is None or device.pids:
                raise ValueError(f"card {uuid} is unavailable or occupied")
            with exclusive(config.lease_dir / f"{uuid}.lease") as leased:
                if leased is None or read_claim(config):
                    raise ValueError(f"card {uuid} became busy during calibration")
                result = run_process([str(interpreter), "-m", "sutramotion.gpu.probe"], cwd=root,
                                     env=worker_environment(config, uuid, dict(os.environ)), timeout=25,
                                     pass_fds=(free, leased))
            if result.returncode:
                raise ValueError(f"calibration failed for {uuid}")
            report = json.loads(result.stdout.strip().splitlines()[-1])
            expected = card.vram_gb_hint * 1024
            if (abs(report["memory_mb"] - expected) > expected * 0.1
                    or report["bus"].casefold() != device.bus.casefold()
                    or card.name_hint.casefold() not in report["name"].casefold()
                    or device.bus in buses.values()):
                raise ValueError(f"GPU isolation could not be verified for {uuid}")
            buses[uuid] = device.bus
    target.parent.mkdir(exist_ok=True)
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    with NamedTemporaryFile(mode="w", dir=target.parent, delete=False) as stream:
        filename = Path(stream.name)
        json.dump({"boot_id": boot, "buses": buses}, stream)
    filename.replace(target)
    return buses

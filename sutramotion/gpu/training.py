from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from sutramotion.gpu.config import DeviceUUID, GpuConfig


@dataclass(frozen=True)
class Claim:
    uuids: frozenset[str] | None
    pid: int | None = None
    stale: bool = False

    def includes(self, uuid: str) -> bool:
        return self.uuids is None or uuid in self.uuids


def _canonical_uuids(uuids: list[str]) -> frozenset[str]:
    if not uuids or any(not isinstance(u, str) or not re.fullmatch(DeviceUUID, u) for u in uuids):
        raise ValueError("training claims require one or more ROCm GPU UUIDs")
    return frozenset("GPU-" + value[4:].lower() for value in uuids)


def _read_claim_file(path: Path) -> Claim | None:
    try:
        contents = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(contents, dict) or not isinstance(contents.get("uuids"), list):
            return Claim(None)
        pid = contents["pid"]
        if type(pid) is not int or pid <= 0:
            return Claim(None)
        uuids = _canonical_uuids(contents["uuids"])
    except FileNotFoundError:
        return None
    except (OSError, KeyError, ValueError):
        return Claim(None)
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return Claim(uuids, pid, True)
        except PermissionError:
            pass
    return Claim(uuids, pid)


def read_claim(config: GpuConfig, *, include_external: bool = True) -> Claim | None:
    try:
        config.legacy_training_lock.stat()
        return Claim(None)
    except FileNotFoundError:
        pass
    except OSError:
        return Claim(None)

    primary = config.training_claim_file
    claims = [_read_claim_file(primary)]
    if include_external:
        # External launchers in the same private runtime directory may still
        # use their own name. Honor their claims without renaming their files.
        try:
            if any(config.legacy_training_lock.parent.glob("*-training.lock")):
                return Claim(None)
            claims.extend(_read_claim_file(path) for path in primary.parent.glob("*-training.json")
                          if path != primary)
        except OSError:
            return Claim(None)
    active = [claim for claim in claims if claim is not None]
    if len(active) <= 1:
        return active[0] if active else None
    if any(claim.uuids is None for claim in active):
        return Claim(None)
    return Claim(frozenset(uuid for claim in active for uuid in (claim.uuids or ())))


def write_claim(config: GpuConfig, uuids: list[str], pid: int, note: str = "") -> Claim:
    identifiers = _canonical_uuids(uuids)
    if pid <= 0:
        raise ValueError("training process ID must be positive")
    if os.name != "nt":
        os.kill(pid, 0)
    target = config.training_claim_file
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=target.parent, delete=False, encoding="utf-8") as stream:
        temporary = Path(stream.name)
        json.dump({"pid": pid, "uuids": sorted(identifiers), "owner": "sutramotion-training",
                   "started_at": datetime.now(UTC).isoformat(), "note": note}, stream)
    try:
        # Publish the complete file with exclusive destination creation on both platforms.
        # Windows rename refuses to overwrite, including where the volume disallows hard links.
        if os.name == "nt":
            os.rename(temporary, target)
        else:
            os.link(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return Claim(identifiers, pid)

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Protocol

from sutramotion.jobs.cancellation import run_process


@dataclass
class Device:
    uuid: str
    bus: str
    name: str = ""
    total_mb: int = 0
    used_mb: int = 0
    temperature_c: float | None = None
    pids: dict[int, int] = field(default_factory=dict)


class Backend(Protocol):
    def list(self) -> list[Device]: ...


class RocmBackend:
    """Join AMD management output by the tool's ID and retain only ROCm UUIDs."""

    def _query(self, *args: str):
        proc = run_process(["amd-smi", *args, "--json"], timeout=8)
        if proc.returncode:
            raise RuntimeError("AMD device status is unavailable")
        return json.loads(proc.stdout)

    def list(self) -> list[Device]:
        return parse_reports(self._query("list", "-e"), self._query("static", "--asic", "--vram"),
                             self._query("metric"), self._query("process", "--general"))


def _rows(report):
    return report.get("gpu_data") or report.get("gpu_process") or [] if isinstance(report, dict) else report


def _number(value, *, mib: bool = False) -> float:
    if isinstance(value, (float, int)):
        return value
    if isinstance(value, dict):
        return _number(value.get("value"), mib=mib)
    amount, *unit = value.split()
    result = float(amount)
    if mib and unit:
        return result * {"B": 1 / 1024**2, "KB": 1 / 1024, "KIB": 1 / 1024,
                         "GB": 1024, "GIB": 1024}.get(unit[0].upper(), 1)
    return result


def parse_reports(inventory, static, metrics, processes) -> list[Device]:
    indexed = [{row["gpu"]: row for row in _rows(report)} for report in (static, metrics, processes)]
    devices = []
    for row in _rows(inventory):
        uuid = row.get("hip_uuid")
        if not uuid or uuid == "GPU-0000000000000000":
            continue
        index = row["gpu"]
        try:
            info, metric, process = (index_map[index] for index_map in indexed)
            usage = metric["mem_usage"]
            thermal = metric["temperature"]
            total = int(_number(info["vram"]["size"], mib=True))
            used = int(_number(usage.get("used_vram", usage.get("vram_used")), mib=True))
            temp = _number(thermal.get("edge", thermal.get("hotspot")))
            pids = {}
            for record in process["process_list"]:
                item = record.get("process_info", record)
                if item == "No running processes detected":
                    continue
                if not isinstance(item, dict):
                    raise ValueError("unrecognized process info")
                pid = int(item["pid"])
                memory = item.get("memory_usage")
                pids[pid] = -1 if memory is None else int(_number(memory, mib=True))
            if total <= 0 or not 0 <= used <= total:
                raise ValueError("VRAM telemetry is unavailable")
            devices.append(Device("GPU-" + uuid[4:].lower(), row["bdf"], info["asic"]["market_name"],
                                  total, used, temp, pids))
        except (AttributeError, KeyError, TypeError, ValueError):
            # Unknown telemetry must never admit a GPU job.
            continue
    return devices

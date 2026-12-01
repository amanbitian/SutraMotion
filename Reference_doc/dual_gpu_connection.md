# SutraMotion — Dual-GPU Connection Service (dual_gpu_connection.md)

> Requirements, protocol and reference implementation for the service that connects SutraMotion to two AMD GPUs
> (Radeon AI PRO R9700 32 GB and Radeon RX 9070 XT 16 GB) on Ubuntu 24.04 with ROCm, alongside model training.
> Package: `sutramotion/gpu/`. Higher-level rules are in `spec.md` → *Dual-GPU scheduler and workstation policy*.
>
> **Status of assignments:** card roles below are **proposed until benchmarked** (§14). Nothing in this file may change
> the system ROCm install, drivers, or global Python.

---

## 1. Purpose

The dual-GPU service lets SutraMotion use **both** cards at once (one job per card), keeps every GPU job pinned to the card it
reserved, never touches a card that training has claimed, and degrades to CPU or skips optional work when no card is free.
All other SutraMotion code reaches GPUs only through this service.

## 2. Glossary

| Term | Meaning |
| --- | --- |
| Card | One physical GPU, identified by its ROCm UUID (`GPU-…`) |
| Role | A kind of GPU work: `tts`, `align`, `broll`, `drafter`, `critic` |
| Lane | The queue of GPU work for one card |
| Lease | Exclusive right for SutraMotion to run one worker process on a card; a lock file plus a DB row |
| Grant | What the scheduler returns when a node asks for a role: either a card (env + worker pool) or a CPU fallback |
| Training claim | A file written by the training launcher listing the card UUIDs training is using |
| Pinned worker | A subprocess started with `ROCR_VISIBLE_DEVICES=<UUID>` so it can see only its card |
| External process | A GPU process SutraMotion did not start (e.g. LM Studio, a game, training without a claim file) |

## 3. Requirements

### 3.1 Functional

| ID | Requirement |
| --- | --- |
| GPU-FR-01 | Discover all ROCm GPUs with UUID, PCI bus, product name, total VRAM, used VRAM, temperature and process list. |
| GPU-FR-02 | Refer to cards only by UUID in config, leases, logs, manifests and the UI; never by index. |
| GPU-FR-03 | Calibrate once per boot (and on demand): prove that `ROCR_VISIBLE_DEVICES=<UUID>` exposes exactly the intended card by launching a probe process. |
| GPU-FR-04 | Map each role to one card via `config/gpu.yaml`; allow moving a role to the other card by config only. |
| GPU-FR-05 | Hold at most one SutraMotion lease per card at any time. |
| GPU-FR-06 | Read the training claim file; claimed cards receive no SutraMotion work until the claim is removed. A legacy lock file without UUIDs blocks both cards. |
| GPU-FR-07 | Provide `sutramotion gpu claim --for training --uuid U [--uuid U2]` and `sutramotion gpu release --for training` for the training launcher. |
| GPU-FR-08 | Start GPU workers with `ROCR_VISIBLE_DEVICES=<UUID>` plus configured env; own their process group; stop them on cancel, claim, thermal limit, external occupation or lost lease. |
| GPU-FR-09 | Fall back per role: `tts`/`align` → CPU; `drafter`/`critic`/`broll` → skip with a message. |
| GPU-FR-10 | Run two lanes concurrently only when `concurrent_lanes_allowed: true` (set after verification step 3). |
| GPU-FR-11 | Detect external processes holding VRAM on a card and mark that lane `occupied_external`. |
| GPU-FR-12 | For the `drafter` role: launch `llama-server` pinned by UUID when configured, or verify an external server's card before use. |
| GPU-FR-13 | Publish lane state every `poll_seconds` to the `gpu_status` table and as `gpu.update` events for the web app. |
| GPU-FR-14 | Record the UUID used by every GPU node in its cache `meta.json` and in the render manifest. |
| GPU-FR-15 | Provide `sutramotion gpu bench` implementing verification steps 1–4 and save results to `config/gpu_bench.json`. |
| GPU-FR-16 | Recover after a crash: stale leases (dead PID) are cleared on start; interrupted GPU nodes are re-run. |

### 3.2 Non-functional

| ID | Requirement |
| --- | --- |
| GPU-NFR-01 | No code outside `sutramotion/gpu/` reads GPU state or sets GPU environment variables. |
| GPU-NFR-02 | The core and web environments never import `torch`. |
| GPU-NFR-03 | A training step-time slowdown caused by SutraMotion must not be measurable (verification step 4). |
| GPU-NFR-04 | Lease acquisition and release are crash-safe (kernel `flock`; released automatically if the process dies). |
| GPU-NFR-05 | Every GPU state change is logged with UUID, role, job and reason. |
| GPU-NFR-06 | All behaviour is testable without GPUs via `FakeGpuBackend` (§13). |
| GPU-NFR-07 | Polling overhead under 1% of one CPU core. |

## 4. Configuration (`config/gpu.yaml`)

```yaml
cards:
  r9700:    {uuid: "GPU-REPLACE-ME-R9700",  name_hint: "R9700",       vram_gb_hint: 32}
  rx9070xt: {uuid: "GPU-REPLACE-ME-9070XT", name_hint: "RX 9070 XT",  vram_gb_hint: 16}
roles:
  tts:     {card: r9700,    fallback: cpu,  max_vram_pct: 80, idle_release_s: 30}
  align:   {card: r9700,    fallback: cpu,  max_vram_pct: 80, idle_release_s: 30}
  broll:   {card: r9700,    fallback: skip, max_vram_pct: 95, idle_release_s: 10}
  drafter: {card: rx9070xt, fallback: skip, max_vram_pct: 90, idle_release_s: 120}
  critic:  {card: rx9070xt, fallback: skip, max_vram_pct: 90, idle_release_s: 30}
training_claim_file: /run/user/1000/sutramotion-training.json
legacy_training_lock: /run/user/1000/sutramotion-training.lock
lease_dir: /run/user/1000/sutramotion/gpu
thermal_pause_c: 85          # edge temperature; resume below thermal_pause_c - 5
poll_seconds: 10
concurrent_lanes_allowed: false
external_vram_mb_threshold: 512   # an unknown process using more than this marks the lane occupied
llm_server:
  mode: managed              # managed | external
  binary: /opt/llama.cpp/bin/llama-server
  model_path: /models/qwen3-8b-q4_k_m.gguf
  port: 8091
  extra_args: ["-ngl", "99", "-c", "8192"]
  external_base_url: http://127.0.0.1:1234/v1   # used when mode: external (LM Studio)
env:
  ROCBLAS_USE_HIPBLASLT: "0"
```

Pydantic model (`sutramotion/models/gpu.py`) — Reference:

```python
from __future__ import annotations
from pathlib import Path
from typing import Literal
from pydantic import Field, model_validator
from .base import Strict

RoleName = Literal["tts", "align", "broll", "drafter", "critic"]

class CardCfg(Strict):
    uuid: str = Field(pattern=r"^GPU-[0-9A-Za-z-]+$")
    name_hint: str
    vram_gb_hint: int

class RoleCfg(Strict):
    card: str
    fallback: Literal["cpu", "skip"]
    max_vram_pct: int = Field(ge=10, le=100)
    idle_release_s: int = Field(default=30, ge=0)

class LlmServerCfg(Strict):
    mode: Literal["managed", "external"] = "external"
    binary: Path | None = None
    model_path: Path | None = None
    port: int = 8091
    extra_args: list[str] = []
    external_base_url: str = "http://127.0.0.1:1234/v1"

class GpuConfig(Strict):
    cards: dict[str, CardCfg]
    roles: dict[RoleName, RoleCfg]
    training_claim_file: Path
    legacy_training_lock: Path
    lease_dir: Path
    thermal_pause_c: float = 85
    poll_seconds: int = Field(default=10, ge=2, le=60)
    concurrent_lanes_allowed: bool = False
    external_vram_mb_threshold: int = 512
    llm_server: LlmServerCfg = LlmServerCfg()
    env: dict[str, str] = {}

    @model_validator(mode="after")
    def roles_reference_cards(self) -> "GpuConfig":
        for name, r in self.roles.items():
            if r.card not in self.cards:
                raise ValueError(f"role {name} refers to unknown card '{r.card}'")
        uuids = [c.uuid for c in self.cards.values()]
        if len(uuids) != len(set(uuids)):
            raise ValueError("duplicate card UUIDs")
        forbidden = {"ROCR_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES", "CUDA_VISIBLE_DEVICES", "GPU_DEVICE_ORDINAL"}
        if forbidden & set(self.env):
            raise ValueError(f"env must not set {sorted(forbidden & set(self.env))}; the scheduler owns device selection")
        return self
```

## 5. Discovery and calibration

### 5.1 Data sources

| Source | Gives | Command |
| --- | --- | --- |
| `rocminfo` | Agent list with `Uuid: GPU-…`, `Marketing Name`, `BDFID` | `rocminfo` (text) |
| `rocm-smi` | Live VRAM, temperature, PCI bus, unique ID, processes | `rocm-smi --showuniqueid --showbus --showproductname --showmeminfo vram --showtemp --json`; processes: `rocm-smi --showpids --json` |
| `amd-smi` (if installed) | Same data in a newer tool | `amd-smi list --json`, `amd-smi metric --json`, `amd-smi process --json` |

Output formats differ between ROCm releases. The parser must search keys **case-insensitively by substring** (e.g. a key
containing `"unique id"`, `"pci bus"`, `"vram total memory"`, `"vram total used"`, `"temperature"` + `"edge"`), and the
installed format must be captured once in `tests/fixtures/gpu/` so the parser is tested against your real output.

### 5.2 Joining the sources

1. From `rocminfo`, collect GPU agents (skip CPU agents): `uuid`, `marketing_name`.
2. From `rocm-smi --json`, collect cards (`card0`, `card1`, …): `unique_id` (hex), `pci_bus`, VRAM, temp.
3. Join on the hex part: `uuid == "GPU-" + unique_id_without_0x` (case-insensitive, zero-padded to 16 hex digits).
4. If any card fails to join, **do not guess**: fall back to calibration (§5.3), which identifies cards by total VRAM
   (32 GB vs 16 GB distinguishes these two cards) and records the mapping in `data/gpu_calibration.json`.

### 5.3 Calibration probe (GPU-FR-03)

For each UUID, start a short probe in a provider environment that has ROCm PyTorch (`.venv-tts-qwen`):

```bash
ROCR_VISIBLE_DEVICES=GPU-xxxxxxxxxxxxxxxx  .venv-tts-qwen/bin/python -m sutramotion.gpu.probe
```

`sutramotion/gpu/probe.py` — Reference (runs inside the provider venv; the only place torch is imported for discovery):

```python
import json, os, sys
try:
    import torch
except ImportError:
    print(json.dumps({"ok": False, "error": "torch not installed"})); sys.exit(0)
ok = torch.cuda.is_available()          # ROCm builds of PyTorch expose HIP through torch.cuda
out = {"ok": ok, "visible": os.environ.get("ROCR_VISIBLE_DEVICES"), "count": torch.cuda.device_count() if ok else 0}
if ok:
    p = torch.cuda.get_device_properties(0)
    out.update(name=p.name, total_mb=p.total_memory // (1024 * 1024))
    x = torch.ones((1024, 1024), device="cuda"); out["sum"] = float((x @ x).sum().item())   # proves kernels run
print(json.dumps(out))
```

Calibration passes when, for each UUID: `count == 1`, `name` contains the card's `name_hint` **or** `total_mb` is within
10% of `vram_gb_hint × 1024`, and the two UUIDs report different devices. Result is written to
`data/gpu_calibration.json` with timestamp and ROCm version, and shown in the web app's GPU panel. A failed calibration
sets `concurrent_lanes_allowed` to false at runtime and marks the failing card `offline`.

### 5.4 `devices.py` — Reference

```python
from __future__ import annotations
import json, re, subprocess
from dataclasses import dataclass, field
from typing import Protocol

@dataclass
class DeviceStatus:
    uuid: str
    name: str
    pci_bus: str
    vram_total_mb: int
    vram_used_mb: int
    temp_c: float | None
    pids: dict[int, int] = field(default_factory=dict)     # pid -> VRAM MB (0 if unknown)

class DeviceBackend(Protocol):
    def list(self) -> list[DeviceStatus]: ...

def _find(d: dict, *needles: str):
    for k, v in d.items():
        kl = k.lower()
        if all(n in kl for n in needles):
            return v
    return None

def _to_mb(v) -> int:
    if v is None:
        return 0
    s = str(v).strip()
    n = int(re.sub(r"[^\d]", "", s) or 0)
    return n // (1024 * 1024) if n > 1 << 24 else n          # bytes → MB, or already MB

class RocmSmiBackend:
    def _rocminfo(self) -> dict[str, str]:
        txt = subprocess.run(["rocminfo"], capture_output=True, text=True, check=True).stdout
        uuids, name, out = [], None, {}
        for line in txt.splitlines():
            line = line.strip()
            if line.startswith("Marketing Name:"):
                name = line.split(":", 1)[1].strip()
            if line.startswith("Uuid:") and "GPU-" in line:
                out[line.split(":", 1)[1].strip()] = name or "unknown"
        return out                                            # uuid -> marketing name

    def list(self) -> list[DeviceStatus]:
        names = self._rocminfo()
        js = json.loads(subprocess.run(
            ["rocm-smi", "--showuniqueid", "--showbus", "--showproductname", "--showmeminfo", "vram", "--showtemp", "--json"],
            capture_output=True, text=True, check=True).stdout)
        pids = self._pids()
        devs = []
        for card, d in js.items():
            if not card.lower().startswith("card"):
                continue
            uid = str(_find(d, "unique", "id") or "").lower().removeprefix("0x").zfill(16)
            uuid = next((u for u in names if u.lower().endswith(uid)), f"GPU-{uid}")
            temp = _find(d, "temperature", "edge")
            devs.append(DeviceStatus(
                uuid=uuid, name=names.get(uuid, str(_find(d, "card", "series") or "unknown")),
                pci_bus=str(_find(d, "pci", "bus") or ""),
                vram_total_mb=_to_mb(_find(d, "vram", "total", "memory")),
                vram_used_mb=_to_mb(_find(d, "vram", "total", "used")),
                temp_c=float(temp) if temp not in (None, "N/A") else None,
                pids=pids.get(card, {})))
        return devs

    def _pids(self) -> dict[str, dict[int, int]]:
        """Best effort: returns card -> {pid: vram_mb}. Format varies by ROCm version; capture a fixture and adapt."""
        try:
            js = json.loads(subprocess.run(["rocm-smi", "--showpids", "--json"], capture_output=True, text=True).stdout or "{}")
        except json.JSONDecodeError:
            return {}
        out: dict[str, dict[int, int]] = {}
        for k, v in js.items():
            m = re.search(r"pid\s*(\d+)", k, re.I)
            if m and isinstance(v, str):
                # typical value: "python3, 1, 2147483648, 0, unknown" → name, gpu count, vram bytes, ...
                parts = [p.strip() for p in v.split(",")]
                vram = _to_mb(parts[2]) if len(parts) > 2 else 0
                gpu_field = parts[1] if len(parts) > 1 else ""
                for card in (f"card{g}" for g in re.findall(r"\d+", gpu_field)) or ["card?"]:
                    out.setdefault(card, {})[int(m.group(1))] = vram
        return out
```

> The process-list format is the least stable part of `rocm-smi`. Phase 8 requires capturing real output into
> `tests/fixtures/gpu/rocm_smi_pids.json` and making `_pids` pass a test against it. If per-card attribution is not
> available on your ROCm version, fall back to: "card has unknown VRAM usage above threshold while SutraMotion holds no lease
> on it" ⇒ `occupied_external`.

## 6. Training claim protocol (GPU-FR-06, GPU-FR-07)

### 6.1 File format

`/run/user/<uid>/sutramotion-training.json`:

```json
{
  "owner": "sutramotion-training",
  "pid": 41237,
  "uuids": ["GPU-xxxxxxxxxxxxxxxx"],
  "started_at": "2026-12-01T21:04:11+05:30",
  "note": "run tt-ckpt-0421"
}
```

Rules:

1. Written atomically (write `*.tmp`, then `os.replace`).
2. Valid while the file exists **and** `pid` is alive (`os.kill(pid, 0)` succeeds). A claim whose PID is dead is treated as
   stale: logged loudly, shown in the UI as "stale training claim", and **still honoured** until an owner clicks
   "Clear stale claim" or runs `sutramotion gpu release --for training --force`. Training safety wins over throughput.
3. The legacy lock file (no UUIDs) blocks both cards.
4. Claims take effect within `poll_seconds`: running SutraMotion workers on a newly claimed card are stopped (SIGTERM, then
   SIGKILL after 10 s); their completed items are cached.

### 6.2 Training launcher integration

Add to the external training launch script (bash):

```bash
#!/usr/bin/env bash
set -euo pipefail
TRAIN_UUIDS=(--uuid "GPU-xxxxxxxxxxxxxxxx")          # the card(s) training will use
~/sutramotion/.venv/bin/sutramotion gpu claim --for training "${TRAIN_UUIDS[@]}" --pid $$
trap '~/sutramotion/.venv/bin/sutramotion gpu release --for training' EXIT
export ROCR_VISIBLE_DEVICES="GPU-xxxxxxxxxxxxxxxx"     # training pins itself to the same card(s)
python train.py "$@"
```

`sutramotion gpu claim` waits (up to 120 s, configurable) for SutraMotion to stop any worker on those cards before returning,
so training never starts while a SutraMotion worker still holds VRAM on its card.

### 6.3 `training_claim.py` — Reference

```python
from __future__ import annotations
import json, os, time
from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class Claim:
    uuids: frozenset[str] | None       # None = all cards (legacy lock)
    pid: int | None
    stale: bool

def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0); return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True

def read_claim(claim_file: Path, legacy_lock: Path) -> Claim | None:
    if legacy_lock.exists():
        return Claim(uuids=None, pid=None, stale=False)
    if not claim_file.exists():
        return None
    try:
        d = json.loads(claim_file.read_text())
    except json.JSONDecodeError:
        return Claim(uuids=None, pid=None, stale=False)          # unreadable claim blocks everything
    pid = d.get("pid")
    return Claim(uuids=frozenset(d.get("uuids") or []) or None, pid=pid, stale=bool(pid) and not _alive(pid))

def write_claim(claim_file: Path, uuids: list[str], pid: int, note: str = "") -> None:
    claim_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = claim_file.with_suffix(".tmp")
    tmp.write_text(json.dumps({"owner": "sutramotion-training", "pid": pid, "uuids": uuids,
                               "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "note": note}))
    os.replace(tmp, claim_file)

def is_claimed(claim: Claim | None, uuid: str) -> bool:
    return claim is not None and (claim.uuids is None or uuid in claim.uuids)
```

## 7. Leases (GPU-FR-05, GPU-NFR-04)

### 7.1 Lease file

`<lease_dir>/<UUID>.lease` is opened and locked with `fcntl.flock(fd, LOCK_EX | LOCK_NB)`. The kernel releases the lock if
the worker daemon dies, so a crash can never leave a card locked. Content (for humans and the UI):

```json
{"holder": "sutramotion-worker", "daemon_pid": 51200, "worker_pid": 51388, "role": "tts", "job_id": 42,
 "node_id": "tts:architecture_01/s3", "since": "2026-12-01T21:10:00+05:30"}
```

### 7.2 `leases.py` — Reference

```python
from __future__ import annotations
import fcntl, json, os, time
from pathlib import Path

class LeaseBusy(Exception): ...

class Lease:
    def __init__(self, lease_dir: Path, uuid: str) -> None:
        lease_dir.mkdir(parents=True, exist_ok=True)
        self.path = lease_dir / f"{uuid}.lease"
        self.fd: int | None = None

    def acquire(self, info: dict) -> None:
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            raise LeaseBusy(self.path.name)
        os.ftruncate(fd, 0)
        os.write(fd, json.dumps({**info, "daemon_pid": os.getpid(), "since": time.time()}).encode())
        self.fd = fd

    def update(self, info: dict) -> None:
        assert self.fd is not None
        os.lseek(self.fd, 0, 0); os.ftruncate(self.fd, 0)
        os.write(self.fd, json.dumps({**info, "daemon_pid": os.getpid(), "since": time.time()}).encode())

    def release(self) -> None:
        if self.fd is not None:
            os.ftruncate(self.fd, 0)
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            os.close(self.fd)
            self.fd = None
```

## 8. Pinned workers (GPU-FR-08)

### 8.1 Environment construction — Reference

```python
import os

DEVICE_VARS = ("ROCR_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES", "CUDA_VISIBLE_DEVICES", "GPU_DEVICE_ORDINAL")

def worker_env(uuid: str | None, cfg_env: dict[str, str]) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in DEVICE_VARS}
    env.update(cfg_env)
    if uuid is None:                         # CPU fallback: hide every GPU from the worker
        env["ROCR_VISIBLE_DEVICES"] = ""     # verify on your stack that an empty value hides all GPUs; else use "-1"
        env["SUTRAMOTION_DEVICE"] = "cpu"
    else:
        env["ROCR_VISIBLE_DEVICES"] = uuid   # the worker then sees exactly one device, index 0
        env["SUTRAMOTION_DEVICE"] = "gpu"
    env["SUTRAMOTION_GPU_UUID"] = uuid or ""
    return env
```

Only `ROCR_VISIBLE_DEVICES` is set; `HIP_VISIBLE_DEVICES` is removed so the two cannot disagree. Inside the worker the
device is always `cuda:0` (PyTorch ROCm) when `SUTRAMOTION_DEVICE=gpu`. AMD documents `ROCR_VISIBLE_DEVICES` as accepting
indices or UUIDs, and notes that environment variables are not a security boundary
([ROCm GPU isolation](https://rocm.docs.amd.com/understand/gpu_isolation.html)); here they separate cooperative workers only.

### 8.2 Process ownership

```python
import signal, subprocess

def start_worker(argv: list[str], env: dict[str, str], nice: int = 5) -> subprocess.Popen:
    return subprocess.Popen(argv, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, bufsize=1, start_new_session=True,      # own process group
                            preexec_fn=lambda: os.nice(nice))

def stop_worker(p: subprocess.Popen, grace_s: float = 10.0) -> None:
    if p.poll() is not None:
        return
    try:
        p.stdin.write('{"op":"exit"}\n'); p.stdin.flush()
        p.wait(timeout=2)
        return
    except Exception:
        pass
    os.killpg(p.pid, signal.SIGTERM)
    try:
        p.wait(timeout=grace_s)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL); p.wait()
```

### 8.3 Worker protocol (all GPU and model workers)

JSON lines; one request → one response; logs only on stderr.

| Direction | Message | Meaning |
| --- | --- | --- |
| → | `{"op":"load", "device":"cuda:0"|"cpu", "model":..., "voice":{...}}` | Load model(s) once |
| ← | `{"op":"ready", "model":..., "model_sha256":..., "version":..., "vram_mb":...}` | Loaded |
| → | `{"op":"synth", "key":..., "text":..., "out":..., "seed":...}` | TTS item |
| → | `{"op":"align", "key":..., "wav":..., "segments":[...]}` | Alignment item |
| → | `{"op":"generate", ...}` | Critic/B-roll item |
| ← | `{"op":"done", "key":..., "ok":true, ...}` / `{"op":"error", "key":..., "error":"..."}` | Result |
| → | `{"op":"ping"}` ← `{"op":"pong", "vram_mb":...}` | Health check every 30 s when idle |
| → | `{"op":"exit"}` | Graceful stop |

Timeouts: `load` 600 s; `synth` 10 × expected audio duration (min 30 s); `align` 120 s; `ping` 5 s. A timeout ⇒ `stop_worker`,
one restart, then fallback per role.

## 9. Scheduler (`sutramotion/gpu/scheduler.py`)

### 9.1 Lane states

```mermaid
stateDiagram-v2
  [*] --> idle
  idle --> leased: grant to a role
  leased --> idle: worker idle longer than idle_release_s / job done
  idle --> claimed_training: claim includes this UUID
  leased --> claimed_training: claim appears (stop worker)
  claimed_training --> idle: claim removed
  idle --> paused_thermal: temp ≥ thermal_pause_c
  leased --> paused_thermal: temp ≥ thermal_pause_c (stop worker)
  paused_thermal --> idle: temp < thermal_pause_c − 5
  idle --> occupied_external: unknown process VRAM > threshold
  occupied_external --> idle: external process gone
  idle --> offline: calibration failed / device missing
  offline --> idle: calibration passes
```

### 9.2 Grant decision — Reference

```python
from __future__ import annotations
import threading, time
from contextlib import contextmanager
from dataclasses import dataclass, field

@dataclass
class Grant:
    role: str
    uuid: str | None              # None = CPU fallback
    env: dict[str, str]
    pool: "WorkerPool | None" = None
    reason: str = ""

class RoleSkipped(Exception): ...

class GpuScheduler:
    def __init__(self, cfg, backend, events, calibration):
        self.cfg, self.backend, self.events, self.cal = cfg, backend, events, calibration
        self.lock = threading.Condition()
        self.state: dict[str, str] = {c.uuid: "idle" for c in cfg.cards.values()}
        self.leases: dict[str, Lease] = {}
        self.holder: dict[str, str] = {}          # uuid -> role currently holding it
        self.pools: dict[tuple[str, str], WorkerPool] = {}

    def uuid_for(self, role: str) -> str:
        return self.cfg.cards[self.cfg.roles[role].card].uuid

    def _blocked_reason(self, uuid: str) -> str | None:
        st = self.state[uuid]
        if st in ("claimed_training", "paused_thermal", "occupied_external", "offline"):
            return st
        if not self.cfg.concurrent_lanes_allowed and any(s == "leased" and u != uuid for u, s in self.state.items()):
            return "single_lane_mode"
        return None

    @contextmanager
    def lease(self, role: str, job_node: str, wait_s: float = 900):
        uuid = self.uuid_for(role)
        deadline = time.monotonic() + wait_s
        with self.lock:
            while True:
                reason = self._blocked_reason(uuid)
                if reason is None and (self.state[uuid] == "idle" or self.holder.get(uuid) == role):
                    break
                if reason in ("claimed_training", "offline", "occupied_external") or time.monotonic() > deadline:
                    fb = self.cfg.roles[role].fallback
                    self.events("gpu.fallback", {"role": role, "uuid": uuid, "reason": reason or "timeout", "fallback": fb})
                    if fb == "skip":
                        raise RoleSkipped(f"{role}: {reason or 'timeout'}")
                    yield Grant(role, None, worker_env(None, self.cfg.env), pool=self._pool(role, None), reason=reason or "timeout")
                    return
                self.lock.wait(timeout=1.0)
            if self.state[uuid] == "idle":
                lease = Lease(self.cfg.lease_dir, uuid)
                lease.acquire({"role": role, "node_id": job_node})
                self.leases[uuid], self.holder[uuid], self.state[uuid] = lease, role, "leased"
                self.events("gpu.update", {"uuid": uuid, "state": "leased", "role": role})
        try:
            yield Grant(role, uuid, worker_env(uuid, self.cfg.env), pool=self._pool(role, uuid))
        finally:
            with self.lock:
                self._touch(uuid)          # starts idle timer; release happens in the monitor after idle_release_s
                self.lock.notify_all()

    def _pool(self, role: str, uuid: str | None) -> "WorkerPool":
        key = (role, uuid or "cpu")
        if key not in self.pools:
            self.pools[key] = WorkerPool(role, uuid, worker_env(uuid, self.cfg.env))
        return self.pools[key]
```

`WorkerPool` keeps one persistent worker per (role, card or CPU): `pool.client(provider_name)` starts the provider's worker
on first use with the pool's env, sends `load`, and returns a client with `request(msg, timeout)`. The monitor releases a
lease (stops the pool's worker, `lease.release()`, state → `idle`) when the pool has been idle for `idle_release_s`.

The executor passes `grant.env` as `RunCtx.gpu_env` and the `Grant` itself as `RunCtx.gpu_grant`; GPU nodes call
`ctx.gpu_grant.pool.client("qwen3tts")` to get their worker. CPU fallback grants have `uuid=None` and a CPU pool.

### 9.3 Monitor loop — Reference

```python
def monitor_tick(self) -> None:
    claim = read_claim(self.cfg.training_claim_file, self.cfg.legacy_training_lock)
    devs = {d.uuid: d for d in self.backend.list()}
    own_pids = {p.pid for pool in self.pools.values() for p in pool.pids()}
    with self.lock:
        for card in self.cfg.cards.values():
            u = card.uuid
            d = devs.get(u)
            new = self.state[u]
            if d is None or self.cal.failed(u):
                new = "offline"
            elif is_claimed(claim, u):
                new = "claimed_training"
            elif d.temp_c is not None and d.temp_c >= self.cfg.thermal_pause_c:
                new = "paused_thermal"
            elif self.state[u] == "paused_thermal" and d.temp_c is not None and d.temp_c >= self.cfg.thermal_pause_c - 5:
                new = "paused_thermal"
            elif any(pid not in own_pids and mb > self.cfg.external_vram_mb_threshold for pid, mb in d.pids.items()):
                new = "occupied_external"
            elif self.state[u] in ("claimed_training", "paused_thermal", "occupied_external", "offline"):
                new = "idle"
            elif self.state[u] == "leased" and self._idle_for(u) > self.cfg.roles[self.holder[u]].idle_release_s:
                self._release(u); new = "idle"
            if new != self.state[u]:
                if new in ("claimed_training", "paused_thermal", "occupied_external", "offline") and u in self.leases:
                    self._stop_and_release(u, reason=new)          # stops the worker, releases the lease
                self.state[u] = new
                self.events("gpu.update", {"uuid": u, "state": new})
            self._write_status_row(u, d)
        self.lock.notify_all()
```

Run `monitor_tick` every `poll_seconds` in a daemon thread started by `sutramotion worker`. Each tick writes one `gpu_status`
row per card and, when anything changed, one `gpu.update` event.

### 9.4 Concurrency examples

| Situation | R9700 lane | 9070 XT lane | CPU |
| --- | --- | --- | --- |
| Training idle, concurrent allowed | `tts` for project A | `drafter` for idea B | Manim for project C |
| Training claims R9700 | `claimed_training`; `tts` falls back to CPU | `drafter` continues | Manim capped at 2 jobs |
| Training claims both | `claimed_training` | `claimed_training` | TTS on CPU, Manim capped |
| LM Studio running on R9700 | `occupied_external`; `tts` waits up to 15 min, then CPU | free | — |
| R9700 at 86 °C | `paused_thermal`; resume at < 80 °C | unaffected | — |

## 10. LLM server placement (GPU-FR-12)

### 10.1 Managed mode (recommended)

SutraMotion starts `llama-server` as the `drafter` role's worker, pinned by UUID:

```bash
ROCR_VISIBLE_DEVICES=GPU-<9070XT> /opt/llama.cpp/bin/llama-server \
  -m /models/qwen3-8b-q4_k_m.gguf --host 127.0.0.1 --port 8091 -ngl 99 -c 8192
```

Readiness: poll `GET http://127.0.0.1:8091/health` until 200 (timeout 180 s). The drafter provider then uses
`base_url=http://127.0.0.1:8091/v1`. The server stops when the `drafter` lease is idle for `idle_release_s` (default 120 s).
Build llama.cpp with HIP for your GPU target (the R9700 and RX 9070 XT are RDNA4); this is an install step documented in
`docs/gpu.md`, not something SutraMotion compiles.

### 10.2 External mode (LM Studio)

SutraMotion cannot pin a server it did not start. Before each draft:

1. Find the server's PID by port (`ss -ltnp 'sport = :1234'`).
2. Look it up in the per-card process lists from §5.4.
3. Refuse if the PID holds VRAM on a card that is `claimed_training` or held by a SutraMotion lease for another role; otherwise
   proceed and record "external server on <UUID>" in the job.
4. If attribution is impossible on your ROCm version, proceed only when `drafter` is configured with `allow_unverified_external: true`
   (default false) and show a warning badge.

## 11. CPU fallback behaviour

| Role | CPU behaviour | Notes |
| --- | --- | --- |
| `tts` (Qwen3-TTS) | Same worker with `device=cpu` | Slow (record real-time factor in bench); acceptable for short segments |
| `tts` (Kokoro) | Always CPU | Draft voice; not a GPU role |
| `align` (WhisperX) | `device=cpu`, `compute_type=int8` where applicable | Alignment model only; small |
| `drafter`, `critic`, `broll` | Skipped | UI shows "skipped: <reason>"; nothing blocks export |

## 12. Interaction with the CPU-heavy lanes

While any training claim exists, the executor caps `cpu_heavy` concurrency at 2, runs subprocesses with `nice -n 15`, and
passes `threads=4` to FFmpeg encodes. `ionice -c2 -n7` is applied to Manim and FFmpeg subprocesses. These caps are part of
verification step 4.

## 13. Testing without GPUs (GPU-NFR-06)

`sutramotion/gpu/fake.py` — Reference:

```python
from __future__ import annotations
from dataclasses import dataclass, field
from .devices import DeviceStatus

@dataclass
class FakeGpuBackend:
    devices: dict[str, DeviceStatus] = field(default_factory=lambda: {
        "GPU-AAAAAAAAAAAAAAAA": DeviceStatus("GPU-AAAAAAAAAAAAAAAA", "Radeon AI PRO R9700", "0000:03:00.0", 32768, 300, 45.0),
        "GPU-BBBBBBBBBBBBBBBB": DeviceStatus("GPU-BBBBBBBBBBBBBBBB", "Radeon RX 9070 XT", "0000:0b:00.0", 16384, 250, 44.0),
    })
    def list(self) -> list[DeviceStatus]:
        return list(self.devices.values())
    def set_temp(self, uuid: str, t: float) -> None: self.devices[uuid].temp_c = t
    def add_external(self, uuid: str, pid: int, mb: int) -> None: self.devices[uuid].pids[pid] = mb
    def clear_external(self, uuid: str) -> None: self.devices[uuid].pids.clear()
```

Fake workers: `tests/gpu/fake_worker.py` implements the JSON-lines protocol, records `ROCR_VISIBLE_DEVICES` it saw, sleeps
per request, and can be told to crash or hang.

Required tests (`tests/gpu/`):

| Test | Asserts |
| --- | --- |
| `test_config_rejects_device_env` | `env` containing `HIP_VISIBLE_DEVICES` fails validation |
| `test_worker_env_pins_uuid` | Worker sees `ROCR_VISIBLE_DEVICES=<uuid>`, no `HIP_VISIBLE_DEVICES` |
| `test_claimed_card_never_granted` | With claim on R9700, `lease("tts")` returns CPU grant; `lease("broll")` raises `RoleSkipped` |
| `test_legacy_lock_blocks_both` | Legacy lock ⇒ both lanes `claimed_training` |
| `test_claim_stops_running_worker` | Claim appears mid-job ⇒ worker stopped within one tick; lease released; node retried on CPU |
| `test_single_lane_mode` | `concurrent_lanes_allowed=false` ⇒ second role waits while first card leased |
| `test_two_lanes_concurrent` | `true` ⇒ tts and drafter run at the same time on different UUIDs |
| `test_thermal_pause_and_resume` | 86 °C ⇒ `paused_thermal`; 79 °C ⇒ `idle` |
| `test_external_process` | Unknown PID with 2 GB ⇒ `occupied_external`; cleared ⇒ `idle` |
| `test_lease_released_on_crash` | Kill daemon process holding a lease ⇒ new process can acquire immediately |
| `test_stale_claim_still_honoured` | Dead PID claim ⇒ still blocks until `--force` release |
| `test_calibration_mismatch_offline` | Probe reports wrong VRAM ⇒ card `offline`, concurrent mode disabled |
| `test_rocm_smi_fixture_parse` | Parser handles captured real `rocm-smi --json` output |

## 14. Verification and benchmarks (GPU-FR-15)

`sutramotion gpu bench --step N` (owner only; refuses while training holds the card under test):

| Step | Condition | Procedure | Pass when |
| --- | --- | --- | --- |
| 1 | Training idle, R9700 alone | Qwen3-TTS 0.6B and 1.7B: 20 fixed sentences each; record real-time factor (RTF), peak VRAM, errors | 0 errors; you approve the quality |
| 2 | Training idle, 9070 XT alone | LLM: 5 drafting prompts, tokens/s and peak VRAM; Qwen3-TTS 0.6B for comparison | Drafts complete; VRAM < 90% |
| 3 | Training idle, both | TTS loop on R9700 and drafter loop on 9070 XT for 30 min | No crashes; each worker only on its UUID (lease + process list); temps < `thermal_pause_c` |
| 4 | Training on its declared card | SutraMotion workload on the other card + CPU renders; compare training step time 10 min before vs during | Difference within normal step-time variance (report mean ± sd for both windows); otherwise tighten CPU/IO caps |

`config/gpu_bench.json` (written by the bench; displayed in the GPU panel):

```json
{
  "rocm_version": "x.y.z",
  "calibrated_at": "2026-12-01T20:00:00+05:30",
  "cards": {"GPU-…R9700": {"name": "Radeon AI PRO R9700", "total_mb": 32624}, "GPU-…9070XT": {"name": "Radeon RX 9070 XT", "total_mb": 16304}},
  "step1": {"qwen3tts-0.6b": {"rtf": null, "peak_vram_mb": null, "errors": 0}, "qwen3tts-1.7b": {"rtf": null, "peak_vram_mb": null, "errors": 0}},
  "step2": {"llm": {"tokens_per_s": null, "peak_vram_mb": null}},
  "step3": {"duration_min": 30, "crashes": 0, "max_temp_c": {}},
  "step4": {"train_step_ms_before": {"mean": null, "sd": null}, "train_step_ms_during": {"mean": null, "sd": null}},
  "concurrent_lanes_recommended": false
}
```

(Values are filled by the bench; `null` means not yet measured. Do not hand-edit numbers.)

When step 3 passes, the bench sets `concurrent_lanes_recommended: true`; the owner then sets `concurrent_lanes_allowed: true`
in `config/gpu.yaml` (or clicks "Enable dual lanes" in Settings, which edits the file with ruamel).

## 15. Failure modes

| Failure | Detection | Response |
| --- | --- | --- |
| Device disappears (driver reset) | Missing from `list()` | Lane `offline`; stop worker; nodes retry on fallback |
| Worker hangs | Request or ping timeout | `stop_worker`; restart once; then fallback |
| Worker OOM | `error` message containing "out of memory" or exit code | Retry once with smaller batch (TTS: one sentence); then fallback |
| Training starts without a claim | External process VRAM above threshold | `occupied_external`; warn in UI: "unclaimed GPU process — is training running?" |
| Claim file unreadable | JSON error | Treat as legacy lock: block both cards |
| Lease file left behind | `flock` not held | Ignored (lock is the source of truth); content overwritten on next acquire |
| Calibration mismatch | Probe result | Card `offline`; `concurrent_lanes_allowed` forced false until fixed |
| Thermal runaway | `temp_c ≥ thermal_pause_c` | Stop worker; resume below limit − 5 °C |

## 16. Operator runbook

```bash
sutramotion gpu list                       # UUID, bus, name, VRAM, temp, state, lease holder, processes
sutramotion gpu calibrate                  # runs the probe per UUID; writes data/gpu_calibration.json
sutramotion gpu claim --for training --uuid GPU-… --pid $$
sutramotion gpu release --for training [--force]
sutramotion gpu bench --step 1|2|3|4
sutramotion gpu roles                      # print role → card mapping
journalctl --user -u sutramotion-worker -f | grep gpu
```

## 17. Traceability

| Requirement | Implemented in | Verified by (checklist) |
| --- | --- | --- |
| GPU-FR-01, 02 | `devices.py` | CK-GPU-01, CK-GPU-02 |
| GPU-FR-03 | `probe.py`, `calibration.py` | CK-GPU-03 |
| GPU-FR-04 | `models/gpu.py`, `scheduler.uuid_for` | CK-GPU-04 |
| GPU-FR-05, NFR-04 | `leases.py` | CK-GPU-05, CK-GPU-06 |
| GPU-FR-06, 07 | `training_claim.py`, CLI | CK-GPU-07, CK-GPU-08, CK-GPU-09 |
| GPU-FR-08 | `worker_env`, `start_worker`, `stop_worker` | CK-GPU-10 |
| GPU-FR-09 | `scheduler.lease` fallback | CK-GPU-11 |
| GPU-FR-10 | `_blocked_reason` | CK-GPU-12, CK-GPU-13 |
| GPU-FR-11 | `monitor_tick` | CK-GPU-14 |
| GPU-FR-12 | `providers/llm`, managed server | CK-GPU-15 |
| GPU-FR-13 | `_write_status_row`, events | CK-GPU-16 |
| GPU-FR-14 | executor meta | CK-GPU-17 |
| GPU-FR-15 | `bench.py` | CK-GPU-18 |
| GPU-FR-16 | daemon startup | CK-GPU-19 |
| GPU-NFR-01, 02 | import-linter contract | CK-GPU-20 |

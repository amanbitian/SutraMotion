# SutraMotion — Architecture (architecture.md)

> Companion to `spec.md`. `spec.md` says **what** SutraMotion must do; this file says **how** the parts fit and gives
> reference code for every non-trivial piece. Reference code is written to be copied and completed, not merely read:
> names, signatures, file paths and constants here are binding unless `spec.md` says otherwise. If you change a
> signature, record why in `DECISIONS.md`.
>
> GPU-specific design lives in `dual_gpu_connection.md`. Build order lives in `plan.md`. Verification lives in
> `checklist.md`.

---

## 0. How a coding agent should use this file

1. Read `spec.md` once end to end. Then read this file section by section **as you reach the matching phase in `plan.md`**.
2. Every code block marked **Reference** is intended to be pasted into the named file and then completed. Blocks marked
   **Sketch** show shape only.
3. Conventions used everywhere:
   - Python 3.11, `from __future__ import annotations` at the top of every module.
   - Type hints everywhere; `mypy --strict` should pass on `sutramotion/models`, `sutramotion/engine`, `sutramotion/compile`.
   - Paths are `pathlib.Path`. Never build paths with string concatenation.
   - All times inside the engine are **integer frames** at 30 fps, or **integer samples** at 48 kHz. Seconds appear only
     at boundaries (TTS output, FFmpeg arguments, SRT/ASS text).
   - Logging via `sutramotion.util.log.get_logger(__name__)`; never `print` outside the CLI.
   - No module outside `sutramotion/media/ffmpeg.py` invokes `ffmpeg` or `ffprobe`.
   - No module outside `sutramotion/gpu/` reads GPU state or sets GPU environment variables.

---

## 1. System context

```mermaid
flowchart LR
  subgraph Users
    P[Producer]:::u
    R[Reviewer]:::u
    O[Owner]:::u
  end
  subgraph Workstation["Ubuntu 24.04 workstation"]
    WEB["SutraMotion web app\n(FastAPI + React)"]
    WRK["sutramotion worker\n(executor + GPU scheduler)"]
    DB[("SQLite\nsutramotion.db")]
    FS[("Project files\nYAML + media + cache")]
    G1["Radeon AI PRO R9700\n32 GB"]
    G2["Radeon RX 9070 XT\n16 GB"]
    TR["model training\n(external)"]
  end
  LLM["LLM server\n(LM Studio / llama-server)"]
  P & R & O -->|HTTPS on LAN / Tailscale| WEB
  WEB <--> DB
  WEB --> FS
  WRK <--> DB
  WRK <--> FS
  WRK -->|pinned workers| G1
  WRK -->|pinned workers| G2
  TR -->|training claim file| WRK
  WRK -->|HTTP| LLM
```

**Trust boundaries**

| Boundary | Rule |
| --- | --- |
| Browser ↔ API | Session cookie auth; every route checks role; CSRF protected by SameSite=Lax + custom header `X-SutraMotion: 1` on mutating requests |
| API ↔ worker | Only through the SQLite queue and the filesystem; the API never spawns media processes |
| Worker ↔ GPU workers | JSON lines over stdin/stdout; workers have no network access requirements (LLM server excepted) |
| Engine ↔ `private/` | Only `sutramotion/util/paths.py` may resolve paths under `private/`; only the TTS provider (voice reference) and privacy scanner (denylist) call it |
| SutraMotion ↔ training | Read-only: SutraMotion reads the training claim file; it never writes it except via `sutramotion gpu claim` invoked by the training launcher |

---

## 2. Component map

| # | Component | Package / file | Process | Responsibility | Depends on |
| --- | --- | --- | --- | --- | --- |
| C1 | Models | `sutramotion/models/*` | any | Pydantic schemas for every file and message | pydantic |
| C2 | Loader | `sutramotion/compile/loader.py` | worker, API, CLI | Read YAML (ruamel round-trip) into models | C1 |
| C3 | Compiler | `sutramotion/compile/*` | worker, API (check only), CLI | Resolve facts, lint, privacy scan, classify build, write `plan.json` | C1, C2 |
| C4 | Hashing + cache | `sutramotion/engine/hashing.py`, `cache.py`, `verify.py`, `pins.py` | worker | Content addressing, atomic commit, verification, pinning | C1 |
| C5 | DAG + executor | `sutramotion/engine/dag.py`, `executor.py`, `journal.py`, `explain.py` | worker | Build node graph from plan, run nodes on lanes, journal, events | C3, C4, C9 |
| C6 | Nodes | `sutramotion/nodes/*` | worker (+ subprocesses) | One function per node type | C7, C8, C10, C11 |
| C7 | Providers | `sutramotion/providers/*` | worker + worker subprocesses | TTS, align, lip-sync, LLM, critic behind interfaces | C9 for GPU |
| C8 | Render | `sutramotion/render/*` | Manim subprocess | `CueScene`, layouts, templates | manim |
| C9 | GPU scheduler | `sutramotion/gpu/*` | worker | Discovery, leases, claims, pinned worker launch, monitoring | rocm-smi / amd-smi |
| C10 | Avatar | `sutramotion/avatar/*` | avatar subprocess | Rig loading, visemes → frames | Pillow, numpy |
| C11 | Media | `sutramotion/media/*` | any | FFmpeg/ffprobe wrapper, WAV IO, loudness | ffmpeg |
| C12 | Jobs | `sutramotion/jobs/*` | worker | SQLite queue, worker loop, event table | C13 |
| C13 | DB | `sutramotion/db/*` | API, worker | Schema, migrations, sessions | sqlite3 |
| C14 | Services | `sutramotion/services/*` | API, CLI | Every user action (ideas, builds, takes, review, bundles, users) | C3, C12, C13 |
| C15 | API | `sutramotion/api/*` | `sutramotion serve` | HTTP, auth, SSE, media range | C14 |
| C16 | Web front end | `web/` | browser | Screens, theme, player | C15 |
| C17 | CLI | `sutramotion/cli.py` | terminal | Typer commands mapping 1:1 to services | C14 |

---

## 3. Process model

| Process | Started by | Lifetime | Concurrency | Crash behaviour |
| --- | --- | --- | --- | --- |
| `sutramotion serve` | systemd user unit `sutramotion-web.service` | long-lived | Uvicorn, 1 process, async | Restarted by systemd; stateless |
| `sutramotion worker` | systemd user unit `sutramotion-worker.service` | long-lived | 1 process; thread pool for node orchestration | Restarted; running jobs → `interrupted` → re-queued; verified cache reused |
| Manim render | worker (subprocess per scene × format) | per node | up to CPU cap | Node fails; retried once |
| Avatar render | worker (subprocess per scene × format) | per node | up to CPU cap | Node fails; retried once |
| Kokoro worker | worker (persistent per build) | per build | 1 | Restarted once, then espeak fallback |
| GPU workers | GPU scheduler | per lease | 1 per card | Restart once, then CPU fallback or skip |
| FFmpeg | `media/ffmpeg.py` | per call | per node | Error raised with stderr tail |

**systemd user units (Reference)** — `deploy/systemd/sutramotion-web.service`:

```ini
[Unit]
Description=SutraMotion web app
After=network.target

[Service]
WorkingDirectory=%h/sutramotion
ExecStart=%h/sutramotion/.venv/bin/sutramotion serve --host 127.0.0.1 --port 8420
Restart=on-failure
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
```

`deploy/systemd/sutramotion-worker.service`:

```ini
[Unit]
Description=SutraMotion worker (executor + GPU scheduler)
After=sutramotion-web.service

[Service]
WorkingDirectory=%h/sutramotion
ExecStart=%h/sutramotion/.venv/bin/sutramotion worker
Restart=on-failure
Nice=10
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
```

Install with `systemctl --user enable --now sutramotion-web sutramotion-worker`.

---

## 4. End-to-end data flow

```mermaid
sequenceDiagram
  autonumber
  participant U as User (web)
  participant API as API
  participant DB as SQLite
  participant W as Worker
  participant C as Compiler
  participant G as GPU scheduler
  participant N as Nodes
  U->>API: POST /api/ideas (idea)
  U->>API: POST /api/ideas/{id}/convert
  API->>DB: insert project row; scaffold files
  U->>API: PUT storyboard (YAML)
  API->>C: compile (lint only)
  C-->>API: issues[] / ok
  U->>API: POST /api/projects/{id}/builds {formats:[youtube,reel]}
  API->>DB: insert job (queued)
  W->>DB: claim job
  W->>C: compile → plan.json, build_class
  W->>N: build DAG from plan
  loop each ready node
    W->>G: (GPU node) acquire lane
    G-->>W: lease + pinned worker
    W->>N: run node → cache commit
    W->>DB: event(node.finished)
  end
  W->>DB: bundle rows (candidate → qc_passed)
  API-->>U: SSE events (progress)
  U->>API: POST /api/approvals {bundle_id}
  U->>API: POST /api/bundles/{id}/publish
```

---

## 5. Directory and file contracts

### 5.1 Repository root

See `spec.md` → *Repository layout*. Additional files referenced here:

```text
deploy/systemd/*.service
scripts/gen_tokens.mjs           # brand.yaml → web/src/theme/tokens.css + tailwind theme
data/sutramotion.db              # SQLite (gitignored)
```

### 5.2 Project directory

```text
projects/<project_id>/
├── project.yaml                 # required
├── storyboard.yaml              # required
├── storyboard.draft.yaml        # optional, LLM output, never rendered as release
├── takes.yaml                   # accepted take per segment (written by services/takes.py)
├── recordings/<scene>/<seg>.wav # optional, for provider `recorded`
├── visemes_override/<scene>.yaml
└── build/                       # gitignored
    ├── compiled/plan.json
    ├── compiled/claims_report.md
    ├── journal.jsonl
    ├── current/<format>/...     # symlinks into cache
    └── output/publish/<date>/<format>/{final.mp4, captions.srt, cover.png, manifest.public.json, SHA256SUMS}
```

`takes.yaml` (Reference):

```yaml
# segment key = "<scene_id>/<segment_id>"
architecture_01/s1: {take: 2, provider: qwen3tts, spoken_sha: "9b1f…", accepted_by: aman, accepted_at: "2026-11-30T10:12:00+05:30"}
architecture_01/s2: {take: 1, provider: qwen3tts, spoken_sha: "77ac…", accepted_by: aman, accepted_at: "2026-11-30T10:13:10+05:30"}
```

An accepted take is valid only while `spoken_sha` equals the SHA-256 of the segment's current spoken text. If the text
changes, the acceptance is void and the segment shows "needs new take".

### 5.3 Cache

```text
cache/
├── tmp/<random>/                 # in-progress node outputs
└── <node>/<key[:2]>/<key>/
    ├── <outputs>                 # e.g. out.wav, cuemap.json, scene.mp4
    └── meta.json                 # written last = completion marker
```

`meta.json` (Reference):

```json
{
  "node": "scene_audio",
  "key": "3f9c…",
  "node_version": 2,
  "created_at": "2026-11-30T10:15:02+05:30",
  "inputs": {"scene_id": "architecture_01", "segments": ["…"], "gap_frames": 8},
  "outputs": {"scene.wav": {"bytes": 979200, "sha256": "…"}, "cuemap.json": {"bytes": 812, "sha256": "…"}},
  "probe": {"samples": 979200},
  "tools": {"ffmpeg": "6.1.1"},
  "lane": "cpu",
  "gpu_uuid": null,
  "warnings": [],
  "duration_ms": 412
}
```

---

## 6. Configuration files (complete examples)

All config files are validated by models in `sutramotion/models/`. Unknown keys are errors.

### 6.1 `config/brand.yaml`

```yaml
name: SutraMotion
tagline: Where Stories Come Alive
palette:
  indigo-900: "#120A2B"
  indigo-800: "#1B1140"
  saffron-500: "#F58A07"
  ember-600: "#DD5A0A"
  gold-500: "#D4950F"
  parchment-50: "#FBF1E6"
  white: "#FFFFFF"
  sky-400: "#4FA3FF"
  success: "#2E9E6B"
  error: "#C62828"
  player-surround: "#18181B"
video_tokens:           # used by Manim templates and ASS captions
  bg: indigo-900
  surface: indigo-800
  text: white
  text_dim: "#B9B2D6"
  accent: saffron-500
  global: saffron-500
  local: sky-400
  flow: gold-500
  warn: ember-600
fonts:
  display: {family: Montserrat, files: [assets/fonts/Montserrat-SemiBold.ttf, assets/fonts/Montserrat-Bold.ttf, assets/fonts/Montserrat-ExtraBold.ttf]}
  body: {family: Inter, files: [assets/fonts/Inter-Regular.ttf, assets/fonts/Inter-Medium.ttf, assets/fonts/Inter-SemiBold.ttf]}
  mono: {family: JetBrains Mono, files: [assets/fonts/JetBrainsMono-Regular.ttf]}
logo:
  emblem_png: assets/brand/emblem.png
  banner_png: assets/brand/banner.png
  emblem_svg: assets/brand/logo-emblem.svg      # traced placeholder until designer SVG arrives
  wordmark_svg: assets/brand/wordmark.svg
motifs:
  triangle_band: assets/brand/motifs/triangle-band.svg
  film_strip: assets/brand/motifs/film-strip.svg
  warli_icons:
    voice: assets/brand/warli/drummer.svg
    animate: assets/brand/warli/dancer.svg
    render: assets/brand/warli/camera.svg
caption_styles:
  sutramotion_pop:
    font: Montserrat
    weight: 800
    size_px: 72                 # at 1080 px frame width
    text_color: white
    active_color: saffron-500
    box_color: indigo-900
    box_opacity: 0.70
    pop_frames: 6
    pop_scale: 1.12
    max_words_per_line: 4
    max_lines: 2
  sutramotion_clean:
    font: Inter
    weight: 600
    size_px: 44
    text_color: white
    active_color: white
    box_color: indigo-900
    box_opacity: 0.55
    pop_frames: 0
    pop_scale: 1.0
    max_words_per_line: 7
    max_lines: 2
```

### 6.2 `config/formats.yaml`

```yaml
youtube:
  width: 1920
  height: 1080
  fps: 30
  captions: {mode: sidecar, style: sutramotion_clean, burn: false}
  safe: {left: 96, right: 96, top: 54, bottom: 54}
  caption_band: null                       # sidecar captions: no band reserved
  avatar: {corner: {anchor: bottom_right, scale: 0.5, margin: [48, 0], zone: [480, 540]}, full: {anchor: bottom_center, scale: 0.9}}
  watermark: {anchor: top_right, margin: [40, 30], opacity: 0.6, height_px: 72}
  cover: {width: 1280, height: 720}
  sting_seconds: 1.5
reel:
  width: 1080
  height: 1920
  fps: 30
  captions: {mode: burn_words, style: sutramotion_pop, burn: true}
  safe: {left: 80, right: 80, top: 250, bottom: 250}
  content_band: [250, 1150]                # y range of the diagram content box
  caption_band: [1150, 1450]
  avatar_band: [1450, 1670]
  avatar: {corner: {anchor: bottom_center, scale: 0.36, margin: [0, 250], zone: [360, 220]}, full: {anchor: bottom_center, scale: 0.7}}
  watermark: {anchor: top_left, margin: [80, 260], opacity: 0.6, height_px: 64}
  cover: {width: 1080, height: 1920, grid_crop: {width: 1080, height: 1440}}
  sting_seconds: 1.0
encode:
  video: {codec: libx264, profile: high, pix_fmt: yuv420p, crf_intermediate: 14, crf_final: 18, preset_intermediate: medium, preset_preview: veryfast, gop: 30}
  audio: {codec: aac, bitrate: 192k, sample_rate: 48000}
```

### 6.3 `config/gpu.yaml`

See `dual_gpu_connection.md` §4 for the full schema and semantics.

```yaml
cards:
  r9700:   {uuid: "GPU-REPLACE-ME-R9700",   name_hint: "AI PRO R9700"}
  rx9070xt: {uuid: "GPU-REPLACE-ME-9070XT", name_hint: "RX 9070 XT"}
roles:
  tts:     {card: r9700,    fallback: cpu,  max_vram_pct: 80}
  align:   {card: r9700,    fallback: cpu,  max_vram_pct: 80}
  broll:   {card: r9700,    fallback: skip, max_vram_pct: 95}
  drafter: {card: rx9070xt, fallback: skip, max_vram_pct: 90}
  critic:  {card: rx9070xt, fallback: skip, max_vram_pct: 90}
training_claim_file: /run/user/1000/sutramotion-training.json
legacy_training_lock: /run/user/1000/sutramotion-training.lock
thermal_pause_c: 85
poll_seconds: 10
concurrent_lanes_allowed: false      # set true only after verification step 3 passes
env:
  ROCBLAS_USE_HIPBLASLT: "0"
```

### 6.4 `config/lexicon.yaml`, `public_facts/*.yaml`, `project.yaml`, `storyboard.yaml`

Exactly as in `spec.md` → *Project inputs and schemas*. Two additions:

```yaml
# project.yaml — release policy (defaults shown)
release:
  allowed_voices: [qwen3tts]        # add "recorded" when you want to allow your own recordings in releases
  require_approved_rig: true
```

---

## 7. Data models (Reference code)

### 7.1 `sutramotion/models/base.py`

```python
from __future__ import annotations
from pydantic import BaseModel, ConfigDict

class Strict(BaseModel):
    """Base for every file/message model: unknown keys are errors, instances are immutable."""
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
```

### 7.2 `sutramotion/models/facts.py`

```python
from __future__ import annotations
import re
from typing import Literal
from pydantic import Field, field_validator, model_validator
from .base import Strict

FACT_ID = r"^[a-z0-9_]+(\.[a-z0-9_]+)+$"
FactKind = Literal["concept", "implemented", "measured", "target"]

class Evidence(Strict):
    type: Literal["model_config", "eval_run", "training_log", "manual"]
    ref: str | None = None
    checkpoint: str | None = None

class Checkpoint(Strict):
    id: str
    config_sha256: str

class Fact(Strict):
    id: str = Field(pattern=FACT_ID)
    value: str | int | float
    unit: str | None = None
    display: str
    spoken: str | None = None
    kind: FactKind
    status: Literal["draft", "approved"]
    visibility: Literal["public", "internal"]
    evidence: Evidence | None = None
    description: str | None = None          # one line, shown to the LLM drafter

    @field_validator("spoken")
    @classmethod
    def spoken_has_no_digits(cls, v: str | None) -> str | None:
        if v is not None and re.search(r"\d", v):
            raise ValueError("spoken form must not contain digits; write numbers as words")
        return v

    @model_validator(mode="after")
    def measured_needs_evidence(self) -> "Fact":
        if self.kind == "measured":
            if self.evidence is None or self.evidence.type not in ("eval_run", "training_log"):
                raise ValueError(f"{self.id}: measured facts need evidence of type eval_run or training_log")
        return self

    def spoken_or_display(self) -> str:
        return self.spoken or self.display

class FactSet(Strict):
    snapshot_id: str
    checkpoint: Checkpoint
    facts: list[Fact]

    @model_validator(mode="after")
    def unique_ids_and_checkpoint(self) -> "FactSet":
        ids = [f.id for f in self.facts]
        dupes = {i for i in ids if ids.count(i) > 1}
        if dupes:
            raise ValueError(f"duplicate fact ids: {sorted(dupes)}")
        for f in self.facts:
            if f.kind == "measured" and f.evidence and f.evidence.checkpoint != self.checkpoint.id:
                raise ValueError(f"{f.id}: evidence checkpoint {f.evidence.checkpoint} != snapshot checkpoint {self.checkpoint.id}")
        return self

    def by_id(self) -> dict[str, Fact]:
        return {f.id: f for f in self.facts}
```

### 7.3 `sutramotion/models/lexicon.py`

```python
from __future__ import annotations
from pydantic import model_validator
from .base import Strict

class Lexicon(Strict):
    pronounce: dict[str, str] = {}
    literal_tokens: list[str] = []

    @model_validator(mode="after")
    def no_overlapping_keys(self) -> "Lexicon":
        keys = list(self.pronounce)
        for a in keys:
            for b in keys:
                if a != b and a in b:
                    raise ValueError(f"lexicon key '{a}' is a substring of '{b}'; make keys disjoint")
        return self
```

### 7.4 `sutramotion/models/storyboard.py`

```python
from __future__ import annotations
from typing import Any, Literal
from pydantic import Field, model_validator
from .base import Strict

Tense = Literal["concept", "implemented", "measured", "planned"]
SLUG = r"^[a-z0-9_]+$"

class Segment(Strict):
    id: str = Field(pattern=SLUG)
    text: str = Field(min_length=1)
    cue: str = Field(pattern=SLUG)
    tense: Tense = "concept"
    claim_fact: str | None = None            # required for comparison phrases
    gap_frames: int | None = Field(default=None, ge=0, le=90)

class AvatarSpec(Strict):
    mode: Literal["off", "corner", "full"] = "off"
    expression: Literal["neutral", "explaining", "focused"] = "neutral"

class Scene(Strict):
    id: str = Field(pattern=SLUG)
    title: str
    template: str
    params: dict[str, Any] = {}
    avatar: AvatarSpec = AvatarSpec()
    segments: list[Segment] = Field(min_length=1)
    head_frames: int | None = Field(default=None, ge=0, le=90)
    tail_frames: int | None = Field(default=None, ge=0, le=90)
    reel_only: bool = False                    # hook scenes

    @model_validator(mode="after")
    def unique_segments(self) -> "Scene":
        ids = [s.id for s in self.segments]
        if len(ids) != len(set(ids)):
            raise ValueError(f"scene {self.id}: duplicate segment ids")
        return self

class ThumbSource(Strict):
    scene: str
    frame: int = Field(ge=0)

class Thumbnail(Strict):
    title: str
    from_: ThumbSource = Field(alias="from")
    avatar: bool = False

class ReelCaptions(Strict):
    style: str = "sutramotion_pop"

class ReelCut(Strict):
    scenes: list[str] | None = None
    hook_variants: list[str] = []
    captions: ReelCaptions = ReelCaptions()

class Storyboard(Strict):
    thumbnails: dict[Literal["youtube", "reel"], Thumbnail] = {}
    reel: ReelCut | None = None
    scenes: list[Scene] = Field(min_length=1)

    @model_validator(mode="after")
    def cross_checks(self) -> "Storyboard":
        ids = [s.id for s in self.scenes]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate scene ids")
        known = set(ids)
        if self.reel:
            for sid in (self.reel.scenes or []) + self.reel.hook_variants:
                if sid not in known:
                    raise ValueError(f"reel refers to unknown scene '{sid}'")
        for fmt, t in self.thumbnails.items():
            if t.from_.scene not in known:
                raise ValueError(f"thumbnail {fmt} refers to unknown scene '{t.from_.scene}'")
        return self

    def scenes_for(self, fmt: str, hook: str | None = None) -> list[Scene]:
        by_id = {s.id: s for s in self.scenes}
        if fmt == "youtube":
            return [s for s in self.scenes if not s.reel_only]
        order = list(self.reel.scenes) if self.reel and self.reel.scenes else [s.id for s in self.scenes if not s.reel_only]
        if self.reel and self.reel.hook_variants:
            chosen = hook or self.reel.hook_variants[0]
            order = [chosen] + [sid for sid in order if sid not in self.reel.hook_variants]
        return [by_id[sid] for sid in order]
```

### 7.5 `sutramotion/models/project.py`

```python
from __future__ import annotations
from pathlib import Path
from typing import Literal
from pydantic import Field, field_validator
from .base import Strict

class Timing(Strict):
    fps: Literal[30] = 30
    sample_rate: Literal[48000] = 48000

class Loudness(Strict):
    lufs: float = -14.0
    true_peak_dbtp: float = -1.0

class ProviderRef(Strict):
    name: str
    voice: str | None = None
    base_url: str | None = None
    model: str | None = None
    gpu_role: str | None = None

class Providers(Strict):
    tts: ProviderRef = ProviderRef(name="kokoro", voice="am_michael")
    align: ProviderRef = ProviderRef(name="whisperx")
    lipsync: ProviderRef = ProviderRef(name="amplitude")
    llm: ProviderRef = ProviderRef(name="none")
    critic: ProviderRef = ProviderRef(name="none")

class Defaults(Strict):
    gap_frames: int = Field(8, ge=0, le=90)
    head_frames: int = Field(9, ge=0, le=90)
    tail_frames: int = Field(15, ge=0, le=90)

class ReleasePolicy(Strict):
    allowed_voices: list[str] = ["qwen3tts"]
    require_approved_rig: bool = True

class Project(Strict):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    title: str
    facts: Path
    fact_snapshot: str
    lexicon: Path
    brand: Path
    formats: list[Literal["youtube", "reel"]] = ["youtube"]
    timing: Timing = Timing()
    loudness: Loudness = Loudness()
    providers: Providers = Providers()
    avatar: dict[str, Path]
    privacy: dict[str, Path]
    defaults: Defaults = Defaults()
    release: ReleasePolicy = ReleasePolicy()

    @field_validator("formats")
    @classmethod
    def unique_formats(cls, v: list[str]) -> list[str]:
        if len(v) != len(set(v)):
            raise ValueError("formats must be unique")
        return v
```

### 7.6 `sutramotion/models/cuemap.py`

```python
from __future__ import annotations
from pydantic import Field, model_validator
from .base import Strict

FPS = 30
SAMPLE_RATE = 48_000
SAMPLES_PER_FRAME = SAMPLE_RATE // FPS   # 1600 — never compute this any other way

class CueSpan(Strict):
    start: int = Field(ge=0)
    end: int = Field(ge=0)

class SegmentTiming(Strict):
    id: str
    cue: str
    start: int
    frames: int
    samples: int

class CueMap(Strict):
    scene_id: str
    fps: int = FPS
    total_frames: int
    cues: dict[str, CueSpan]
    segments: list[SegmentTiming]

    @model_validator(mode="after")
    def spans_inside(self) -> "CueMap":
        for name, c in self.cues.items():
            if not (0 <= c.start < c.end <= self.total_frames):
                raise ValueError(f"cue {name} out of range")
        return self

class Word(Strict):
    text: str           # display text of the word, punctuation attached
    segment_id: str
    start: int          # frame, inclusive
    end: int            # frame, exclusive

class Words(Strict):
    scene_id: str
    source: str         # "whisperx" | "proportional"
    words: list[Word]
```

### 7.7 `sutramotion/models/plan.py`

```python
from __future__ import annotations
from typing import Any, Literal
from .base import Strict

BuildClass = Literal["draft", "release"]

class ResolvedSegment(Strict):
    id: str
    cue: str
    tense: str
    display_text: str        # placeholders replaced by fact.display
    spoken_text: str         # placeholders replaced by fact.spoken, lexicon applied
    facts_used: list[str]
    gap_frames: int

class ResolvedScene(Strict):
    id: str
    title: str
    template: str
    params: dict[str, Any]   # @fact references replaced by values
    labels: list[str]        # from template.labels(params)
    avatar_mode: str
    avatar_expression: str
    head_frames: int
    tail_frames: int
    segments: list[ResolvedSegment]
    reel_only: bool

class Issue(Strict):
    code: str                # e.g. "E_RAW_NUMBER"
    severity: Literal["error", "warning"]
    where: str               # "scenes[architecture_01].segments[s1].text"
    message: str

class Plan(Strict):
    project_id: str
    fact_snapshot: str
    build_class: BuildClass
    class_reasons: list[str]  # why it is a draft, if it is
    formats: list[str]
    scenes: list[ResolvedScene]
    order: dict[str, list[str]]      # format -> scene ids in order
    hook_variants: list[str]
    providers: dict[str, Any]
    issues: list[Issue]              # warnings only; errors abort compile
    plan_hash: str
```

### 7.8 `sutramotion/models/bundle.py`

```python
from __future__ import annotations
from datetime import datetime
from typing import Literal
from .base import Strict

BundleState = Literal["candidate", "qc_passed", "approved", "published", "superseded"]

class BundleFile(Strict):
    role: Literal["video", "captions", "cover", "manifest_public"]
    path: str
    sha256: str
    bytes: int

class Bundle(Strict):
    id: str                      # sha256 of the four files (see engine/bundle.py)
    project_id: str
    format: Literal["youtube", "reel"]
    build_class: Literal["draft", "release"]
    files: list[BundleFile]
    state: BundleState
    created_at: datetime
    qc_report_sha256: str | None = None
```

---

## 8. Compiler (`sutramotion/compile/`)

### 8.1 Pipeline

```mermaid
flowchart LR
  L[loader: YAML → models] --> S[snapshot check] --> R[resolve placeholders]
  R --> ST[status + visibility] --> N[raw-number lint] --> T[tense lint] --> CMP[comparison lint]
  CMP --> P[template params] --> CU[cue coverage] --> LB[labels pre-check]
  LB --> LX[lexicon + spoken digits check] --> PR[privacy scan] --> CL[classify build] --> W[write plan.json + claims_report.md]
```

Every pass appends `Issue` objects. After all passes: if any `severity == "error"` → raise `CompileError(issues)`; the CLI exits 2
and the API returns HTTP 422 with the issue list. Passes never stop early, so the user sees every problem at once.

### 8.2 Constants (`sutramotion/compile/lint.py`) — Reference

```python
from __future__ import annotations
import re

PLACEHOLDER = re.compile(r"\{\{\s*([a-z0-9_]+(?:\.[a-z0-9_]+)+)\s*\}\}")
PARAM_REF = re.compile(r"^@([a-z0-9_]+(?:\.[a-z0-9_]+)+)$")

NUMBER_WORDS = {
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
    "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
    "hundred", "thousand", "million", "billion", "trillion", "dozen", "half", "twice", "thrice",
    "double", "triple", "quarter", "percent",
}
# "one" is common in prose ("one of them"); allow it only in these phrases:
NUMBER_WORD_ALLOW = [r"\bone of\b", r"\bone by one\b", r"\bno one\b", r"\bsomeone\b", r"\banyone\b", r"\beveryone\b"]

RAW_NUMBER = re.compile(r"\d|%|\b\d+(\.\d+)?x\b", re.IGNORECASE)

COMPARISON = re.compile(
    r"\b(better than|worse than|outperform\w*|beats?|beating|faster than|slower than|"
    r"state[- ]of[- ]the[- ]art|sota|rivals?|surpass\w*|best[- ]in[- ]class|beats every)\b",
    re.IGNORECASE,
)

TENSE_FOR_KIND = {           # fact.kind -> allowed segment tenses
    "concept": {"concept", "implemented", "measured", "planned"},
    "implemented": {"implemented", "measured"},
    "measured": {"measured"},
    "target": {"planned"},
}
```

### 8.3 Resolution and lints — Reference

```python
from __future__ import annotations
import re
from dataclasses import dataclass, field
from sutramotion.models.facts import FactSet, Fact
from sutramotion.models.plan import Issue
from .lint import PLACEHOLDER, NUMBER_WORDS, NUMBER_WORD_ALLOW, RAW_NUMBER, COMPARISON, TENSE_FOR_KIND

@dataclass
class Ctx:
    facts: dict[str, Fact]
    literal_tokens: list[str]
    draft_mode: bool
    issues: list[Issue] = field(default_factory=list)

    def err(self, code: str, where: str, msg: str) -> None:
        self.issues.append(Issue(code=code, severity="error", where=where, message=msg))

    def warn(self, code: str, where: str, msg: str) -> None:
        self.issues.append(Issue(code=code, severity="warning", where=where, message=msg))

def resolve_text(ctx: Ctx, text: str, where: str) -> tuple[str, str, list[str]]:
    """Return (display_text, spoken_text_before_lexicon, fact_ids). Reports each unknown fact once."""
    used: list[str] = []
    for m in PLACEHOLDER.finditer(text):
        fid = m.group(1)
        f = ctx.facts.get(fid)
        if f is None:
            ctx.err("E_UNKNOWN_FACT", where, f"unknown fact '{fid}'")
            continue
        check_fact_usable(ctx, f, where)
        used.append(fid)

    def sub(render) -> str:
        return PLACEHOLDER.sub(lambda m: render(ctx.facts[m.group(1)]) if m.group(1) in ctx.facts else m.group(0), text)

    display = sub(lambda f: f.display)
    spoken = sub(lambda f: f.spoken_or_display())
    return display, spoken, used

def check_fact_usable(ctx: Ctx, f: Fact, where: str) -> None:
    if f.visibility == "internal":
        ctx.err("E_INTERNAL_FACT", where, f"fact '{f.id}' is internal and can never be rendered")
    elif f.status == "draft":
        if ctx.draft_mode:
            ctx.warn("W_DRAFT_FACT", where, f"fact '{f.id}' is draft; output will be watermarked DRAFT")
        else:
            ctx.err("E_DRAFT_FACT", where, f"fact '{f.id}' is not approved")

def lint_raw_numbers(ctx: Ctx, text: str, where: str) -> None:
    stripped = PLACEHOLDER.sub(" ", text)
    for tok in ctx.literal_tokens:
        stripped = stripped.replace(tok, " ")
    if RAW_NUMBER.search(stripped):
        ctx.err("E_RAW_NUMBER", where, "numbers must come from facts: use {{fact.id}}")
    lowered = stripped.lower()
    for allow in NUMBER_WORD_ALLOW:
        lowered = re.sub(allow, " ", lowered)
    for word in re.findall(r"[a-z]+", lowered):
        if word in NUMBER_WORDS:
            ctx.err("E_NUMBER_WORD", where, f"number word '{word}' must come from a fact")
            break

def lint_tense(ctx: Ctx, text: str, tense: str, where: str) -> None:
    for m in PLACEHOLDER.finditer(text):
        f = ctx.facts.get(m.group(1))
        if f and tense not in TENSE_FOR_KIND[f.kind]:
            ctx.err("E_TENSE", where, f"fact '{f.id}' is {f.kind}; segment tense '{tense}' not allowed "
                                      f"(allowed: {sorted(TENSE_FOR_KIND[f.kind])})")

def lint_comparison(ctx: Ctx, text: str, claim_fact: str | None, where: str) -> None:
    if COMPARISON.search(text):
        f = ctx.facts.get(claim_fact or "")
        if f is None or f.kind != "measured" or f.status != "approved":
            ctx.err("E_COMPARISON", where, "comparison phrases need claim_fact pointing to an approved measured fact")
```

### 8.4 Template params — Reference

```python
from typing import Any
from sutramotion.render.templates import REGISTRY       # name -> Template class
from .lint import PARAM_REF

def resolve_params(ctx: Ctx, raw: dict[str, Any], where: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    def walk(v: Any, path: str) -> Any:
        if isinstance(v, str) and (m := PARAM_REF.match(v)):
            f = ctx.facts.get(m.group(1))
            if f is None:
                ctx.err("E_UNKNOWN_FACT", path, f"unknown fact '{m.group(1)}'")
                return v
            check_fact_usable(ctx, f, path)
            return f.value
        if isinstance(v, dict):
            return {k: walk(x, f"{path}.{k}") for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x, f"{path}[{i}]") for i, x in enumerate(v)]
        return v
    for k, v in raw.items():
        out[k] = walk(v, f"{where}.{k}")
    return out

def validate_template(ctx: Ctx, template: str, params: dict[str, Any], cues_used: list[str], where: str):
    cls = REGISTRY.get(template)
    if cls is None:
        ctx.err("E_TEMPLATE", where, f"unknown template '{template}' (known: {sorted(REGISTRY)})")
        return None, []
    try:
        p = cls.Params.model_validate(params)
    except Exception as e:                       # pydantic.ValidationError
        ctx.err("E_PARAMS", where, str(e))
        return None, []
    required = list(cls.cues)
    missing = [c for c in required if c not in cues_used]
    extra = [c for c in cues_used if c not in required]
    dup = sorted({c for c in cues_used if cues_used.count(c) > 1})
    if missing: ctx.err("E_CUE_MISSING", where, f"cues not narrated: {missing}")
    if extra:   ctx.err("E_CUE_UNKNOWN", where, f"unknown cues: {extra}; template cues are {required}")
    if dup:     ctx.err("E_CUE_DUP", where, f"cue used by more than one segment: {dup}")
    order = [c for c in cues_used if c in required]
    if order != [c for c in required if c in order]:
        ctx.err("E_CUE_ORDER", where, f"cues must follow template order {required}")
    labels = cls().labels(p)
    for lab in labels:
        if len(lab) > cls.max_label_chars:
            ctx.err("E_LABEL_LONG", where, f"label too long ({len(lab)} > {cls.max_label_chars}): '{lab}'")
    return p, labels
```

### 8.5 Lexicon — Reference

```python
import re
from sutramotion.models.lexicon import Lexicon

def apply_lexicon(lex: Lexicon, spoken: str) -> str:
    # longest keys first; whole-word; case-sensitive
    for key in sorted(lex.pronounce, key=len, reverse=True):
        spoken = re.sub(rf"(?<![\w-]){re.escape(key)}(?![\w-])", lex.pronounce[key], spoken)
    return spoken
```

After the lexicon, `re.search(r"\d", spoken)` must be empty, otherwise `E_SPOKEN_DIGITS` (TTS engines read digits
unpredictably; numbers must reach TTS as words via `fact.spoken`).

### 8.6 Privacy scanner (`sutramotion/compile/privacy.py`) — Reference

```python
from __future__ import annotations
import re
from dataclasses import dataclass
from pathlib import Path
from sutramotion.util.paths import private_path

BUILTIN = [
    ("url",     re.compile(r"\bhttps?://\S+", re.I)),
    ("email",   re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    ("abspath", re.compile(r"(?<![\w.])/(?:home|mnt|data|srv|var|tmp|opt|media)/\S+")),
    ("mix",     re.compile(r"\b\d+(?:\.\d+)?\s?%\s*(?:of\s+)?(?:the\s+)?(?:data|dataset|corpus|mix|tokens)\b", re.I)),
]

@dataclass(frozen=True)
class Hit:
    surface: str          # e.g. "narration", "label", "caption", "thumbnail", "metadata", "manifest"
    where: str
    rule: str             # "denylist:7" or "builtin:url" — never the matched term itself

class PrivacyScanner:
    def __init__(self, denylist_rel: str = "denylist.txt") -> None:
        self.rules: list[tuple[str, re.Pattern[str]]] = [(f"builtin:{n}", p) for n, p in BUILTIN]
        path: Path = private_path(denylist_rel)        # only allowed accessor of private/
        if path.exists():
            for i, line in enumerate(path.read_text().splitlines(), 1):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                pat = line[3:] if line.startswith("re:") else re.escape(line)
                self.rules.append((f"denylist:{i}", re.compile(pat, re.I)))

    def scan(self, surface: str, where: str, text: str) -> list[Hit]:
        return [Hit(surface, where, rule) for rule, p in self.rules if p.search(text)]
```

Allowed exception: `url` hits inside the spec's own `Sources` are not scanned because sources never reach a video.
Captions, titles, labels, thumbnail text, MP4 metadata and `manifest.public.json` are always scanned.

### 8.7 Build classification (`sutramotion/compile/classify.py`) — Reference

```python
from __future__ import annotations
from pathlib import Path
import yaml   # PyYAML is fine for reading small files; ruamel for round-trip writes
from sutramotion.models.project import Project

DRAFT_ONLY_TTS = {"kokoro", "espeak", "chatterbox"}

def classify(project: Project, facts_draft_used: bool, takes_complete: bool,
             rig_dir: Path, broll_unaccepted: bool) -> tuple[str, list[str]]:
    reasons: list[str] = []
    tts = project.providers.tts.name
    if tts in DRAFT_ONLY_TTS or tts not in project.release.allowed_voices:
        reasons.append(f"voice provider '{tts}' is draft-only for this project")
    if not takes_complete:
        reasons.append("not every segment has an accepted take for the current text")
    rig = yaml.safe_load((rig_dir / "rig.yaml").read_text())
    if project.release.require_approved_rig and not rig.get("approved", False):
        reasons.append(f"avatar rig '{rig_dir.name}' is not approved")
    if facts_draft_used:
        reasons.append("draft facts are used")
    if broll_unaccepted:
        reasons.append("unaccepted B-roll assets are used")
    return ("draft" if reasons else "release"), reasons
```

### 8.8 Outputs

- `build/compiled/plan.json` — `Plan.model_dump_json(indent=2)`; `plan_hash = sha256(canonical(plan without plan_hash))`.
- `build/compiled/claims_report.md` — one table per scene: fact id, display, kind, status, evidence type, checkpoint.

---

## 9. Hashing, cache, verification, pins (`sutramotion/engine/`)

### 9.1 `hashing.py` — Reference

```python
from __future__ import annotations
import hashlib, json, math
from pathlib import Path, PurePath
from typing import Any
from pydantic import BaseModel

def _norm(o: Any) -> Any:
    if isinstance(o, BaseModel):
        return _norm(o.model_dump(mode="json", by_alias=True))
    if isinstance(o, dict):
        return {str(k): _norm(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_norm(v) for v in o]
    if isinstance(o, float):
        if math.isnan(o) or math.isinf(o):
            raise ValueError("NaN/inf not hashable")
        return round(o, 6)
    if isinstance(o, PurePath):
        return o.as_posix()
    return o

def canonical(obj: Any) -> str:
    return json.dumps(_norm(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=False)

def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()

def node_key(node: str, version: int, inputs: dict[str, Any], upstream: list[str]) -> str:
    return sha256_text(canonical({"node": node, "v": version, "in": inputs, "up": sorted(upstream)}))

def file_sha256(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()

def source_sha256(py_file: Path) -> str:
    """Hash of a template's source file, so editing a template invalidates its scenes."""
    return file_sha256(py_file)
```

### 9.2 `cache.py` — Reference

```python
from __future__ import annotations
import json, os, shutil, time, uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from .hashing import file_sha256

@dataclass(frozen=True)
class Entry:
    node: str
    key: str
    dir: Path
    meta: dict[str, Any]

class Cache:
    def __init__(self, root: Path) -> None:
        self.root = root
        (root / "tmp").mkdir(parents=True, exist_ok=True)

    def dir_for(self, node: str, key: str) -> Path:
        return self.root / node / key[:2] / key

    def get(self, node: str, key: str) -> Entry | None:
        d = self.dir_for(node, key)
        meta = d / "meta.json"
        if not meta.exists():
            return None
        return Entry(node, key, d, json.loads(meta.read_text()))

    def begin(self) -> Path:
        tmp = self.root / "tmp" / uuid.uuid4().hex
        tmp.mkdir(parents=True)
        return tmp

    def commit(self, node: str, key: str, tmp: Path, meta: dict[str, Any]) -> Entry:
        outputs = {}
        for p in sorted(tmp.iterdir()):
            if p.name == "meta.json":
                continue
            outputs[p.name] = {"bytes": p.stat().st_size, "sha256": file_sha256(p), "mtime_ns": p.stat().st_mtime_ns}
        meta = {**meta, "node": node, "key": key, "outputs": outputs, "committed_at": time.time()}
        (tmp / "meta.json").write_text(json.dumps(meta, indent=2, sort_keys=True))   # written LAST
        final = self.dir_for(node, key)
        final.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.rename(tmp, final)          # atomic on the same filesystem
        except OSError:
            if (final / "meta.json").exists():   # another run committed the same key first
                shutil.rmtree(tmp, ignore_errors=True)
            else:
                raise
        return self.get(node, key)  # type: ignore[return-value]

    def abort(self, tmp: Path) -> None:
        shutil.rmtree(tmp, ignore_errors=True)
```

### 9.3 `verify.py` — Reference

```python
from __future__ import annotations
from typing import Literal
from .cache import Entry
from .hashing import file_sha256
from sutramotion.media import probe

Level = Literal["quick", "full"]
FULL_NODES = {"scene_audio", "composite", "final", "master_audio", "thumbnail"}

def verify(entry: Entry) -> tuple[bool, str]:
    level: Level = "full" if entry.node in FULL_NODES else "quick"
    for name, info in entry.meta["outputs"].items():
        p = entry.dir / name
        if not p.exists():
            return False, f"missing {name}"
        st = p.stat()
        if st.st_size != info["bytes"]:
            return False, f"size changed {name}"
        if level == "quick":
            if st.st_mtime_ns != info["mtime_ns"]:
                return False, f"mtime changed {name}"
            continue
        if file_sha256(p) != info["sha256"]:
            return False, f"hash mismatch {name}"
    probe_spec = entry.meta.get("probe")
    if level == "full" and probe_spec:
        if "frames" in probe_spec and probe.video_frames(entry.dir / probe_spec["file"]) != probe_spec["frames"]:
            return False, "frame count mismatch"
        if "samples" in probe_spec and probe.wav_samples(entry.dir / probe_spec["file"]) != probe_spec["samples"]:
            return False, "sample count mismatch"
    return True, "ok"
```

A node whose entry fails verification is treated as missing; its directory is moved to `cache/quarantine/` (not deleted) and
the event `node.reverified_failed` is emitted.

### 9.4 `pins.py` — Reference rules

`pinned_keys(project)` returns the union of:

1. Keys of `tts` nodes for every accepted take in `takes.yaml` (all projects).
2. For every bundle in state `approved` or `published`: the bundle's `final` key and the full upstream closure recorded in
   that build's manifest (`manifest.private.nodes`).
3. For each project and format, the node keys of the last 3 manifests by time.

`gc(dry_run)` walks `cache/<node>/*/*`, sums bytes of unpinned entries, and deletes them only when `dry_run=False`.
`cache/tmp/*` older than 24 h and `cache/quarantine/*` older than 7 days are also removed.

---

## 10. DAG and executor (`sutramotion/engine/dag.py`, `executor.py`)

### 10.1 Node definition — Reference

```python
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Callable, Literal
from pathlib import Path

Lane = Literal["light", "cpu_heavy", "gpu:tts", "gpu:align", "gpu:drafter", "gpu:critic", "gpu:broll"]

@dataclass
class Node:
    name: str                     # node type, e.g. "tts"
    id: str                       # unique within a build, e.g. "tts:architecture_01/s1"
    version: int                  # bump when behaviour changes
    inputs: dict[str, Any]        # JSON-able, hashed
    deps: list[str]               # node ids
    lane: Lane
    run: Callable[["RunCtx"], dict[str, Any]]   # writes into ctx.out_dir, returns meta extras
    key: str = ""                 # filled by build_graph after deps are keyed
    format: str | None = None

@dataclass
class RunCtx:
    node: Node
    out_dir: Path                 # temp dir to write outputs
    dep_dirs: dict[str, Path]     # dep node id -> committed dir
    project_dir: Path
    emit: Callable[[str, dict[str, Any]], None]     # progress events
    gpu_env: dict[str, str] = field(default_factory=dict)
    gpu_grant: Any = None                           # Grant from the GPU scheduler (None for CPU lanes)
```

### 10.2 Graph construction — Reference outline

```python
def build_graph(plan: Plan, project: Project, formats_cfg, brand) -> dict[str, Node]:
    g: dict[str, Node] = {}
    def add(n: Node) -> None:
        assert n.id not in g, n.id
        g[n.id] = n
    voiced = {sid for fmt in plan.formats for sid in plan.order[fmt]}        # scenes actually used
    for sc in (s for s in plan.scenes if s.id in voiced):
        seg_ids = []
        for seg in sc.segments:
            take = takes.accepted_or_next(project, sc.id, seg)           # see services/takes.py
            add(Node("tts", f"tts:{sc.id}/{seg.id}", 3,
                     {"spoken": seg.spoken_text, "provider": plan.providers["tts"], "take": take,
                      "voice_sha": voice_ref_sha(project)}, [], lane_for_tts(project), nodes_tts.run))
            add(Node("audio_norm", f"norm:{sc.id}/{seg.id}", 1, {}, [f"tts:{sc.id}/{seg.id}"], "light", nodes_audio.run_norm))
            seg_ids.append(f"norm:{sc.id}/{seg.id}")
        add(Node("scene_audio", f"saudio:{sc.id}", 2,
                 {"segments": [s.model_dump() for s in sc.segments], "head": sc.head_frames, "tail": sc.tail_frames},
                 seg_ids, "light", nodes_audio.run_scene))
        add(Node("align", f"align:{sc.id}", 1, {"provider": plan.providers["align"],
                 "texts": [s.display_text for s in sc.segments]}, [f"saudio:{sc.id}"], lane_for_align(project), nodes_align.run))
        add(Node("visemes", f"vis:{sc.id}", 1, {"provider": plan.providers["lipsync"], "override": override_sha(project, sc.id)},
                 [f"saudio:{sc.id}"], "light", nodes_visemes.run))
        for fmt in plan.formats:
            if sc.id not in plan.order[fmt]:
                continue
            add(Node("manim", f"manim:{fmt}:{sc.id}", 2,
                     {"template": sc.template, "template_src": template_sha(sc.template), "params": sc.params,
                      "format": formats_cfg[fmt].model_dump(), "brand": brand_sha(), "draft": plan.build_class == "draft"},
                     [f"saudio:{sc.id}"], "cpu_heavy", nodes_manim.run, format=fmt))
            deps = [f"manim:{fmt}:{sc.id}", f"align:{sc.id}"]
            if sc.avatar_mode != "off":
                add(Node("avatar", f"avatar:{fmt}:{sc.id}", 1,
                         {"rig": rig_sha(project), "mode": sc.avatar_mode, "expr": sc.avatar_expression,
                          "format": fmt}, [f"vis:{sc.id}", f"saudio:{sc.id}"], "cpu_heavy", nodes_avatar.run, format=fmt))
                deps.append(f"avatar:{fmt}:{sc.id}")
            add(Node("composite", f"comp:{fmt}:{sc.id}", 2,
                     {"format": fmt, "captions": formats_cfg[fmt].captions.model_dump(), "draft": plan.build_class == "draft"},
                     deps, "cpu_heavy", nodes_composite.run, format=fmt))
    for fmt in plan.formats:
        scene_ids = plan.order[fmt]
        add(Node("captions", f"captions:{fmt}", 1, {}, [f"align:{s}" for s in scene_ids] + [f"saudio:{s}" for s in scene_ids],
                 "light", nodes_captions.run, format=fmt))
        add(Node("master_audio", f"master:{fmt}", 1, {"lufs": project.loudness.lufs, "tp": project.loudness.true_peak_dbtp},
                 [f"saudio:{s}" for s in scene_ids], "light", nodes_master.run, format=fmt))
        add(Node("final", f"final:{fmt}", 1, {"title": project.title}, [f"comp:{fmt}:{s}" for s in scene_ids] + [f"master:{fmt}"],
                 "light", nodes_final.run, format=fmt))
        add(Node("thumbnail", f"thumb:{fmt}", 1, {"spec": thumb_spec(plan, fmt)}, [f"comp:{fmt}:{thumb_scene(plan, fmt)}"],
                 "light", nodes_thumbnail.run, format=fmt))
        add(Node("qc", f"qc:{fmt}", 1, {"format": fmt}, [f"final:{fmt}", f"captions:{fmt}", f"thumb:{fmt}"],
                 "light", nodes_qc.run, format=fmt))
        add(Node("manifest", f"manifest:{fmt}", 1, {"plan_hash": plan.plan_hash}, [f"qc:{fmt}"], "light", nodes_manifest.run, format=fmt))
    assign_keys(g)        # topological; key = node_key(name, version, inputs, [g[d].key for d in deps])
    return g
```

Hook variants: for each extra hook in `plan.hook_variants[1:]`, add only `final`, `qc`, `manifest`, `thumbnail` and the hook scene
nodes for format `reel` with ids suffixed `@<hook_id>`; every other scene node is shared and therefore cached.

### 10.3 Executor — Reference

```python
from __future__ import annotations
import threading
from concurrent.futures import ThreadPoolExecutor, Future, FIRST_COMPLETED, wait

class Executor:
    """Threads orchestrate; heavy work happens in subprocesses started by nodes, so the GIL is not a bottleneck."""
    def __init__(self, graph, cache, journal, gpu, cpu_heavy_cap: int, events):
        self.g, self.cache, self.journal, self.gpu, self.events = graph, cache, journal, gpu, events
        self.sem = {"light": threading.Semaphore(8), "cpu_heavy": threading.Semaphore(cpu_heavy_cap)}
        self.cancelled = threading.Event()

    def run(self) -> dict[str, str]:
        state = {nid: "pending" for nid in self.g}
        dirs: dict[str, object] = {}
        with ThreadPoolExecutor(max_workers=16) as pool:
            running: dict[Future, str] = {}
            while True:
                if self.cancelled.is_set():
                    for f in running: f.cancel()
                    break
                for nid, st in state.items():
                    if st != "pending": continue
                    n = self.g[nid]
                    if any(state[d] == "failed" for d in n.deps):
                        state[nid] = "skipped"; self.events("node.skipped", {"id": nid}); continue
                    if all(state[d] == "done" for d in n.deps):
                        hit = self.cache.get(n.name, n.key)
                        if hit and verify(hit)[0]:
                            state[nid] = "done"; dirs[nid] = hit.dir
                            self.events("node.cached", {"id": nid}); continue
                        state[nid] = "running"
                        running[pool.submit(self._run_one, n, {d: dirs[d] for d in n.deps})] = nid
                if not running:
                    break
                done, _ = wait(list(running), return_when=FIRST_COMPLETED)
                for f in done:
                    nid = running.pop(f)
                    try:
                        dirs[nid] = f.result(); state[nid] = "done"
                    except Exception as e:   # noqa: BLE001
                        state[nid] = "failed"; self.events("node.failed", {"id": nid, "error": str(e)[-2000:]})
        return state

    def _run_one(self, n, dep_dirs):
        lane = n.lane
        if lane.startswith("gpu:"):
            acquire = self.gpu.lease(lane.split(":", 1)[1], job_node=n.id)   # yields a Grant (dual_gpu_connection.md §9.2)
        else:
            acquire = _sem_ctx(self.sem[lane])                               # yields None
        with acquire as grant:
            tmp = self.cache.begin()
            self.events("node.started", {"id": n.id, "lane": lane, "gpu_uuid": getattr(grant, "uuid", None)})
            try:
                extra = n.run(RunCtx(n, tmp, dep_dirs, project_dir=self.project_dir,
                                     emit=lambda k, d: self.events(k, {"id": n.id, **d}),
                                     gpu_env=getattr(grant, "env", {}), gpu_grant=grant))
                meta = {"node_version": n.version, "inputs": n.inputs, "lane": lane,
                        "gpu_uuid": getattr(grant, "uuid", None), **(extra or {})}
                entry = self.cache.commit(n.name, n.key, tmp, meta)
            except Exception:
                self.cache.abort(tmp); raise
        self.journal.write(n.id, "finished", key=n.key)
        self.events("node.finished", {"id": n.id})
        return entry.dir
```

```python
from contextlib import contextmanager

@contextmanager
def _sem_ctx(sem):
    with sem:
        yield None
```

A GPU role that is skipped raises `RoleSkipped`; the executor marks that node `skipped` (not `failed`) and continues, because
skipped roles (`drafter`, `critic`, `broll`) are never required for export.

**Retries:** `_run_one` is wrapped to retry once for nodes named `manim`, `avatar`, `composite`, `tts` (worker restart).
**Cancellation:** the worker polls the job row every second; when `cancel_requested=1`, it sets `cancelled`, asks the GPU
scheduler to stop leased workers, and running subprocesses receive SIGTERM then SIGKILL after 10 s.

---

## 11. Timing, audio assembly and word alignment

### 11.1 Scene audio — Reference (`sutramotion/nodes/audio.py`)

```python
from __future__ import annotations
import numpy as np, soundfile as sf
from sutramotion.models.cuemap import CueMap, CueSpan, SegmentTiming, SAMPLES_PER_FRAME

def frames_for(samples: int) -> int:
    return -(-samples // SAMPLES_PER_FRAME)          # ceil division, integers only

def assemble_scene(scene_id: str, segs: list[tuple[str, str, np.ndarray, int]],
                   head: int, tail: int) -> tuple[np.ndarray, CueMap]:
    """segs = [(segment_id, cue, mono float32 samples @48k, gap_frames_after)]."""
    starts, frames, cursor = [], [], head
    for i, (_, _, x, gap) in enumerate(segs):
        f = frames_for(len(x))
        starts.append(cursor); frames.append(f)
        cursor += f + (gap if i < len(segs) - 1 else 0)
    total = cursor + tail
    buf = np.zeros(total * SAMPLES_PER_FRAME, dtype=np.float32)
    timings, cues = [], {}
    for (sid, cue, x, _), s, f in zip(segs, starts, frames):
        a = s * SAMPLES_PER_FRAME
        buf[a:a + len(x)] = x
        timings.append(SegmentTiming(id=sid, cue=cue, start=s, frames=f, samples=len(x)))
        cues[cue] = CueSpan(start=s, end=s + f)
    assert len(buf) == total * SAMPLES_PER_FRAME
    return buf, CueMap(scene_id=scene_id, total_frames=total, cues=cues, segments=timings)

def write_wav(path, x: np.ndarray) -> None:
    sf.write(path, x, 48_000, subtype="FLOAT")
```

### 11.2 Segment normalisation — Reference (`nodes/audio.py:run_norm`)

1. `media.ffmpeg.resample(in_wav, out_wav)` →
   `ffmpeg -y -i in.wav -af aresample=resampler=soxr -ar 48000 -ac 1 -c:a pcm_f32le out.wav`
2. Trim silence in NumPy: threshold = 10^(−45/20) ≈ 0.00562; find first/last sample with |x| > threshold; keep 40 ms
   (1,920 samples) margin each side; if nothing exceeds the threshold → raise `EmptySpeech`.
3. Warnings: peak > 10^(−0.1/20) → `W_CLIP`; fraction of 20 ms windows with RMS < threshold > 0.4 → `W_SILENCE`.
4. meta: `{"probe": {"file": "out.wav", "samples": n}}`.

### 11.3 Word alignment — Reference

`providers/align/whisperx_worker.py` (runs in `.venv-align`, pinned to the `align` GPU role or CPU):

```python
# Sketch of the worker body; protocol identical to TTS workers (JSON lines).
import whisperx, json, sys
model_a, meta = None, None
for line in sys.stdin:
    req = json.loads(line)
    if req["op"] == "load":
        model_a, meta = whisperx.load_align_model(language_code="en", device=req["device"])
        print(json.dumps({"op": "ready"}), flush=True)
    elif req["op"] == "align":
        audio = whisperx.load_audio(req["wav"])
        segments = [{"start": s["start_s"], "end": s["end_s"], "text": s["text"]} for s in req["segments"]]
        out = whisperx.align(segments, model_a, meta, audio, req["device"], return_char_alignments=False)
        words = [{"word": w["word"], "start": w.get("start"), "end": w.get("end")} for seg in out["segments"] for w in seg["words"]]
        print(json.dumps({"op": "done", "words": words}), flush=True)
```

The `align` node sends one segment per narration segment, with `start_s = timing.start/30`, `end_s = (timing.start+timing.frames)/30`,
and text = the segment's **spoken** text. It then maps aligned words back to **display** words by position (same word
count after splitting on whitespace; if counts differ, because the lexicon changed word counts, use proportional fallback
for that segment). Snap: `start = round(t_start*30)`, `end = max(start+1, round(t_end*30))`; clamp into the segment span;
enforce monotonic order.

Proportional fallback (`providers/align/proportional.py`):

```python
def proportional(display_text: str, start: int, frames: int, segment_id: str) -> list[Word]:
    words = display_text.split()
    weights = [max(1, len(w.strip(".,!?;:"))) for w in words]
    total, out, cursor = sum(weights), [], start
    for i, (w, wt) in enumerate(zip(words, weights)):
        n = frames - (cursor - start) if i == len(words) - 1 else max(1, round(frames * wt / total))
        out.append(Word(text=w, segment_id=segment_id, start=cursor, end=cursor + n))
        cursor += n
    return out
```

---

## 12. Captions

### 12.1 SRT (all formats) — Reference

```python
def ts(frame: int) -> str:
    ms = round(frame * 1000 / 30)
    h, ms = divmod(ms, 3_600_000); m, ms = divmod(ms, 60_000); s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

def wrap_lines(text: str, max_chars: int = 42, max_lines: int = 2) -> list[list[str]]:
    """Return blocks; each block is up to max_lines lines of up to max_chars."""
    words, blocks, lines, line = text.split(), [], [], ""
    for w in words:
        cand = (line + " " + w).strip()
        if len(cand) <= max_chars:
            line = cand
            continue
        lines.append(line); line = w
        if len(lines) == max_lines:
            blocks.append(lines); lines = []
    if line: lines.append(line)
    if lines: blocks.append(lines)
    return blocks
```

Block timing within a segment: split the segment's frames across its blocks in proportion to character count; minimum
30 frames (1 s) per block unless the segment is shorter; at least 2 frames between blocks; scene offsets accumulate from
the scene order of the format.

### 12.2 ASS animated captions (Reels) — Reference (`sutramotion/nodes/ass.py`)

ASS colours are `&HAABBGGRR` (alpha first, then blue, green, red). Convert `#F58A07` → `&H00078AF5`.

```python
from __future__ import annotations
from collections.abc import Iterator, Sequence
from typing import TypeVar
from sutramotion.models.cuemap import Word

T = TypeVar("T")

def chunk(xs: Sequence[T], n: int) -> Iterator[Sequence[T]]:
    for i in range(0, len(xs), n):
        yield xs[i:i + n]

def ass_color(hex_rgb: str, alpha: float = 0.0) -> str:
    r, g, b = int(hex_rgb[1:3], 16), int(hex_rgb[3:5], 16), int(hex_rgb[5:7], 16)
    a = round(alpha * 255)
    return f"&H{a:02X}{b:02X}{g:02X}{r:02X}"

def ass_time(frame: int) -> str:
    cs = round(frame * 100 / 30)                       # centiseconds
    h, cs = divmod(cs, 360_000); m, cs = divmod(cs, 6_000); s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Pop,{font},{size},{text},{text},{box},{box},-1,0,0,0,100,100,0,0,3,14,0,2,{ml},{mr},{mv},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

def build_ass(lines: list[list[Word]], style: dict, w: int, h: int, band: tuple[int, int], brand: dict) -> str:
    """lines: groups of up to max_words_per_line words; consecutive pairs form a 2-line caption."""
    text_c = ass_color(brand["white"]); box_c = ass_color(brand[style["box_color"]], 1 - style["box_opacity"])
    act_c = ass_color(brand[style["active_color"]])
    margin_v = h - band[1] + 24                        # bottom margin so text sits inside the caption band
    out = [HEADER.format(w=w, h=h, font=style["font"], size=style["size_px"], text=text_c, box=box_c,
                         ml=80, mr=80, mv=margin_v)]
    pop = style["pop_frames"]; scale = round(style["pop_scale"] * 100)
    for group in chunk(lines, style["max_lines"]):          # one on-screen caption = up to 2 lines
        words = [wd for line in group for wd in line]
        for i, active in enumerate(words):
            end = words[i + 1].start if i + 1 < len(words) else active.end
            parts, k = [], 0
            for li, line in enumerate(group):
                toks = []
                for wd in line:
                    if wd is active:
                        dur = round(pop * 1000 / 30)
                        toks.append(rf"{{\c{act_c}\fscx{scale}\fscy{scale}\t(0,{dur},\fscx100\fscy100)}}{esc(wd.text)}{{\c{text_c}}}")
                    else:
                        toks.append(esc(wd.text))
                parts.append(" ".join(toks))
            text = ASS_NEWLINE.join(parts)          # no backslashes inside f-string braces (Python 3.11)
            out.append(f"Dialogue: 0,{ass_time(active.start)},{ass_time(end)},Pop,,0,0,0,,{text}")
    return out[0] + "\n".join(out[1:]) + "\n"

ASS_NEWLINE = r"\N"

def esc(t: str) -> str:
    return t.replace("\\", "\\\\").replace("{", "(").replace("}", ")")
```

Before calling `build_ass`, split the scene's words into lines of at most `max_words_per_line`, breaking early after `.`,
`?`, `!`, `,` and never across segments.

Burn-in happens in the `composite` node per scene, using a per-scene ASS file whose times start at 0 for that scene:
`-vf "...,ass=scene.ass:fontsdir=assets/fonts"`.

---

## 13. Media wrapper (`sutramotion/media/ffmpeg.py`, `probe.py`) — Reference

```python
from __future__ import annotations
import json, subprocess
from pathlib import Path

class MediaError(RuntimeError): ...

def run(args: list[str], *, stdin: bytes | None = None, threads: int | None = None) -> None:
    """args must end with the output path. `threads` limits encoder threads (used while training runs)."""
    cmd = ["ffmpeg", "-hide_banner", "-y"] + (["-nostdin"] if stdin is None else []) + list(args)
    if threads:
        cmd[-1:-1] = ["-threads", str(threads)]        # output option: insert just before the output path
    p = subprocess.run(cmd, input=stdin, capture_output=True)
    if p.returncode != 0:
        raise MediaError(f"ffmpeg failed ({p.returncode}): {' '.join(cmd)}\n{p.stderr.decode(errors='replace')[-4000:]}")

def resample(src: Path, dst: Path) -> None:
    run(["-i", str(src), "-af", "aresample=resampler=soxr", "-ar", "48000", "-ac", "1", "-c:a", "pcm_f32le", str(dst)])

ENC = ["-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", "30", "-g", "30",
       "-x264-params", "keyint=30:min-keyint=30:scenecut=0", "-bf", "2"]

def composite(manim_mp4: Path, out: Path, *, avatar: Path | None, overlay_xy: tuple[str, str] | None,
              ass: Path | None, watermark: Path | None, wm_xy: tuple[int, int] | None, draft: bool,
              crf: int = 14, preset: str = "medium", fontsdir: Path | None = None) -> None:
    inputs = ["-i", str(manim_mp4)]
    chain, label, idx = [], "[0:v]", 1
    if avatar:
        inputs += ["-i", str(avatar)]
        chain.append(f"{label}[{idx}:v]overlay=x={overlay_xy[0]}:y={overlay_xy[1]}:format=auto[v{idx}]"); label = f"[v{idx}]"; idx += 1
    if watermark:
        inputs += ["-i", str(watermark)]
        chain.append(f"{label}[{idx}:v]overlay=x={wm_xy[0]}:y={wm_xy[1]}[v{idx}]"); label = f"[v{idx}]"; idx += 1
    post = []
    if ass:
        post.append(f"ass={ass.as_posix()}" + (f":fontsdir={fontsdir.as_posix()}" if fontsdir else ""))
    if draft:
        post.append("drawtext=text='DRAFT':x=w-tw-40:y=h-th-40:fontsize=48:fontcolor=white@0.5")
    if post:
        chain.append(f"{label}{','.join(post)}[vout]"); label = "[vout]"
    fc = ";".join(chain) if chain else "[0:v]null[vout]"
    if not chain: label = "[vout]"
    run([*inputs, "-filter_complex", fc, "-map", label, "-an", *ENC, "-crf", str(crf), "-preset", preset, str(out)])

def concat_copy(parts: list[Path], out: Path, listfile: Path) -> None:
    listfile.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts))
    run(["-f", "concat", "-safe", "0", "-i", str(listfile), "-c", "copy", str(out)])

def loudnorm_two_pass(src: Path, dst: Path, lufs: float, tp: float) -> dict:
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", str(src), "-af",
                        f"loudnorm=I={lufs}:TP={tp}:LRA=11:print_format=json", "-f", "null", "-"],
                       capture_output=True, text=True)
    meas = json.loads(p.stderr[p.stderr.rindex("{"):])
    run(["-i", str(src), "-af",
         f"loudnorm=I={lufs}:TP={tp}:LRA=11:measured_I={meas['input_i']}:measured_TP={meas['input_tp']}:"
         f"measured_LRA={meas['input_lra']}:measured_thresh={meas['input_thresh']}:offset={meas['target_offset']}:linear=true",
         "-ar", "48000", "-c:a", "pcm_f32le", str(dst)])
    return meas

def mux(video: Path, audio: Path, out: Path, title: str) -> None:
    run(["-i", str(video), "-i", str(audio), "-map", "0:v", "-map", "1:a", "-c:v", "copy",
         "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-map_metadata", "-1", "-metadata", f"title={title}",
         "-movflags", "+faststart", str(out)])
```

Note: `loudnorm` resamples internally to 192 kHz; the explicit `-ar 48000` restores the project rate. After
`loudnorm_two_pass`, pad or trim the result to exactly `total_frames × 1600` samples in NumPy before muxing.

`probe.py`:

```python
def video_frames(path: Path) -> int:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets",
                          "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout.strip()
    return int(out)

def wav_samples(path: Path) -> int:
    import soundfile as sf
    return sf.info(str(path)).frames

def streams(path: Path) -> list[dict]:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)["streams"]
```

---

## 14. Manim rendering (`sutramotion/render/`)

### 14.1 Layout — Reference (`layout.py`)

```python
from __future__ import annotations
from dataclasses import dataclass

@dataclass(frozen=True)
class Box:            # in pixels, origin top-left
    x0: int; y0: int; x1: int; y1: int

@dataclass(frozen=True)
class Layout:
    fmt: str                      # "youtube" | "reel"
    width: int; height: int
    safe: Box
    content: Box                  # where template content must stay
    caption_band: Box | None
    avatar_zone: Box | None
    portrait: bool

    @property
    def unit_per_px(self) -> float:          # Manim frame height fixed at 8 units
        return 8.0 / self.height

    def to_units(self, x: float, y: float) -> tuple[float, float]:
        u = self.unit_per_px
        return (x - self.width / 2) * u, (self.height / 2 - y) * u

def make_layout(fmt: str, cfg, avatar_mode: str) -> Layout:
    W, H = cfg.width, cfg.height
    s = cfg.safe
    safe = Box(s.left, s.top, W - s.right, H - s.bottom)
    if fmt == "reel":
        content = Box(80, cfg.content_band[0], W - 80, cfg.content_band[1])
        band = Box(80, cfg.caption_band[0], W - 80, cfg.caption_band[1])
        av = Box(0, cfg.avatar_band[0], W, cfg.avatar_band[1]) if avatar_mode != "off" else None
        return Layout(fmt, W, H, safe, content, band, av, True)
    av = None
    content = safe
    if avatar_mode == "corner":
        zw, zh = cfg.avatar.corner.zone
        av = Box(W - zw, H - zh, W, H)
        content = Box(safe.x0, safe.y0, W - zw - 24, safe.y1)
    return Layout(fmt, W, H, safe, content, None, av, False)
```

### 14.2 `CueScene` — Reference (`cue_scene.py`)

```python
from __future__ import annotations
from manim import Scene, Text, VMobject
from sutramotion.models.cuemap import CueMap

FPS = 30

class CueScene(Scene):
    cm: CueMap
    layout: "Layout"
    frame_no: int = 0

    def configure(self, cm: CueMap, layout) -> None:
        self.cm, self.layout, self.frame_no = cm, layout, 0

    def play_frames(self, n: int, *anims, **kw) -> None:
        if n <= 0 or not anims:
            return
        self.play(*anims, run_time=n / FPS, **kw)
        self.frame_no += n

    def wait_frames(self, n: int) -> None:
        if n > 0:
            self.wait(n / FPS)
            self.frame_no += n

    def at(self, cue: str) -> None:
        self.wait_frames(self.cm.cues[cue].start - self.frame_no)

    def during(self, cue: str, *anims, share: float = 0.6, **kw) -> None:
        self.at(cue)
        span = self.cm.cues[cue]
        n = max(1, round((span.end - span.start) * share))
        self.play_frames(n, *anims, **kw)

    def hold_to_end(self) -> None:
        self.wait_frames(self.cm.total_frames - self.frame_no)

    def assert_bounds(self, min_px: int = 28) -> None:
        c = self.layout.content
        x0, y0 = self.layout.to_units(c.x0, c.y1)     # bottom-left in units
        x1, y1 = self.layout.to_units(c.x1, c.y0)     # top-right in units
        min_units = min_px * self.layout.unit_per_px
        for m in self.mobjects_iter():
            if isinstance(m, Text):
                bl, tr = m.get_corner([-1, -1, 0]), m.get_corner([1, 1, 0])
                if bl[0] < x0 - 1e-3 or bl[1] < y0 - 1e-3 or tr[0] > x1 + 1e-3 or tr[1] > y1 + 1e-3:
                    raise AssertionError(f"label outside content box: '{m.text}'")
                if m.height < min_units * 0.7:        # cap height ≈ 0.7 × font px
                    raise AssertionError(f"label too small: '{m.text}'")

    def mobjects_iter(self):
        stack = list(self.mobjects)
        while stack:
            m = stack.pop()
            yield m
            stack.extend(m.submobjects)
```

### 14.3 Render entry — Reference (`manim_entry.py`)

```python
from __future__ import annotations
import json, sys
from pathlib import Path
from manim import tempconfig
from sutramotion.render.templates import REGISTRY
from sutramotion.render.layout import make_layout
from sutramotion.render.cue_scene import CueScene
from sutramotion.render.style import load_style
from sutramotion.models.cuemap import CueMap

def main(job_path: str) -> None:
    job = json.loads(Path(job_path).read_text())
    cm = CueMap.model_validate(job["cuemap"])
    fmt_cfg = load_format(job["format_name"], job["format"])
    layout = make_layout(job["format_name"], fmt_cfg, job["avatar_mode"])
    tpl_cls = REGISTRY[job["template"]]
    params = tpl_cls.Params.model_validate(job["params"])
    style = load_style(job["brand"])
    W, H = layout.width, layout.height
    cfg = {"frame_rate": 30, "pixel_width": W, "pixel_height": H, "frame_height": 8.0, "frame_width": 8.0 * W / H,
           "background_color": style.bg, "disable_caching": True, "media_dir": job["tmp_media"],
           "output_file": "scene", "format": "mp4", "write_to_movie": True, "verbosity": "WARNING"}

    class Render(CueScene):
        def construct(self) -> None:
            self.configure(cm, layout)
            tpl_cls().build(self, params, layout, style)
            self.assert_bounds()
            self.hold_to_end()

    with tempconfig(cfg):
        Render().render()

if __name__ == "__main__":
    main(sys.argv[1])
```

The node locates the output MP4 under `media_dir`, copies it to `out/manim.mp4`, probes frames, and fixes ±1 frame with
`ffmpeg -vf tpad=stop_mode=clone:stop=1` (pad) or `-frames:v N` (trim). A difference > 1 raises.

### 14.4 Template base and a full example — Reference

```python
# sutramotion/render/templates/base.py
from __future__ import annotations
from abc import ABC, abstractmethod
from typing import ClassVar
from pydantic import BaseModel

class Template(ABC):
    name: ClassVar[str]
    version: ClassVar[int] = 1
    Params: ClassVar[type[BaseModel]]
    cues: ClassVar[tuple[str, ...]]
    avatar_modes: ClassVar[set[str]] = {"off", "corner"}
    max_label_chars: ClassVar[int] = 40

    @abstractmethod
    def labels(self, p: BaseModel) -> list[str]: ...

    @abstractmethod
    def build(self, scene, p: BaseModel, layout, style) -> None: ...
```

```python
# sutramotion/render/templates/transformer_stack.py
from __future__ import annotations
from typing import Literal
from pydantic import BaseModel, ConfigDict, model_validator
from manim import VGroup, RoundedRectangle, Text, FadeIn, LaggedStart, Indicate, UP, DOWN, RIGHT, LEFT
from .base import Template

class Params(BaseModel):
    model_config = ConfigDict(extra="forbid")
    total_layers: int
    local_layers: int
    global_layers: int
    pattern: list[Literal["L", "G"]] | None = None

    @model_validator(mode="after")
    def counts(self) -> "Params":
        if self.local_layers + self.global_layers != self.total_layers:
            raise ValueError("local_layers + global_layers must equal total_layers")
        if self.pattern is not None:
            if len(self.pattern) != self.total_layers:
                raise ValueError("pattern length must equal total_layers")
            if self.pattern.count("G") != self.global_layers:
                raise ValueError("pattern G count must equal global_layers")
        return self

class TransformerStack(Template):
    name = "TransformerStack"
    version = 1
    Params = Params
    cues = ("reveal_stack", "highlight_local", "highlight_global")
    avatar_modes = {"off", "corner"}

    def labels(self, p: Params) -> list[str]:
        return [f"{p.total_layers} layers", "Local attention", "Global attention"]

    def _pattern(self, p: Params) -> list[str]:
        if p.pattern:
            return list(p.pattern)
        # spread global layers evenly: every k-th layer is global
        k = p.total_layers / max(1, p.global_layers)
        g = {int(round((i + 1) * k)) - 1 for i in range(p.global_layers)}
        return ["G" if i in g else "L" for i in range(p.total_layers)]

    def build(self, scene, p: Params, layout, style) -> None:
        c = layout.content
        (cx0, cy0), (cx1, cy1) = layout.to_units(c.x0, c.y1), layout.to_units(c.x1, c.y0)
        w, h = cx1 - cx0, cy1 - cy0
        pat = self._pattern(p)
        n = len(pat)
        grouped = n > 32
        blocks = VGroup()
        if layout.portrait:
            bw, bh = w * 0.7, (h * 0.78) / n
        else:
            bw, bh = w * 0.42, (h * 0.80) / n
        for kind in pat:
            r = RoundedRectangle(width=bw, height=bh * 0.82, corner_radius=min(0.06, bh * 0.3),
                                 stroke_width=1.5, stroke_color=style.text_dim,
                                 fill_color=style.global_ if kind == "G" else style.local, fill_opacity=0.85)
            blocks.add(r)
        blocks.arrange(UP, buff=bh * 0.18)
        blocks.move_to(((cx0 + cx1) / 2 - (0 if layout.portrait else w * 0.18), (cy0 + cy1) / 2, 0))
        title = Text(f"{p.total_layers} layers", font=style.font_display, font_size=style.px(44), color=style.text)
        legend_l = Text("Local attention", font=style.font_body, font_size=style.px(32), color=style.local)
        legend_g = Text("Global attention", font=style.font_body, font_size=style.px(32), color=style.global_)
        legend = VGroup(legend_l, legend_g).arrange(DOWN, aligned_edge=LEFT, buff=0.25)
        if layout.portrait:
            title.next_to(blocks, UP, buff=0.3); legend.next_to(blocks, DOWN, buff=0.3)
        else:
            title.next_to(blocks, RIGHT, buff=0.8).align_to(blocks, UP); legend.next_to(title, DOWN, aligned_edge=LEFT, buff=0.5)
        scene.during("reveal_stack", LaggedStart(*[FadeIn(b, shift=UP * 0.1) for b in blocks], lag_ratio=0.04), FadeIn(title))
        locals_ = VGroup(*[b for b, k in zip(blocks, pat) if k == "L"])
        globals_ = VGroup(*[b for b, k in zip(blocks, pat) if k == "G"])
        scene.during("highlight_local", FadeIn(legend_l), Indicate(locals_, color=style.local, scale_factor=1.04))
        scene.during("highlight_global", FadeIn(legend_g), Indicate(globals_, color=style.global_, scale_factor=1.08))
```

`style.px(n)` converts a pixel font size at 1080-pixel short side into Manim `font_size` for the current frame
(`font_size = n * 48 / 54` is a good starting conversion at frame height 8; tune once and pin in `style.py`).

Every template is registered in `templates/__init__.py`:

```python
from .title_card import TitleCard
from .model_scale import ModelScale
from .tokenization import Tokenization
from .transformer_stack import TransformerStack
from .training_loop import TrainingLoop
from .roadmap import Roadmap
from .brand_sting import BrandSting
from .lower_third import LowerThird
from .end_card import EndCard
REGISTRY = {t.name: t for t in (TitleCard, ModelScale, Tokenization, TransformerStack, TrainingLoop, Roadmap,
                                BrandSting, LowerThird, EndCard)}
```

Brand templates have no cues except `sting`/`card` and are inserted by the planner, not by the storyboard: `BrandSting` at
the start of each format (length = `sting_seconds × 30` frames, audio = silence), `EndCard` at the end (120 frames).

---

## 15. Avatar (`sutramotion/avatar/`)

### 15.1 Amplitude visemes — Reference

```python
import numpy as np
from sutramotion.models.cuemap import CueMap, SAMPLES_PER_FRAME

def amplitude_visemes(x: np.ndarray, cm: CueMap) -> list[str]:
    n = cm.total_frames
    frames = x[: n * SAMPLES_PER_FRAME].reshape(n, SAMPLES_PER_FRAME)
    rms = np.sqrt((frames.astype(np.float64) ** 2).mean(axis=1))
    speech = np.zeros(n, dtype=bool)
    for s in cm.segments:
        speech[s.start:s.start + s.frames] = True
    voiced = rms[speech]
    lo, hi = (np.percentile(voiced, 30), np.percentile(voiced, 75)) if voiced.size else (1, 2)
    out, prev, held = [], "X", 0
    for i in range(n):
        if not speech[i] or rms[i] < lo * 0.8:
            want = "X"
        elif rms[i] < hi:
            want = "B"
        else:
            want = "D"
        if want != prev and held < 2:          # minimum hold of 2 frames
            want = prev
        held = held + 1 if want == prev else 1
        out.append(want); prev = want
    return out
```

Rhubarb provider: run `rhubarb -f json --extendedShapes GHX -d transcript.txt scene.wav -o out.json`, map each
`mouthCues[i] = {start, end, value}` to frames with `round(t*30)`, fill, then apply the same 2-frame minimum hold and
force `X` outside speech. Overrides from `visemes_override/<scene>.yaml` (`- {frames: [a, b], shape: "D"}`) are applied last.

### 15.2 Compositor — Reference outline

```python
from PIL import Image
import numpy as np, subprocess, math, random

class Rig:
    def __init__(self, rig_dir): ...           # load rig.yaml + PNGs; validate same canvas size and RGBA
    def state_image(self, eyes: str, brows: str, mouth: str) -> Image.Image: ...  # memoised composite of head-layer stack

def render_avatar(rig, visemes: list[str], cm, expr: str, mode: str, fmt_cfg, out_mkv, seed: str, words=None):
    W, H = rig.canvas
    scale = fmt_cfg.avatar[mode].scale
    ow, oh = int(W * scale) // 2 * 2, int(H * scale) // 2 * 2     # even dims for encoders
    rng = random.Random(seed)                     # seed = scene id → deterministic blinks
    blink: dict[int, str] = {}
    t = rng.randint(75, 165)                      # 2.5–5.5 s at 30 fps
    while t < cm.total_frames:
        blink.update({t: "half", t + 1: "closed", t + 2: "closed", t + 3: "half"})
        t += rng.randint(75, 165)
    env = speech_envelope(cm)                   # smoothed RMS 0..1 per frame (moving average 5 frames)
    p = subprocess.Popen(["ffmpeg", "-hide_banner", "-y", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{ow}x{oh}",
                          "-r", "30", "-i", "-", "-c:v", "ffv1", "-pix_fmt", "bgra", str(out_mkv)], stdin=subprocess.PIPE)
    for f in range(cm.total_frames):
        eyes = {"half": "half", "closed": "closed"}.get(blink.get(f, ""), "open")
        head = rig.state_image(eyes, rig.brows_for(expr), visemes[f])
        dy = -3.0 * env[f]
        angle = 0.5 * math.sin(2 * math.pi * f / (30 * 6))
        torso_sy = 1.0 + 0.006 * math.sin(2 * math.pi * f / (30 * 4))
        frame = rig.compose(head, head_dy=dy, head_angle=angle, torso_scale_y=torso_sy).resize((ow, oh), Image.LANCZOS)
        p.stdin.write(np.asarray(frame)[:, :, [2, 1, 0, 3]].tobytes())   # RGBA → BGRA
    p.stdin.close()
    if p.wait() != 0:
        raise RuntimeError("avatar encode failed")
```

(The direct `ffmpeg` call above is the one allowed exception outside `media/` because it streams frames; implement it as
`media.ffmpeg.open_rawvideo_writer(...)` and call that.)

### 15.3 Placeholder rig generator

`sutramotion init` draws a simple rig with Pillow at 1024×1024: torso (indigo-800 trapezoid), head (circle, `#E8C9A8`),
hair (indigo-900 arc), eyes open/half/closed (white ellipses with indigo pupils / lines), brows (3 arc variants), mouths
`A`–`H`,`X` (ellipse heights 0, 6, 14, 26, 36, 20, 10, 16, 0 px; `X` = closed line). `rig.yaml` has `approved: false`.

---

## 16. Release bundles and approvals (`sutramotion/engine/bundle.py`, `services/review.py`)

### 16.1 Bundle id — Reference

```python
from sutramotion.engine.hashing import sha256_text, file_sha256

ROLES = ("video", "captions", "cover", "manifest_public")

def bundle_id(files: dict[str, Path]) -> str:
    assert set(files) == set(ROLES), files.keys()
    lines = [f"{role}:{file_sha256(files[role])}" for role in ROLES]     # fixed role order
    return sha256_text("\n".join(lines))
```

### 16.2 State machine

```mermaid
stateDiagram-v2
  [*] --> candidate: build finished (class=release)
  candidate --> qc_passed: all blocking QC checks pass
  candidate --> superseded: any file changes
  qc_passed --> approved: reviewer played through + approves
  qc_passed --> superseded: any file changes
  approved --> published: publish
  approved --> superseded: any file changes (approval revoked)
  published --> [*]
```

Draft builds also produce bundles, in state `candidate`, with `build_class = "draft"`; they can never move past `qc_passed`.

### 16.3 Approval rules — Reference (`services/review.py`)

```python
def approve_bundle(db, user, bundle_id: str, played_through: bool) -> None:
    b = bundles.get(db, bundle_id)
    if b.build_class != "release":
        raise Forbidden("draft bundles cannot be approved")
    if b.state != "qc_passed":
        raise Conflict(f"bundle is {b.state}; must be qc_passed")
    if not played_through:
        raise Conflict("play the whole video before approving")      # front end sends true only after 'ended' fired without seeking past unseen ranges
    if user.role not in ("owner", "producer", "reviewer"):
        raise Forbidden()
    if not files_match(b):                     # re-hash files on disk; protects against edits after QC
        bundles.set_state(db, b.id, "superseded")
        raise Conflict("files changed since QC; bundle superseded")
    approvals.insert(db, kind="bundle", target_hash=b.id, format=b.format, reviewer_id=user.id, played_through=True)
    bundles.set_state(db, b.id, "approved")
    activity.log(db, user.id, "approved", f"bundle:{b.id}")
```

`played_through` (front end): track `timeupdate` coverage in 1-second buckets; set true when ≥ 98% of buckets were played
at normal rate (`playbackRate == 1`).

Scene approvals use `kind="scene"`, `target_hash = composite node key` for that scene and format.

---

## 17. Jobs, queue and worker (`sutramotion/jobs/`, `sutramotion/db/`)

### 17.1 Schema — Reference (`db/schema.sql`)

```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, email TEXT, role TEXT NOT NULL CHECK (role IN ('owner','producer','reviewer','viewer')),
  password_hash TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now')));

CREATE TABLE IF NOT EXISTS sessions (
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL DEFAULT (datetime('now')), expires_at TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, dir TEXT NOT NULL, idea_id INTEGER, created_at TEXT NOT NULL DEFAULT (datetime('now')));

CREATE TABLE IF NOT EXISTS ideas (
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, hook TEXT, formats TEXT NOT NULL DEFAULT '["youtube","reel"]', audience TEXT,
  notes TEXT, tags TEXT NOT NULL DEFAULT '[]', links TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'inbox' CHECK (status IN ('inbox','shortlisted','scripting','in_production','published','parked')),
  position REAL NOT NULL DEFAULT 0, owner_id INTEGER REFERENCES users(id), project_id TEXT REFERENCES projects(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')), updated_at TEXT NOT NULL DEFAULT (datetime('now')));

CREATE TABLE IF NOT EXISTS idea_links (a INTEGER REFERENCES ideas(id), b INTEGER REFERENCES ideas(id), PRIMARY KEY (a, b));
CREATE TABLE IF NOT EXISTS votes (idea_id INTEGER REFERENCES ideas(id) ON DELETE CASCADE, user_id INTEGER REFERENCES users(id), PRIMARY KEY (idea_id, user_id));

CREATE TABLE IF NOT EXISTS comments (
  id INTEGER PRIMARY KEY, target_type TEXT NOT NULL CHECK (target_type IN ('idea','scene','bundle')), target_id TEXT NOT NULL,
  format TEXT, frame INTEGER, region TEXT, body TEXT NOT NULL, author_id INTEGER NOT NULL REFERENCES users(id),
  parent_id INTEGER REFERENCES comments(id), resolved_at TEXT, created_at TEXT NOT NULL DEFAULT (datetime('now')));

CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), kind TEXT NOT NULL,   -- build | audio | draft | bench | bakeoff
  params TEXT NOT NULL DEFAULT '{}', state TEXT NOT NULL DEFAULT 'queued'
    CHECK (state IN ('queued','running','done','failed','cancelled','interrupted')),
  priority INTEGER NOT NULL DEFAULT 0, cancel_requested INTEGER NOT NULL DEFAULT 0, worker TEXT,
  created_by INTEGER REFERENCES users(id), created_at TEXT NOT NULL DEFAULT (datetime('now')), started_at TEXT, finished_at TEXT,
  error TEXT, build_class TEXT, estimate_seconds INTEGER);

CREATE TABLE IF NOT EXISTS job_nodes (
  job_id INTEGER REFERENCES jobs(id) ON DELETE CASCADE, node_id TEXT NOT NULL, node TEXT NOT NULL, key TEXT,
  state TEXT NOT NULL, progress REAL NOT NULL DEFAULT 0, lane TEXT, gpu_uuid TEXT, started_at TEXT, finished_at TEXT, error TEXT,
  PRIMARY KEY (job_id, node_id));

CREATE TABLE IF NOT EXISTS bundles (
  id TEXT PRIMARY KEY, project_id TEXT NOT NULL, format TEXT NOT NULL, build_class TEXT NOT NULL, state TEXT NOT NULL,
  files TEXT NOT NULL, qc_report_sha256 TEXT, job_id INTEGER, created_at TEXT NOT NULL DEFAULT (datetime('now')));

CREATE TABLE IF NOT EXISTS approvals (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('scene','bundle')), target_hash TEXT NOT NULL, format TEXT,
  reviewer_id INTEGER NOT NULL REFERENCES users(id), played_through INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now')), revoked_at TEXT);

CREATE TABLE IF NOT EXISTS activity (
  id INTEGER PRIMARY KEY, actor_id INTEGER, verb TEXT NOT NULL, object TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now')));

CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, project_id TEXT, job_id INTEGER, payload TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE INDEX IF NOT EXISTS events_by_id ON events(id);

CREATE TABLE IF NOT EXISTS gpu_status (
  uuid TEXT PRIMARY KEY, name TEXT, role TEXT, lease_holder TEXT, vram_used_mb INTEGER, vram_total_mb INTEGER,
  temp_c REAL, state TEXT, updated_at TEXT NOT NULL DEFAULT (datetime('now')));
```

Connection settings: `sqlite3.connect(path, timeout=30, isolation_level=None)`; run `PRAGMA busy_timeout=30000` and
`PRAGMA synchronous=NORMAL`. Use explicit `BEGIN IMMEDIATE` for writes that must be atomic.

### 17.2 Claiming a job — Reference

```python
CLAIM = """
UPDATE jobs SET state='running', worker=?, started_at=datetime('now')
WHERE id = (SELECT id FROM jobs WHERE state='queued' ORDER BY priority DESC, id ASC LIMIT 1)
RETURNING id, project_id, kind, params
"""   # SQLite ≥ 3.35 (Ubuntu 24.04 ships 3.45)

def claim(conn, worker_name: str):
    conn.execute("BEGIN IMMEDIATE")
    row = conn.execute(CLAIM, (worker_name,)).fetchone()
    conn.execute("COMMIT")
    return row
```

### 17.3 Worker loop — Reference (`jobs/worker.py`)

```python
def main() -> None:
    conn = db.connect()
    mark_interrupted(conn)        # running → interrupted → queued (auto resume)
    gpu = GpuScheduler.from_config(load_gpu_config(), events=lambda t, p: emit(conn, t, p))
    gpu.start_monitor()           # background thread: polls devices, training claim, writes gpu_status + events
    while True:
        row = claim(conn, socket.gethostname())
        if row is None:
            time.sleep(1.0); continue
        job_id, project_id, kind, params = row
        try:
            HANDLERS[kind](conn, job_id, project_id, json.loads(params), gpu)
            finish(conn, job_id, "done")
        except Cancelled:
            finish(conn, job_id, "cancelled")
        except Exception as e:
            finish(conn, job_id, "failed", error=traceback.format_exc()[-8000:])
```

`HANDLERS["build"]`: compile → build graph → estimate → executor.run → register bundles → emit `bundle.state`.

### 17.4 Events — Reference

```python
def emit(conn, type_: str, payload: dict, project_id: str | None = None, job_id: int | None = None) -> None:
    conn.execute("INSERT INTO events(type, project_id, job_id, payload) VALUES (?,?,?,?)",
                 (type_, project_id, job_id, json.dumps(payload)))
```

Progress events (`node.progress`) are throttled to at most 4 per second per node. Events older than 7 days are deleted
by the worker once per hour.

### 17.5 Render-time estimate

`estimate_seconds = Σ over uncached nodes of median(duration_ms of the last 20 entries of that node type in cache meta) ÷ effective parallelism`,
with a default of 5 s per light node, 40 s per Manim scene, 20 s per avatar scene and 2× real time for TTS when no history exists.
Shown in the UI before Build (idea borrowed from OpenMontage's cost-before-commit).

---

## 18. Services layer (`sutramotion/services/`)

Every user action is one function. Both `cli.py` and `api/routes/*.py` call these; neither contains business logic.

| Module | Functions |
| --- | --- |
| `users.py` | `create_user(name, role, password)`, `authenticate(name, password)`, `create_session(user)`, `revoke_session(token)` |
| `ideas.py` | `create(...)`, `update(id, patch)`, `move(id, status, position)`, `vote(id, user)`, `link(a, b)`, `draft_with_ai(id) -> job_id`, `convert_to_project(id) -> project_id` |
| `projects.py` | `scaffold(project_id, title, from_idea)`, `get(project_id) -> ProjectView` (stage, progress, badges), `list()` |
| `storyboards.py` | `read(project_id) -> text`, `write(project_id, text) -> issues`, `check(project_id) -> issues` |
| `builds.py` | `enqueue(project_id, formats, scope, user) -> job_id`, `cancel(job_id)`, `retry(job_id)`, `status(project_id)` |
| `takes.py` | `list(project_id)`, `retake(project_id, seg_key) -> job_id`, `accept(project_id, seg_key, take, user)` |
| `review.py` | `comment(...)`, `resolve(comment_id)`, `approve_scene(...)`, `approve_bundle(...)` |
| `bundles.py` | `list(project_id)`, `publish(bundle_id, user) -> path` |
| `gpus.py` | `status()`, `set_roles(mapping, user)`, `bench(user) -> job_id` |
| `facts.py` | `list(project_id)`, `approve(fact_id, user)` (owner only; rewrites YAML with ruamel preserving comments) |

### 18.1 Stage derivation — Reference (`projects.py`)

```python
def stage(project_id) -> tuple[str, dict[str, float]]:
    pct = {}
    issues = storyboards.check(project_id)
    pct["script"] = 1.0 if not [i for i in issues if i.severity == "error"] else 0.0
    segs = all_segments(project_id)
    pct["voice"] = sum(takes.is_accepted_current(project_id, s) for s in segs) / max(1, len(segs))
    pct["animate"] = composites_present(project_id) / max(1, scenes_times_formats(project_id))
    pct["review"] = review_progress(project_id)            # approved scenes + qc_passed bundles
    pct["published"] = 1.0 if all_formats_published(project_id) else 0.0
    for name in ("script", "voice", "animate", "review", "published"):
        if pct[name] < 1.0:
            return name, pct
    return "published", pct
```

---

## 19. API (`sutramotion/api/`)

### 19.1 App and auth — Reference

```python
# sutramotion/api/app.py
from __future__ import annotations
from fastapi import FastAPI, Depends, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from .auth import current_user, require_role, csrf_guard
from .routes import ideas, projects, storyboard, builds, takes, review, bundles, gpus, media, events, auth_routes

def create_app() -> FastAPI:
    app = FastAPI(title="SutraMotion", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.middleware("http")(csrf_guard)
    for r in (auth_routes, ideas, projects, storyboard, builds, takes, review, bundles, gpus, media, events):
        app.include_router(r.router, prefix="/api" if r is not media else "")
    app.mount("/", StaticFiles(directory="web/dist", html=True), name="web")
    return app
```

```python
# sutramotion/api/auth.py
import secrets
from datetime import datetime, timedelta, timezone
from fastapi import Cookie, Depends, HTTPException, Request
from argon2 import PasswordHasher

ph = PasswordHasher()
COOKIE = "sutramotion_session"
ROLE_RANK = {"viewer": 0, "reviewer": 1, "producer": 2, "owner": 3}

async def csrf_guard(request: Request, call_next):
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.url.path.startswith("/api/") \
            and request.url.path != "/api/login" and request.headers.get("X-SutraMotion") != "1":
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": "missing X-SutraMotion header"}, status_code=403)
    return await call_next(request)

def current_user(sutramotion_session: str | None = Cookie(default=None)):
    if not sutramotion_session:
        raise HTTPException(401)
    user = db.user_for_session(sutramotion_session)         # checks expires_at
    if user is None:
        raise HTTPException(401)
    return user

def require_role(min_role: str):
    def dep(user=Depends(current_user)):
        if ROLE_RANK[user.role] < ROLE_RANK[min_role]:
            raise HTTPException(403)
        return user
    return dep
```

Login sets `Set-Cookie: sutramotion_session=<token>; HttpOnly; SameSite=Lax; Path=/; Max-Age=1209600` (+ `Secure` when served over HTTPS).

### 19.2 Routes — Reference table (method, path, role, request → response)

| Method | Path | Min role | Request body | Response |
| --- | --- | --- | --- | --- |
| POST | `/api/login` | — | `{name, password}` | `{user}` + cookie |
| POST | `/api/logout` | viewer | — | 204 |
| GET | `/api/me` | viewer | — | `{id, name, role}` |
| GET | `/api/ideas` | viewer | `?status=` | `[Idea]` with `votes`, `voted_by_me`, `comment_count` |
| POST | `/api/ideas` | viewer | `{title, hook?, formats?, audience?, notes?, tags?, links?}` | `Idea` |
| PATCH | `/api/ideas/{id}` | producer (or owner of idea) | partial | `Idea` |
| POST | `/api/ideas/{id}/move` | producer | `{status, position}` | `Idea` |
| POST | `/api/ideas/{id}/vote` | viewer | `{on: bool}` | `{votes}` |
| POST | `/api/ideas/{id}/draft` | producer | `{scenes?, seconds?}` | `{job_id}` |
| POST | `/api/ideas/{id}/convert` | producer | `{project_id}` | `{project_id}` |
| GET | `/api/projects` | viewer | — | `[ProjectView]` |
| GET | `/api/projects/{id}` | viewer | — | `ProjectView` (stage, pct, build_class, formats, warnings) |
| GET | `/api/projects/{id}/storyboard` | viewer | — | `{yaml, draft_yaml?}` |
| PUT | `/api/projects/{id}/storyboard` | producer | `{yaml}` | `{issues}`; saved even with errors |
| POST | `/api/projects/{id}/check` | viewer | — | `{issues, build_class, class_reasons}` |
| GET | `/api/projects/{id}/estimate` | viewer | `?formats=` | `{seconds, uncached_nodes, lanes}` |
| POST | `/api/projects/{id}/builds` | producer | `{formats, scene?, preview?}` | `{job_id}` |
| GET | `/api/jobs` | viewer | `?project_id=&state=` | `[Job]` with node summary |
| GET | `/api/jobs/{id}` | viewer | — | `Job` with `nodes[]` |
| POST | `/api/jobs/{id}/cancel` | producer | — | 202 |
| POST | `/api/jobs/{id}/retry` | producer | — | `{job_id}` |
| GET | `/api/projects/{id}/takes` | viewer | — | `[{seg_key, text, takes[], accepted?}]` |
| POST | `/api/projects/{id}/segments/{scene}/{seg}/retake` | producer | — | `{job_id}` |
| POST | `/api/projects/{id}/segments/{scene}/{seg}/accept` | producer | `{take}` | 204 |
| GET | `/api/comments` | viewer | `?target_type=&target_id=` | `[Comment]` threaded |
| POST | `/api/comments` | viewer | `{target_type, target_id, format?, frame?, region?, body, parent_id?}` | `Comment` |
| POST | `/api/comments/{id}/resolve` | reviewer | — | 204 |
| POST | `/api/approvals` | reviewer | `{kind, target_hash, format, played_through}` | 201 |
| GET | `/api/projects/{id}/bundles` | viewer | — | `[Bundle]` |
| POST | `/api/bundles/{id}/publish` | producer* | — | `{path}` (*owner may restrict to owner) |
| GET | `/api/gpus` | viewer | — | `[GpuStatus]` + claim state + bench results |
| PUT | `/api/gpus/roles` | owner | `{roles}` | `{roles}` |
| GET | `/media/{project}/{path:path}` | viewer | Range header | bytes (206 partial) |
| GET | `/api/events` | viewer | `?project_id=` + `Last-Event-ID` | `text/event-stream` |

Error format: `{"detail": str, "issues"?: [Issue]}` with status 400/401/403/404/409/422.

### 19.3 SSE — Reference

```python
# sutramotion/api/routes/events.py
import asyncio, json
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
router = APIRouter()

@router.get("/events")
async def events(request: Request, project_id: str | None = None, user=Depends(current_user)):
    last = int(request.headers.get("Last-Event-ID", "0") or 0)
    if last == 0:
        last = db.max_event_id()            # new subscribers start from now
    async def gen():
        nonlocal last
        while not await request.is_disconnected():
            rows = db.events_after(last, project_id, limit=200)
            for r in rows:
                last = r.id
                yield f"id: {r.id}\nevent: {r.type}\ndata: {r.payload}\n\n"
            if not rows:
                yield ": keep-alive\n\n"
                await asyncio.sleep(0.25)
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
```

### 19.4 Media with Range — Reference

```python
import os, re
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
router = APIRouter()
RANGE = re.compile(r"bytes=(\d*)-(\d*)")

@router.get("/media/{project}/{path:path}")
def media(project: str, path: str, request: Request, user=Depends(current_user)):
    full = paths.media_path(project, path)          # resolves under projects/<project>/build or cache; rejects '..' and private/
    if not full.is_file():
        raise HTTPException(404)
    size = full.stat().st_size
    ctype = mimetype(full)
    rng = request.headers.get("range")
    if not rng:
        return StreamingResponse(file_iter(full, 0, size - 1), media_type=ctype,
                                 headers={"Accept-Ranges": "bytes", "Content-Length": str(size)})
    m = RANGE.match(rng)
    start = int(m.group(1)) if m.group(1) else size - int(m.group(2))
    end = int(m.group(2)) if m.group(1) and m.group(2) else size - 1
    end = min(end, size - 1)
    if start > end:
        return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
    return StreamingResponse(file_iter(full, start, end), status_code=206, media_type=ctype,
                             headers={"Accept-Ranges": "bytes", "Content-Range": f"bytes {start}-{end}/{size}",
                                      "Content-Length": str(end - start + 1)})

def file_iter(p, start, end, chunk=1 << 16):
    with open(p, "rb") as f:
        f.seek(start); left = end - start + 1
        while left > 0:
            b = f.read(min(chunk, left))
            if not b: break
            left -= len(b); yield b
```

---

## 20. Web front end (`web/`)

### 20.1 Stack and structure

```text
web/
├── package.json            # react@19, react-dom, react-router-dom@7, @tanstack/react-query@5, @radix-ui/react-*,
│                           # @dnd-kit/core, @dnd-kit/sortable, @monaco-editor/react, js-yaml, clsx
├── vite.config.ts          # proxy /api and /media to http://127.0.0.1:8420 in dev
├── tailwind.config.ts      # theme extended from src/theme/tokens.json (generated)
├── src/
│   ├── main.tsx  App.tsx  routes.tsx
│   ├── api/client.ts        # fetch wrapper: credentials 'include', header X-SutraMotion: 1, JSON errors → ApiError
│   ├── api/hooks.ts         # React Query hooks per endpoint
│   ├── api/events.ts        # useEvents(projectId): EventSource → query invalidation
│   ├── theme/tokens.css     # generated CSS variables (both themes)
│   ├── theme/tokens.json    # generated
│   ├── components/          # Player, FilmStripProgress, GpuLaneCard, IdeaCard, CommentPin, WarliIcon, StageBadge, BuildClassBadge, TriangleDivider
│   └── screens/             # Home, Ideas, Project, Storyboard, VoiceLab, Preview, Review, Queue, Facts, Publish, Settings, Login
└── tests/                   # Playwright specs
```

### 20.2 Theme generation — Reference (`scripts/gen_tokens.mjs`)

```js
import fs from "node:fs";
import yaml from "js-yaml";
const brand = yaml.load(fs.readFileSync("config/brand.yaml", "utf8"));
const p = brand.palette;
const themes = {
  parchment: { bg: p["parchment-50"], surface: "#FFFFFF", text: p["indigo-800"], textDim: "#5B5478",
               primary: p["saffron-500"], primaryText: p["indigo-900"], accent: p["gold-500"], attention: p["ember-600"],
               border: "#E6D9C8", success: p.success, error: p.error, info: p["sky-400"] },
  indigo:    { bg: p["indigo-900"], surface: p["indigo-800"], text: p.white, textDim: "#B9B2D6",
               primary: p["saffron-500"], primaryText: p["indigo-900"], accent: p["gold-500"], attention: p["ember-600"],
               border: "#2D2260", success: p.success, error: p.error, info: p["sky-400"] },
};
let css = "";
for (const [name, t] of Object.entries(themes)) {
  const sel = name === "parchment" ? ":root, [data-theme='parchment']" : "[data-theme='indigo']";
  css += `${sel} {\n` + Object.entries(t).map(([k, v]) => `  --sm-${k}: ${v};`).join("\n") + "\n}\n";
}
css += `@media (prefers-color-scheme: dark) { :root:not([data-theme]) { ${Object.entries(themes.indigo).map(([k, v]) => `--sm-${k}: ${v};`).join(" ")} } }\n`;
css += `:root { --sm-player-surround: ${p["player-surround"]}; --sm-font-display: 'Montserrat'; --sm-font-body: 'Inter'; --sm-font-mono: 'JetBrains Mono'; }\n`;
fs.writeFileSync("web/src/theme/tokens.css", css);
fs.writeFileSync("web/src/theme/tokens.json", JSON.stringify({ themes, palette: p }, null, 2));
```

Tailwind maps semantic names to variables: `colors: { bg: "var(--sm-bg)", surface: "var(--sm-surface)", primary: "var(--sm-primary)", ... }`.
**No hex values appear anywhere else in `web/src`** (enforced by a lint script: `grep -RInE "#[0-9a-fA-F]{6}" web/src --include=*.tsx` must be empty).

### 20.3 Key components — Reference

**Frame-accurate player** (`components/Player.tsx`):

```tsx
import { useEffect, useRef, useState } from "react";
const FPS = 30;
export function Player({ src, onFrame, safeZones }: { src: string; onFrame?: (f: number) => void; safeZones?: "youtube" | "reel" }) {
  const v = useRef<HTMLVideoElement>(null);
  const [frame, setFrame] = useState(0);
  useEffect(() => {
    const el = v.current!; let handle = 0;
    const cb = (_: number, meta: VideoFrameCallbackMetadata) => {
      const f = Math.round(meta.mediaTime * FPS); setFrame(f); onFrame?.(f);
      handle = el.requestVideoFrameCallback(cb);
    };
    handle = el.requestVideoFrameCallback(cb);
    return () => el.cancelVideoFrameCallback(handle);
  }, [onFrame]);
  const seekFrame = (f: number) => { const el = v.current!; el.pause(); el.currentTime = (Math.max(0, f) + 0.5) / FPS; };
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const el = v.current!; if ((e.target as HTMLElement).closest("input,textarea,[contenteditable]")) return;
      if (e.key === "ArrowRight") seekFrame(frame + 1);
      if (e.key === "ArrowLeft") seekFrame(frame - 1);
      if (e.key === "k") el.paused ? el.play() : el.pause();
      if (e.key === "l") el.playbackRate = Math.min(4, el.paused ? 1 : el.playbackRate * 2), el.play();
      if (e.key === "j") seekFrame(frame - FPS);
    };
    window.addEventListener("keydown", key); return () => window.removeEventListener("keydown", key);
  }, [frame]);
  return (
    <div className="relative bg-[var(--sm-player-surround)] p-4 rounded-xl">
      <video ref={v} src={src} controls preload="metadata" className="mx-auto max-h-[70vh]" />
      {safeZones === "reel" && <ReelSafeOverlay />}
      <div className="font-mono text-sm text-white/80 mt-2">frame {frame} · {(frame / FPS).toFixed(2)} s</div>
    </div>
  );
}
```

**Film-strip progress** (`components/FilmStripProgress.tsx`): one cell per scene; perforation squares above and below
(the logo's film strip); cell colour by state: `pending` → border only, `running` → gold stripes animated, `done` →
saffron fill, `failed` → error, `approved` → saffron with a small check. Uses CSS variables only.

**Live events** (`api/events.ts`):

```ts
import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
export function useEvents(projectId?: string) {
  const qc = useQueryClient();
  useEffect(() => {
    const es = new EventSource(`/api/events${projectId ? `?project_id=${projectId}` : ""}`, { withCredentials: true });
    const inval = (keys: unknown[][]) => keys.forEach((k) => qc.invalidateQueries({ queryKey: k }));
    es.addEventListener("node.finished", () => inval([["jobs"], ["project", projectId]]));
    es.addEventListener("node.progress", (e) => qc.setQueryData(["nodeProgress"], (m: any = {}) => ({ ...m, ...JSON.parse((e as MessageEvent).data) })));
    es.addEventListener("gpu.update", () => inval([["gpus"]]));
    es.addEventListener("comment.created", () => inval([["comments"]]));
    es.addEventListener("bundle.state", () => inval([["bundles", projectId]]));
    es.addEventListener("idea.updated", () => inval([["ideas"]]));
    return () => es.close();
  }, [projectId, qc]);
}
```

### 20.4 Screen specifications

Each screen lists route, data, primary actions and the empty state. Acceptance for each screen is in `checklist.md`.

| Screen | Route | Data (queries) | Primary actions | Empty state |
| --- | --- | --- | --- | --- |
| Login | `/login` | — | Sign in | — |
| Home | `/` | projects, jobs (running+queued), gpus, "needs you" (`/api/projects` warnings + pending approvals + takes) | Open project, cancel job | Warli trio: "No productions yet — start from an idea" |
| Ideas | `/ideas` | ideas | New idea, drag between columns, vote, comment, Draft with AI, Convert | Drummer figure: "Share the first idea" |
| Ideas map | `/ideas/map` | ideas + idea_links | Link two ideas, open idea | — |
| Project | `/p/:id` | project, bundles, jobs | Build (formats picker, shows estimate), open editor/review | — |
| Storyboard | `/p/:id/storyboard` | storyboard yaml, check result, facts | Save (runs check), insert fact, reorder scenes, switch YAML view, accept AI draft scene | Template picker |
| Voice Lab | `/p/:id/voice` | takes | Play A/B, accept, retake, edit lexicon entry, bake-off | Dancer figure |
| Preview | `/p/:id/preview/:scene` | job for preview build | Toggle 16:9 / 9:16, safe-zone overlay, cue timeline | — |
| Review | `/p/:id/review/:format` | bundle, comments | Frame comments with region, resolve, compare to previous bundle, edit caption line, approve scene/bundle | — |
| Queue | `/queue` | jobs, gpus | Cancel, retry, raise priority, view log tail | Camera figure: "Nothing rendering" |
| Facts | `/p/:id/facts` | facts | Approve (owner) | — |
| Publish | `/p/:id/publish` | bundles | Publish, download, copy description | — |
| Settings | `/settings` | brand tokens, providers, gpu roles, users, storage | Edit roles (owner), add user, run GC dry-run then GC | — |

---

## 21. Errors and exit codes

| Code | CLI exit | HTTP | Meaning |
| --- | --- | --- | --- |
| `E_*` compile issues | 2 | 422 | Storyboard/facts/privacy errors (`issues[]` returned) |
| `MediaError` | 3 | 500 (job failed) | FFmpeg or render failure without fallback |
| `QcFailed` | 4 | 409 | Final QC failed |
| `ApprovalMissing` | 5 | 409 | Publish without current approval |
| `EnvError` | 6 | 503 | `doctor` found missing dependency |
| `GpuUnavailable` | — | — | Not an error: role falls back or is skipped; warning in manifest |

Every error message names the file and the field (`scenes[architecture_01].segments[s1].text`) and says what to do.

---

## 22. Security notes

- Bind to `127.0.0.1` by default. LAN exposure requires `--host 0.0.0.0` **and** at least one owner account.
- Passwords: argon2id (`argon2-cffi` defaults). Sessions: 32-byte random tokens, 14-day expiry, deleted on logout.
- All file access through `util/paths.py`: `project_path(pid, rel)`, `media_path(pid, rel)`, `cache_path(...)`,
  `private_path(rel)`; each resolves, then asserts the result is inside its allowed root; `..` and symlinks out of root are rejected.
- `private_path` raises `PermissionError` unless the caller module is in an allowlist (`providers.tts.*`, `compile.privacy`).
  Implement with `inspect.stack()` module names; test that `api.*` cannot call it.
- Uploads are not supported in v4 (no attack surface); recordings are placed on disk by the owner.

---

## 23. Testing architecture

| Layer | Tooling | Fixtures |
| --- | --- | --- |
| Models, compiler | pytest, table-driven | `tests/fixtures/compile/*.yaml` — one file per error code |
| Timing | hypothesis | random segment lengths 0.3–15 s, gaps 0–30 frames |
| Engine | pytest + fake nodes | `tests/engine/fake_nodes.py` (sleep, fail-once, write-bytes) |
| Media | pytest + real ffmpeg | tiny generated clips (`testsrc2`, `sine`) |
| Render | pytest + Manim at 320×180 / 180×320 | synthetic cue maps |
| GPU | pytest + `FakeGpuBackend` | see `dual_gpu_connection.md` §9 |
| E2E | pytest | `projects/fixture_demo` (2 scenes, both formats, fallbacks) |
| API | pytest + httpx `AsyncClient` | temp DB, seeded users per role |
| UI | Playwright | API running against `fixture_demo`; screenshots in both themes |

Golden files live in `tests/golden/`. Update them only with `pytest --update-golden`, and record why in `DECISIONS.md`.

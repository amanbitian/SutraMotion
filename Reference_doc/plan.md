# SutraMotion — Implementation Plan (plan.md)

> The order in which to build SutraMotion, broken into small tasks a coding model can complete one at a time.
> Each task names the spec sections to read, the files to create, the reference code to start from
> (`architecture.md` / `dual_gpu_connection.md`), the tests to write, and the checklist items it satisfies.
>
> Written so that a mid-sized local model (for example a ~27B-parameter coder) can execute it: every task fits in a
> small context, depends only on earlier tasks, and ends with a command that proves it works.

---

## 0. Operating rules for the coding agent

### 0.1 The task loop

For every task below:

1. **Read** only the sections listed under *Read*. Do not load whole files you do not need.
2. **Write** the files listed under *Create*, starting from the referenced reference code.
3. **Test**: write the tests listed, then run the *Run* command. Fix until it passes.
4. **Tick** the listed checklist IDs in `checklist.md` and paste the command output summary as evidence.
5. **Log** one entry in `PROGRESS.md`:
   ```markdown
   ## P3.2 cache with atomic commit — done 2026-12-02
   - files: sutramotion/engine/cache.py, tests/engine/test_cache.py
   - run: pytest tests/engine/test_cache.py -q → 7 passed
   - checklist: CK-ENG-02, CK-ENG-03
   - notes: none
   ```
6. If a task is blocked for more than 3 attempts, write the blocker in `PROGRESS.md` under **Blocked**, choose the simplest
   workaround that keeps the spec's rules, record it in `DECISIONS.md`, and continue.

### 0.2 Hard rules (repeat of `CLAUDE.md`)

- `spec.md` is the source of truth. Product name: **SutraMotion**; package `sutramotion`; CLI `sutramotion`.
- Never install torch, ROCm packages or model weights into the core `.venv`.
- Never touch `private/` except through `sutramotion/util/paths.py`.
- All FFmpeg calls go through `sutramotion/media/ffmpeg.py`; all GPU code through `sutramotion/gpu/`.
- API and front end never run media work.
- Colours/fonts come only from `config/brand.yaml`.
- Copy code only from MIT/BSD/Apache projects and record it in `THIRD_PARTY.md`. Never copy AGPL code.
- Do not modify system ROCm, drivers or global Python.
- Phase 11 (real models, GPU benchmarks) needs the owner's explicit go-ahead.

### 0.3 Definition of done for the whole build

- Phases 1–10 green: `pytest -m "not provider" -q` and `npx playwright test` pass.
- `sutramotion build projects/fixture_demo --format all --foreground` and
  `sutramotion build projects/sutramotion_intro --format all --foreground` produce DRAFT-watermarked outputs for both formats.
- The web app shows those builds live, and every item in `checklist.md` sections CK-CORE to CK-UI is ticked with evidence.

---

## 1. Environment setup (once, on Ubuntu 24.04)

```bash
# System packages
sudo apt update
sudo apt install -y ffmpeg espeak-ng build-essential pkg-config libcairo2-dev libpango1.0-dev \
                    fonts-inter fonts-jetbrains-mono fonts-montserrat sqlite3 git curl
ffmpeg -hide_banner -filters | grep -E " ass |loudnorm|drawtext" || echo "MISSING FFMPEG FILTER"   # all three must appear

# uv (Python manager) and Python 3.11
curl -LsSf https://astral.sh/uv/install.sh | sh
uv python install 3.11

# Node 22 (via nvm or NodeSource); then:
node --version   # v22.x
```

If any font package name does not exist on your mirror, download the TTFs from the official Google Fonts repository and
place them in `assets/fonts/`. Required files: `Montserrat-SemiBold.ttf`, `Montserrat-Bold.ttf`, `Montserrat-ExtraBold.ttf`,
`Inter-Regular.ttf`, `Inter-Medium.ttf`, `Inter-SemiBold.ttf`, `JetBrainsMono-Regular.ttf`.

---

## 2. Repository bootstrap (task P0)

**Create** `pyproject.toml`:

```toml
[project]
name = "sutramotion"
version = "0.4.0"
description = "SutraMotion — local dual-GPU video production app for branded explainers and Reels"
requires-python = ">=3.11,<3.12"
dependencies = [
  "pydantic>=2.7",
  "ruamel.yaml>=0.18",
  "pyyaml>=6.0",
  "typer>=0.12",
  "rich>=13.7",
  "numpy>=1.26",
  "soundfile>=0.12",
  "pillow>=10.3",
  "manim>=0.19",
  "fastapi>=0.115",
  "uvicorn[standard]>=0.30",
  "argon2-cffi>=23.1",
  "httpx>=0.27",
  "openai>=1.40",
]

[project.optional-dependencies]
dev = ["pytest>=8.2", "pytest-timeout>=2.3", "hypothesis>=6.100", "mypy>=1.10", "ruff>=0.5", "import-linter>=2.0"]

[project.scripts]
sutramotion = "sutramotion.cli:app"

[tool.pytest.ini_options]
markers = [
  "provider: needs a real model or binary (phase 11)",
  "provider_qwen3tts", "provider_chatterbox", "provider_whisperx", "provider_rhubarb", "provider_llm", "provider_critic",
  "slow: renders real media",
]
timeout = 600

[tool.importlinter]
root_package = "sutramotion"

[[tool.importlinter.contracts]]
name = "No torch in core"
type = "forbidden"
source_modules = ["sutramotion"]
forbidden_modules = ["torch", "whisperx", "kokoro", "qwen_tts", "chatterbox"]
ignore_imports = [
  "sutramotion.gpu.probe -> torch",
  "sutramotion.providers.tts.kokoro_worker -> kokoro",
  "sutramotion.providers.tts.kokoro_worker -> torch",
  "sutramotion.providers.tts.qwen_worker -> qwen_tts",
  "sutramotion.providers.tts.qwen_worker -> torch",
  "sutramotion.providers.tts.chatterbox_worker -> chatterbox",
  "sutramotion.providers.tts.chatterbox_worker -> torch",
  "sutramotion.providers.align.whisperx_worker -> whisperx",
]

[[tool.importlinter.contracts]]
name = "API never imports media, nodes, render or gpu"
type = "forbidden"
source_modules = ["sutramotion.api"]
forbidden_modules = ["sutramotion.media", "sutramotion.nodes", "sutramotion.render", "sutramotion.gpu", "sutramotion.engine.executor"]
```

**Create** the directory tree from `spec.md` → *Repository layout* with empty `__init__.py` files, plus:
`CLAUDE.md` (rules block from `spec.md` → *Kickoff prompt*), `THIRD_PARTY.md`, `DECISIONS.md`, `PROGRESS.md`,
`.gitignore` (`.venv*/`, `cache/`, `data/`, `projects/*/build/`, `private/`, `web/node_modules/`, `web/dist/`).

**Run**

```bash
uv venv .venv --python 3.11 && uv pip install -e ".[dev]"
.venv/bin/python -c "import sutramotion, manim, fastapi; print('ok')"
.venv/bin/lint-imports
```

**Done when:** CK-CORE-01, CK-CORE-02.

---

## 3. Phase 1 — Skeleton

| Task | Read | Create | Tests | Checklist |
| --- | --- | --- | --- | --- |
| P1.1 Models | arch §7 | `models/base.py facts.py lexicon.py storyboard.py project.py cuemap.py plan.py bundle.py formats.py brand.py gpu.py` | `tests/unit/test_models.py` | CK-CORE-03..05 |
| P1.2 Loader | spec *Project inputs*, arch §6 | `compile/loader.py` (ruamel round-trip read/write; returns models + raw text) | `tests/unit/test_loader.py` | CK-CORE-06 |
| P1.3 Hashing | arch §9.1 | `engine/hashing.py` | `tests/unit/test_hashing.py` | CK-ENG-01 |
| P1.4 Paths | arch §22 | `util/paths.py`, `util/log.py` | `tests/unit/test_paths.py` | CK-SEC-01, CK-SEC-02 |
| P1.5 CLI stub | spec *CLI reference* | `cli.py` with every command defined (unimplemented ones print "not yet implemented" and exit 1) | `tests/unit/test_cli_help.py` | CK-CORE-07 |
| P1.6 doctor/init | spec *CLI reference*, arch §15.3 | `services/doctor.py`, `services/projects.py:scaffold`, `avatar/placeholder.py` | `tests/unit/test_doctor.py`, `test_init.py` | CK-CORE-08, CK-AV-01 |

**P1.1 details.** Copy models from arch §7, add `formats.py` and `brand.py` matching arch §6.1–6.2 exactly, and `gpu.py`
from `dual_gpu_connection.md` §4. Test (Reference):

```python
import pytest, yaml
from pydantic import ValidationError
from sutramotion.models.facts import FactSet

GOOD = """
snapshot_id: s1
checkpoint: {id: c1, config_sha256: abc}
facts:
  - {id: model.name, value: Example model, display: Example model, kind: concept, status: approved, visibility: public}
"""

def test_factset_loads():
    fs = FactSet.model_validate(yaml.safe_load(GOOD))
    assert fs.by_id()["model.name"].display == "Example model"

def test_unknown_key_rejected():
    d = yaml.safe_load(GOOD); d["facts"][0]["colour"] = "red"
    with pytest.raises(ValidationError):
        FactSet.model_validate(d)

def test_spoken_digits_rejected():
    d = yaml.safe_load(GOOD); d["facts"][0]["spoken"] = "30 layers"
    with pytest.raises(ValidationError, match="digits"):
        FactSet.model_validate(d)

def test_measured_needs_evidence():
    d = yaml.safe_load(GOOD); d["facts"][0]["kind"] = "measured"
    with pytest.raises(ValidationError, match="evidence"):
        FactSet.model_validate(d)
```

**P1.3 test** must prove: same dict with different key order ⇒ same key; `1.0000001` and `1.0000002` ⇒ same key (6-dp
rounding); `Path("a/b")` and `"a/b"` ⇒ same key; changing an upstream key ⇒ different key.

**P1.6 doctor** prints a table and returns exit 6 if any **required** item fails. Required: ffmpeg ≥ 6 with `ass`,
`loudnorm`, `drawtext` filters; ffprobe; espeak-ng; the seven font files; `import manim`; SQLite ≥ 3.35; writable `cache/`
and `data/`. Optional (warn only): Kokoro venv, Qwen venv, align venv, rhubarb, llama-server, LLM endpoint reachable, GPU
calibration file, `config/gpu.yaml` UUIDs not placeholders.

**Run:** `pytest tests/unit -q && .venv/bin/sutramotion doctor && .venv/bin/sutramotion init --project fixture_demo`

---

## 4. Phase 2 — Compiler

| Task | Read | Create | Tests | Checklist |
| --- | --- | --- | --- | --- |
| P2.1 Lint constants + resolution | arch §8.2–8.3 | `compile/lint.py`, `compile/resolve.py` | `tests/compile/test_resolve.py` | CK-FACT-01..06 |
| P2.2 Template registry stubs | arch §14.4 | `render/templates/*.py` with `Params`, `cues`, `labels()` only (no `build` yet) | `tests/compile/test_templates_static.py` | CK-VIS-01 |
| P2.3 Params + cues | arch §8.4 | in `compile/resolve.py` | `test_params.py` | CK-FACT-07, CK-FACT-08 |
| P2.4 Lexicon | arch §8.5 | `compile/lexicon.py` | `test_lexicon.py` | CK-FACT-09 |
| P2.5 Privacy | arch §8.6 | `compile/privacy.py` | `test_privacy.py` | CK-PRIV-01..04 |
| P2.6 Classifier | arch §8.7, spec *Release eligibility* | `compile/classify.py` | `test_classify.py` | CK-REL-01..04 |
| P2.7 Planner + outputs | arch §7.7, §8.8 | `compile/planner.py`, `compile/report.py`, `services/storyboards.py:check` | `test_planner.py` | CK-FACT-10, CK-CORE-09 |

**Fixture-driven tests.** Create `tests/fixtures/compile/<code>.yaml`, each a minimal storyboard triggering exactly one
error code. Table-driven test (Reference):

```python
import pytest, pathlib
from sutramotion.compile.planner import compile_project, CompileError

CASES = {
    "E_RAW_NUMBER": "raw_number.yaml",          # "Example model has 30 layers."
    "E_NUMBER_WORD": "number_word.yaml",        # "It has thirty layers."
    "E_UNKNOWN_FACT": "unknown_fact.yaml",      # "{{architecture.nope}}"
    "E_DRAFT_FACT": "draft_fact.yaml",          # uses a draft fact without --draft
    "E_INTERNAL_FACT": "internal_fact.yaml",    # uses an internal fact (even with --draft)
    "E_TENSE": "tense.yaml",                    # target fact in implemented tense
    "E_COMPARISON": "comparison.yaml",          # "outperforms GPT-2"
    "E_TEMPLATE": "bad_template.yaml",
    "E_PARAMS": "bad_params.yaml",              # local+global != total
    "E_CUE_MISSING": "cue_missing.yaml",
    "E_CUE_UNKNOWN": "cue_unknown.yaml",
    "E_SPOKEN_DIGITS": "spoken_digits.yaml",    # lexicon maps a word to digits
    "E_PRIVACY": "privacy_title.yaml",          # denylisted term in scene title
}

@pytest.mark.parametrize("code,fname", CASES.items())
def test_each_rule(code, fname, fixture_project):
    proj = fixture_project(storyboard=pathlib.Path("tests/fixtures/compile") / fname)
    with pytest.raises(CompileError) as e:
        compile_project(proj, draft=(code == "E_INTERNAL_FACT"))
    codes = {i.code for i in e.value.issues if i.severity == "error"}
    assert code in codes

def test_clean_compiles(fixture_project):
    plan = compile_project(fixture_project(), draft=True)
    assert plan.build_class == "draft"            # fallback voice ⇒ draft
    assert "voice provider 'kokoro' is draft-only" in " ".join(plan.class_reasons)
```

`fixture_project` (in `tests/conftest.py`) copies `projects/fixture_demo` to `tmp_path`, optionally replaces the storyboard,
and writes a denylist into a temp `private/` via a monkeypatched `paths.PRIVATE_ROOT`.

**Run:** `pytest tests/compile -q && sutramotion check projects/fixture_demo`

---

## 5. Phase 3 — Engine and jobs

| Task | Read | Create | Tests | Checklist |
| --- | --- | --- | --- | --- |
| P3.1 Cache | arch §9.2 | `engine/cache.py` | `tests/engine/test_cache.py` | CK-ENG-02, CK-ENG-03 |
| P3.2 Verify + quarantine | arch §9.3 | `engine/verify.py` | `test_verify.py` | CK-ENG-04 |
| P3.3 Pins + GC | arch §9.4 | `engine/pins.py` | `test_pins.py` | CK-ENG-05, CK-REL-08 |
| P3.4 DAG | arch §10.1–10.2 | `engine/dag.py` (generic: nodes + keys; plan wiring comes in P4–P7) | `test_dag.py` | CK-ENG-06 |
| P3.5 Executor | arch §10.3 | `engine/executor.py`, `engine/journal.py`, `engine/explain.py` | `test_executor.py` | CK-ENG-07..10 |
| P3.6 DB + queue + worker | arch §17 | `db/schema.sql`, `db/session.py`, `jobs/queue.py`, `jobs/worker.py`, `jobs/events.py` | `tests/jobs/test_queue.py` | CK-JOB-01..04 |

**Fake nodes** (`tests/engine/fake_nodes.py`) — Reference:

```python
import time, pathlib
CALLS: list[str] = []
FAIL_ONCE: set[str] = set()

def write_bytes(ctx):
    CALLS.append(ctx.node.id)
    if ctx.node.id in FAIL_ONCE:
        FAIL_ONCE.discard(ctx.node.id); raise RuntimeError("boom")
    (ctx.out_dir / "out.bin").write_bytes(repr(ctx.node.inputs).encode())
    time.sleep(ctx.node.inputs.get("sleep", 0))
    return {}
```

Executor tests: (a) diamond graph runs each node once; (b) second run executes nothing (`CALLS` empty); (c) change one leaf
input ⇒ only that leaf and its descendants rerun; (d) raise in a middle node ⇒ dependents `skipped`, siblings `done`; rerun
after removing the failure ⇒ only failed + skipped nodes run; (e) corrupt a committed output byte ⇒ verify fails ⇒ node reruns
and old dir is in `cache/quarantine/`; (f) cancel event stops scheduling within 1 s.

Queue tests: two worker threads claiming concurrently never claim the same job; `mark_interrupted` re-queues `running` jobs.

**Run:** `pytest tests/engine tests/jobs -q`

---

## 6. Phase 4 — Audio and timing

| Task | Read | Create | Tests | Checklist |
| --- | --- | --- | --- | --- |
| P4.1 Media wrapper (audio parts) | arch §13 | `media/ffmpeg.py` (`run`, `resample`, `loudnorm_two_pass`), `media/probe.py`, `media/wav.py` | `tests/media/test_audio_media.py` | CK-MED-01 |
| P4.2 TTS interface + espeak + recorded | spec *Audio engine* | `providers/tts/base.py espeak.py recorded.py worker_client.py` | `tests/audio/test_tts_fallbacks.py` | CK-AUD-01, CK-AUD-02 |
| P4.3 Kokoro worker | spec *Audio engine* | `providers/tts/kokoro_worker.py` (runs in `.venv-tts-kokoro`) | marker `provider` (optional in phase 4) | CK-AUD-03 |
| P4.4 Normalisation node | arch §11.2 | `nodes/audio.py:run_norm` | `test_norm.py` | CK-AUD-04 |
| P4.5 Scene assembly + cue map | arch §11.1 | `nodes/audio.py:run_scene` | `tests/property/test_timing.py` | CK-TIME-01..03 |
| P4.6 Align node | arch §11.3 | `nodes/align.py`, `providers/align/proportional.py`, `providers/align/whisperx_worker.py` (code only) | `test_align_proportional.py` | CK-TIME-04 |
| P4.7 SRT | arch §12.1 | `nodes/captions.py` | `test_srt.py` | CK-CAP-01, CK-CAP-02 |
| P4.8 Takes service | arch §5.2 | `services/takes.py` | `test_takes.py` | CK-AUD-05, CK-AUD-06 |

**Kokoro environment** (CPU only; allowed in phase 4 because Kokoro is the default draft voice):

```bash
uv venv .venv-tts-kokoro --python 3.11
uv pip install --python .venv-tts-kokoro --index-url https://download.pytorch.org/whl/cpu torch
uv pip install --python .venv-tts-kokoro "kokoro>=0.9.4" soundfile
```

If this environment is missing, the `kokoro` provider reports unavailable and the build falls back to `espeak` with a
warning; tests must pass either way.

**Property test** (Reference):

```python
from hypothesis import given, strategies as st, settings
import numpy as np
from sutramotion.nodes.audio import assemble_scene
from sutramotion.models.cuemap import SAMPLES_PER_FRAME

seg = st.tuples(st.integers(min_value=14_400, max_value=720_000), st.integers(min_value=0, max_value=30))

@settings(max_examples=200)
@given(st.lists(seg, min_size=1, max_size=8), st.integers(0, 30), st.integers(0, 30))
def test_frame_exact(segs, head, tail):
    data = [(f"s{i}", f"c{i}", np.ones(n, dtype=np.float32) * 0.1, gap) for i, (n, gap) in enumerate(segs)]
    buf, cm = assemble_scene("x", data, head, tail)
    assert len(buf) == cm.total_frames * SAMPLES_PER_FRAME
    prev_end = -1
    for t in cm.segments:
        assert t.start * SAMPLES_PER_FRAME % SAMPLES_PER_FRAME == 0
        assert t.start > prev_end - 1
        a = t.start * SAMPLES_PER_FRAME
        assert np.allclose(buf[a:a + t.samples], 0.1)              # samples landed exactly at the frame boundary
        prev_end = t.start + t.frames
    assert cm.total_frames == prev_end + tail
```

**Run:** `pytest tests/media tests/audio tests/property -q`

---

## 7. Phase 5 — Visuals

| Task | Read | Create | Tests | Checklist |
| --- | --- | --- | --- | --- |
| P5.1 Style + layout | arch §14.1, spec *Visual engine*, *Output formats* | `render/style.py`, `render/layout.py` | `tests/render/test_layout.py` | CK-FMT-01, CK-FMT-02 |
| P5.2 CueScene + entry | arch §14.2–14.3 | `render/cue_scene.py`, `render/manim_entry.py` | `test_cue_scene.py` (slow) | CK-VIS-02, CK-VIS-03 |
| P5.3 Content templates | arch §14.4, spec *Template catalogue* | `title_card.py model_scale.py tokenization.py transformer_stack.py training_loop.py roadmap.py` (`build` for both orientations) | `test_templates_render.py` (slow) | CK-VIS-04..06 |
| P5.4 Brand templates | spec *Brand elements in video*, *Brand system* | `brand_sting.py lower_third.py end_card.py`; planner inserts sting + end card | `test_brand_templates.py` | CK-BRAND-01..03 |
| P5.5 Manim node | arch §14.3 | `nodes/manim.py` (job file, subprocess, ±1 frame fix, probe) | `test_manim_node.py` | CK-VIS-07 |

**Template render test** (Reference, small resolution for speed — the layout is scaled, not cropped):

```python
import pytest
from sutramotion.render.templates import REGISTRY
from tests.render.util import synthetic_cuemap, render_template_small

@pytest.mark.slow
@pytest.mark.parametrize("fmt", ["youtube", "reel"])
@pytest.mark.parametrize("name", sorted(REGISTRY))
def test_renders_exact_frames(name, fmt, tmp_path):
    cls = REGISTRY[name]
    cm = synthetic_cuemap(cls.cues, frames_per_cue=20, gap=4)
    out = render_template_small(name, cls.example_params(), cm, fmt, tmp_path)   # 320x180 or 180x320
    assert out.frames == cm.total_frames

def test_long_label_rejected(tmp_path):
    with pytest.raises(AssertionError, match="outside content box"):
        render_template_small("TitleCard", {"title": "W" * 120}, synthetic_cuemap(("title_in", "hold")), "reel", tmp_path)
```

Each template class gets a `classmethod example_params()` used by tests and by the Scene preview screen.

**Run:** `pytest tests/render -q -m "slow or not slow"`

---

## 8. Phase 6 — Avatar and composite

| Task | Read | Create | Tests | Checklist |
| --- | --- | --- | --- | --- |
| P6.1 Rig loader + check | spec *Avatar*, arch §15 | `avatar/rig.py`, `avatar/states.py`, CLI `avatar check` | `tests/avatar/test_rig.py` | CK-AV-02 |
| P6.2 Visemes | arch §15.1 | `providers/lipsync/base.py amplitude.py rhubarb.py`, `nodes/visemes.py` | `test_visemes.py` | CK-AV-03, CK-AV-04 |
| P6.3 Motion + compositor | arch §15.2 | `avatar/motion.py`, `avatar/compositor.py`, `media/ffmpeg.py:open_rawvideo_writer`, `nodes/avatar.py` | `test_compositor.py` | CK-AV-05, CK-AV-06 |
| P6.4 ASS captions | arch §12.2, spec *Animated captions* | `nodes/ass.py` | `test_ass.py` | CK-CAP-03..05 |
| P6.5 Composite node | arch §13 `composite`, spec *Per-scene composite* | `nodes/composite.py` | `test_composite.py` | CK-MED-02, CK-CAP-06 |

**ASS test** must check: colour conversion `#F58A07 → &H00078AF5`; time formatting `ass_time(45) == "0:00:01.50"`; every
Dialogue start < end; events stay inside the caption band (MarginV computed from band); no word appears in two lines;
libass renders the file (`ffmpeg -f lavfi -i color=c=black:s=1080x1920:d=2 -vf ass=test.ass -frames:v 1 out.png` exits 0).

**Run:** `pytest tests/avatar tests/captions tests/media -q`

---

## 9. Phase 7 — Assembly, QC, bundles, release, recovery

| Task | Read | Create | Tests | Checklist |
| --- | --- | --- | --- | --- |
| P7.1 Master audio | arch §13 `loudnorm_two_pass` | `nodes/master_audio.py` (concat exact samples, loudnorm, pad/trim to frames × 1,600) | `test_master.py` | CK-MED-03 |
| P7.2 Final | arch §13 `concat_copy`, `mux` | `nodes/final.py` | `test_final.py` | CK-MED-04 |
| P7.3 Thumbnails/covers | spec *Thumbnail*, *Format profiles* | `nodes/thumbnail.py` | `test_thumbnail.py` | CK-FMT-05 |
| P7.4 QC | spec *Quality gates* | `nodes/qc.py` | `test_qc.py` | CK-QC-01..10 |
| P7.5 Manifest | spec *Render manifest* | `nodes/manifest.py` | `test_manifest.py` | CK-REL-05 |
| P7.6 Graph wiring | arch §10.2 | `engine/plan_graph.py` (`build_graph`) incl. hook variants | `test_plan_graph.py` | CK-FMT-03, CK-FMT-04 |
| P7.7 Bundles + approvals + publish | arch §16, spec *Release eligibility and recovery* | `engine/bundle.py`, `services/bundles.py`, `services/review.py` | `test_bundles.py` | CK-REL-06..12 |
| P7.8 End-to-end | spec *Single-pass build sequence* | `tests/e2e/test_fixture_demo.py`, `tests/golden/rebuild_one_segment.txt` | e2e (slow) | CK-E2E-01..04 |

**QC implementation list** (each returns `{check, ok, detail}`; blocking ones fail the bundle):

1. `streams`: exactly one video (h264, 1920×1080 or 1080×1920, 30/1 fps, yuv420p) and one audio (aac, 48 kHz).
2. `decode`: `ffmpeg -v error -i final.mp4 -f null -` stderr empty.
3. `av_match`: `video_frames × 1600` vs AAC samples (`ffprobe -count_packets` on audio × 1024) within 1,024.
4. `loudness`: `ffmpeg -i final.mp4 -af ebur128=peak=true -f null -` → integrated within ±1 LU of −14, true peak ≤ −1.0.
5. `srt`: parses; monotonic; within duration; no overlaps.
6. `black`: `blackdetect=d=0.5:pix_th=0.05`; ignore first/last 6 frames of each scene (fades). Warning only.
7. `privacy`: scanner over SRT text, MP4 tags (`ffprobe -show_format`), cover text, public manifest.
8. Reel only: every ASS event's position lies inside the caption band; no template label in top/bottom 250 px (from render
   bounds report); cover centre crop contains the title (title bbox inside `grid_crop`).
9. `class`: build class recorded; draft frames contain the watermark (sample frame 30, OCR-free: compare against a render
   of the same frame without watermark — pixel difference in the bottom-right region > threshold).

**End-to-end test** (Reference):

```python
@pytest.mark.slow
def test_fixture_demo_both_formats(tmp_project):
    job = run_build(tmp_project, formats=["youtube", "reel"])
    for fmt, (w, h) in {"youtube": (1920, 1080), "reel": (1080, 1920)}.items():
        qc = load_qc(tmp_project, fmt)
        assert all(c["ok"] for c in qc if c["blocking"]), qc
        s = streams(final_path(tmp_project, fmt))
        assert (s[0]["width"], s[0]["height"]) == (w, h)
    edit_segment_text(tmp_project, "intro_01", "s1", "A different first sentence.")
    rerun = run_build(tmp_project, formats=["youtube", "reel"])
    assert sorted(rerun.executed_nodes) == golden("rebuild_one_segment.txt")
```

The golden list for one changed segment in scene `intro_01` contains exactly: `tts:intro_01/s1`, `norm:intro_01/s1`,
`saudio:intro_01`, `align:intro_01`, `vis:intro_01`, per format `manim:<f>:intro_01`, `avatar:<f>:intro_01` (if avatar),
`comp:<f>:intro_01`, `captions:<f>`, `master:<f>`, `final:<f>`, `thumb:<f>` (only if the thumbnail scene is `intro_01`),
`qc:<f>`, `manifest:<f>`.

**Run:** `pytest -m "not provider" -q && sutramotion build projects/fixture_demo --format all --foreground`

---

## 10. Phase 8 — GPU scheduler (no real GPU needed)

Read `dual_gpu_connection.md` fully before starting.

| Task | Read | Create | Tests | Checklist |
| --- | --- | --- | --- | --- |
| P8.1 Config + env | dual §4, §8.1 | `models/gpu.py`, `gpu/env.py` | `tests/gpu/test_config.py`, `test_env.py` | CK-GPU-04, CK-GPU-10 |
| P8.2 Devices + fake | dual §5.4, §13 | `gpu/devices.py`, `gpu/fake.py` | `test_devices_parse.py` (with captured fixtures) | CK-GPU-01, CK-GPU-02 |
| P8.3 Calibration | dual §5.3 | `gpu/probe.py`, `gpu/calibration.py`, CLI `gpu calibrate` | `test_calibration.py` (fake probe) | CK-GPU-03 |
| P8.4 Claims | dual §6 | `gpu/training_claim.py`, CLI `gpu claim/release` | `test_claims.py` | CK-GPU-07..09 |
| P8.5 Leases | dual §7 | `gpu/leases.py` | `test_leases.py` | CK-GPU-05, CK-GPU-06 |
| P8.6 Workers | dual §8.2–8.3 | `gpu/workers.py` (`start_worker`, `stop_worker`, `WorkerPool`, client with timeouts) | `test_workers.py` with `fake_worker.py` | CK-GPU-10 |
| P8.7 Scheduler + monitor | dual §9 | `gpu/scheduler.py`, `gpu/monitor.py` | all tests in dual §13 | CK-GPU-11..17, CK-GPU-19 |
| P8.8 Wire into executor | arch §10.3 | executor uses `GpuScheduler.lease`; manifests record UUID | `test_executor_gpu.py` | CK-GPU-17 |
| P8.9 Contracts | dual §3.2 | import-linter contracts (already in pyproject); `scripts/check_gpu_boundary.sh` (fails if `rocm-smi`, `amd-smi` or `ROCR_VISIBLE` appear in `*.py` outside `sutramotion/gpu/`) | `lint-imports && scripts/check_gpu_boundary.sh` | CK-GPU-20 |

Capture real outputs on the workstation (owner runs once, any time; read-only commands):

```bash
mkdir -p tests/fixtures/gpu
rocminfo > tests/fixtures/gpu/rocminfo.txt
rocm-smi --showuniqueid --showbus --showproductname --showmeminfo vram --showtemp --json > tests/fixtures/gpu/rocm_smi.json
rocm-smi --showpids --json > tests/fixtures/gpu/rocm_smi_pids.json || true
```

**Run:** `pytest tests/gpu -q && lint-imports`

---

## 11. Phase 9 — API

| Task | Read | Create | Tests | Checklist |
| --- | --- | --- | --- | --- |
| P9.1 Services complete | arch §18 | all `services/*.py` | `tests/services/*` | CK-SVC-01..05 |
| P9.2 App + auth + CSRF | arch §19.1, §22 | `api/app.py`, `api/auth.py`, `api/routes/auth_routes.py`, CLI `user add`, `serve` | `tests/api/test_auth.py` | CK-API-01..03, CK-SEC-03 |
| P9.3 Routes | arch §19.2 | `api/routes/*.py` | `tests/api/test_routes_<area>.py` (each route × allowed/denied role) | CK-API-04..12 |
| P9.4 SSE | arch §19.3 | `api/routes/events.py` | `test_sse.py` (runs a fake build, receives `node.finished`) | CK-API-13 |
| P9.5 Media range | arch §19.4 | `api/routes/media.py` | `test_media_range.py` (206, Content-Range, 416, path traversal 404) | CK-API-14, CK-SEC-04 |

API test pattern (Reference):

```python
import pytest, httpx
from sutramotion.api.app import create_app

@pytest.fixture
async def client(tmp_env):                 # tmp_env: temp DB + seeded users owner/producer/reviewer/viewer
    app = create_app()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c

async def login(c, name):
    r = await c.post("/api/login", json={"name": name, "password": "pw"}); assert r.status_code == 200

@pytest.mark.anyio
@pytest.mark.parametrize("role,status", [("viewer", 403), ("reviewer", 403), ("producer", 200), ("owner", 200)])
async def test_build_permissions(client, role, status):
    await login(client, role)
    r = await client.post("/api/projects/fixture_demo/builds", json={"formats": ["youtube"]}, headers={"X-SutraMotion": "1"})
    assert r.status_code == status

@pytest.mark.anyio
async def test_csrf_header_required(client):
    await login(client, "owner")
    r = await client.post("/api/ideas", json={"title": "x"})
    assert r.status_code == 403
```

**Run:** `pytest tests/services tests/api -q && sutramotion serve --port 8420` (then `curl -s localhost:8420/api/docs`)

---

## 12. Phase 10 — Web front end

| Task | Read | Create | Tests | Checklist |
| --- | --- | --- | --- | --- |
| P10.1 Scaffold + theme | arch §20.1–20.2, spec *Brand system* | `web/` (Vite React TS), `scripts/gen_tokens.mjs`, Tailwind config, fonts via `@font-face` from `assets/fonts` | `npm run lint:colors` (no hex in `src`) | CK-BRAND-04..06 |
| P10.2 API client + events | arch §20.3 | `src/api/*` | unit tests with MSW (mock service worker) | CK-UI-01 |
| P10.3 Shell + Login + Home | spec *Screens* | layout with header triangle-band divider, nav, theme toggle; `Login`, `Home` | Playwright `home.spec.ts` | CK-UI-02, CK-UI-03 |
| P10.4 Ideas board + map | spec *Screens*, arch §20.4 | `Ideas`, `IdeaCard`, dnd-kit columns, comments, votes, Draft with AI, Convert; `IdeasMap` | `ideas.spec.ts` | CK-UI-04..07 |
| P10.5 Project + Storyboard | spec *Screens* | `Project` (film-strip progress, estimate, Build), `Storyboard` (scene list, segment editor, fact picker, lint panel, word-budget meter, YAML view, Reel tab) | `storyboard.spec.ts` | CK-UI-08..11 |
| P10.6 Voice Lab + Preview | spec *Screens* | `VoiceLab`, `Preview` (safe-zone overlay) | `voice.spec.ts` | CK-UI-12, CK-UI-13 |
| P10.7 Review | arch §20.3 Player, §16.3 | `Review` (Player, frame comments with region, compare, caption edit, approve with played-through) | `review.spec.ts` | CK-UI-14..17 |
| P10.8 Queue + GPUs + Facts + Publish + Settings | spec *Screens* | remaining screens | `queue.spec.ts`, `publish.spec.ts`, `settings.spec.ts` | CK-UI-18..22 |
| P10.9 Responsive + a11y + screenshots | spec *Quality bar* | phone layouts for Ideas and Review; focus rings; screenshot tests in both themes | `visual.spec.ts` | CK-UI-23..25 |

Playwright flow (Reference, `web/tests/flow.spec.ts`):

```ts
import { test, expect } from "@playwright/test";
test("idea to published bundle (draft cannot publish)", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Name").fill("owner"); await page.getByLabel("Password").fill("pw");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("link", { name: "Ideas" }).click();
  await page.getByRole("button", { name: "New idea" }).click();
  await page.getByLabel("Title").fill("How tokens work"); await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("How tokens work")).toBeVisible();
  await page.getByText("How tokens work").click();
  await page.getByRole("button", { name: "Vote" }).click();
  await page.getByRole("button", { name: "Convert to project" }).click();
  await expect(page).toHaveURL(/\/p\//);
  await page.getByRole("button", { name: "Build" }).click();
  await page.getByLabel("Reels (9:16)").check();
  await page.getByRole("button", { name: "Start build" }).click();
  await expect(page.getByTestId("film-strip")).toHaveAttribute("data-state", "done", { timeout: 300_000 });
  await page.getByRole("link", { name: "Review" }).click();
  await expect(page.getByRole("button", { name: "Approve bundle" })).toBeDisabled();   // draft build
  await expect(page.getByText("Draft build")).toBeVisible();
});
```

**Run:** `node scripts/gen_tokens.mjs && cd web && npm run build && npx playwright test`

---

## 13. Phase 11 — Real providers (needs owner go-ahead)

Stop here and ask the owner before starting. Then:

| Task | Read | Create | Tests | Checklist |
| --- | --- | --- | --- | --- |
| P11.1 Provider environments | dual §5.3, spec *Environments* | `docs/providers.md`, `docs/gpu.md` with exact install commands used | `sutramotion doctor` shows envs | CK-PRV-01 |
| P11.2 Qwen3-TTS worker | spec *Audio engine*, dual §8.3 | `providers/tts/qwen_worker.py` | `pytest -m provider_qwen3tts` | CK-PRV-02 |
| P11.3 Chatterbox worker | same | `providers/tts/chatterbox_worker.py` | `-m provider_chatterbox` | CK-PRV-03 |
| P11.4 WhisperX worker | arch §11.3 | complete `providers/align/whisperx_worker.py` | `-m provider_whisperx` | CK-PRV-04 |
| P11.5 Rhubarb | arch §15.1 | complete `providers/lipsync/rhubarb.py` | `-m provider_rhubarb` | CK-PRV-05 |
| P11.6 LLM drafter | spec *Script drafting*, dual §10 | `providers/llm/openai_compat.py`, managed `llama-server` launcher | `-m provider_llm` | CK-PRV-06, CK-GPU-15 |
| P11.7 Vision critic | spec *Quality gates* | `providers/critic/vision_llm.py` (flags only) | `-m provider_critic` | CK-PRV-07 |
| P11.8 Bake-off | spec *Voice bake-off* | `services/bakeoff.py`, Voice Lab blind mode | manual | CK-PRV-08 |
| P11.9 GPU bench | dual §14 | `gpu/bench.py` | owner runs steps 1–4 | CK-GPU-18 |

Qwen3-TTS environment (Sketch; confirm the ROCm PyTorch wheel index for the installed ROCm version first and record it):

```bash
uv venv .venv-tts-qwen --python 3.11
uv pip install --python .venv-tts-qwen torch torchaudio --index-url <ROCm wheel index for your ROCm version>
uv pip install --python .venv-tts-qwen -U qwen-tts soundfile
# Do not install flash-attn on ROCm unless verified; use attn_implementation="sdpa".
```

Qwen worker core (Sketch — follow the library's current README for exact arguments):

```python
from qwen_tts import Qwen3TTSModel
model = Qwen3TTSModel.from_pretrained("Qwen/Qwen3-TTS-12Hz-0.6B-Base", device_map=device, dtype=torch.bfloat16,
                                      attn_implementation="sdpa")
prompt = model.create_voice_clone_prompt(ref_audio=ref_wav_path, ref_text=ref_text)
wavs, sr = model.generate_voice_clone(text=[text], voice_clone_prompt=prompt, language="English")
```

LLM drafter request (Reference):

```python
from openai import OpenAI
from sutramotion.models.storyboard import Storyboard

def draft(base_url: str, model: str, system: str, user: str) -> Storyboard:
    client = OpenAI(base_url=base_url, api_key="local")
    schema = Storyboard.model_json_schema(by_alias=True)
    r = client.chat.completions.create(
        model=model, temperature=0.4,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        response_format={"type": "json_schema", "json_schema": {"name": "storyboard", "strict": True, "schema": schema}},
    )
    text = r.choices[0].message.content or ""
    text = text.split("</think>")[-1]               # strip reasoning if the model emitted any
    return Storyboard.model_validate_json(text)
```

---

## 14. Milestone M1 — First production test (with the owner)

Checklist: CK-M1-01..07.

| Step | Who | Action | Evidence |
| --- | --- | --- | --- |
| 1 | Owner | Verify facts against the chosen checkpoint; set `status: approved` | `sutramotion check` shows no draft facts |
| 2 | Owner | Fill `private/denylist.txt` | privacy tests still pass |
| 3 | Owner | `sutramotion gpu list`, set UUIDs/roles in `config/gpu.yaml`, add claim calls to the training launcher | GPU panel shows both cards |
| 4 | Owner | `sutramotion gpu calibrate`; bench steps 1–3 | `config/gpu_bench.json` |
| 5 | Owner | Record `ref.wav`, `ref.txt`, `consent.md`; run bake-off; choose provider | bake-off scores |
| 6 | Owner | Replace placeholder rig and logo SVGs; set `approved: true` in `rig.yaml` | `sutramotion avatar check` ok |
| 7 | Producer | Build the 30-second scene (presenter + `TransformerStack`) in both formats; accept takes | build class = release |
| 8 | Reviewer | Review both formats; approve bundles | approvals recorded |
| 9 | Producer | Publish | `output/publish/<date>/<format>/SHA256SUMS` |

## 15. Milestone M2 — Full explainer

Write the 85-second script and the Reel cut from `spec.md` → *First video storyboard*, then repeat M1 steps 7–9.

---

## 16. Tips for smaller coding models

- Work one task at a time; keep only the referenced sections in context.
- Before editing a file, re-read it; never rewrite a file from memory.
- When a reference snippet uses a helper not yet written (e.g. `thumb_spec`), create a minimal version in the same task and
  add a `TODO(P7.6)` comment naming the task that completes it.
- Prefer small pure functions with tests over large classes.
- When a test fails, print the exact command and the last 40 lines of output into `PROGRESS.md` before changing code.
- Never weaken a test to make it pass; if the spec seems wrong, record it in `DECISIONS.md` and ask.

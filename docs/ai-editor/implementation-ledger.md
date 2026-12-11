# Implementation ledger

| Stage | Checkpoint |
| --- | --- |
| Baseline and contracts | Clean `1d02af4` starting revision. Auth, jobs, media, model gateway and production entry points checked. [Baseline](baseline.md) |
| Editor core | Separate route and ownership, optimistic revisions, review notes, typed operations, bounded resumable imports, shared worker, range previews, and checked CPU export. |
| Browser editor | Home navigation, real upload/edit/preview/export, revision diff and restore, rule plans, frame notes and keyboard seek verified. Mobile layout checked. |
| Analysis and provider adapters | Silent motion analysis and beat evidence exercise real sources. CSV and GPX alignment, local transcript contracts, bounded text proposals and opt-in vision are implemented. Live ASR and model calls require provisioned software and checkpoints. |
| Upstream audit and interchange | Ten pinned source audits, 252 primary rows, eight reviewed skill mappings, native OTIO packaging/import and optional restricted MLT. Independent OTIO, MLT and Kdenlive checks require those tools. |
| Verification | Real outputs, browser observation, baseline issues and test records are in [verification](verification.md). |

## Remaining implementation

- The exact FFmpeg Skill contract and MCP transport, local HyperFrames and Remotion adapters, and complete renderer and style parity remain open. Existing scene renderers provide related local workflows. The editor can ingest their exported files through the media picker.
- Dedicated workflow coverage remains incomplete for speech-aware short selection, speaker and cursor tracking, style recipes and reference analysis, higher-order timeline effects, source proxies, waveform display, and editing-generated scene handoff.
- FPV analysis uses frame evidence and heuristics. Managed DJI embedded data and Blackbox decoding, Gyroflow runs, cross-flight assemblies, automatic optical stabilization, telemetry overlays and beat-synchronized editing still require implementation.
- Network intake needs enforced egress restrictions before enabling yt-dlp. MotionClone requires a reviewed license, runtime and checkpoint. Reviewed registry metadata is searchable. Installer, updater, quarantine controls and renderer bake-off remain open.
- Editorial review scoring, face-safe layout analysis, speech intelligibility, and policy-driven black frames or silence gates remain open. The current renderer verifies decoded output, timestamps and audio clipping. Synthetic fixtures cover the basic browser and CPU cases.

## Changed files

- Studio integration includes `sutramotion/api/app.py`, `sutramotion/api/routes/ai_editor.py`, `sutramotion/api/routes/api.py`, `sutramotion/cli.py`, `sutramotion/db/schema.sql`, `sutramotion/jobs/queue.py`, and `sutramotion/services/dashboard.py`.
- The editor package under `sutramotion/services/ai_editor/` includes `__init__.py`, `analysis.py`, `benchmark.py`, `catalog.py`, `cli.py`, `director.py`, `interchange.py`, `jobs.py`, `media.py`, `mlt.py`, `operations.py`, `render.py`, `speech.py`, `store.py`, `telemetry.py`, `timeline.py`, and `vision.py`.
- Shared compatibility and tooling changes include `sutramotion/media/probe.py`, `sutramotion/media/loudness.py`, `sutramotion/services/builds.py`, `sutramotion/gpu/training.py`, `scripts/check_gpu_boundary.sh`, and `pyproject.toml`.
- Browser files are `web/ai-editor.html`, `web/ai-editor.css`, `web/ai-editor.js`, `web/app.js`, and `web/index.html`.
- Tests are `tests/test_ai_editor.py`, `tests/test_ai_editor_analysis.py`, `tests/test_ai_editor_catalog.py`, `tests/test_ai_editor_interchange.py`, `tests/test_ai_editor_mlt.py`, and `tests/test_workflow_regressions.py`.
- Documentation includes `README.md`, `DECISIONS.md`, `PROGRESS.md`, `docs/providers.md`, `Reference_doc/checklist.md`, and the editor package under `docs/ai-editor/`. The editor package contains `architecture.md`, `baseline.md`, `benchmarks.md`, `dependency-license-manifest.json`, `examples/timeline.json`, `implementation-ledger.md`, `setup.md`, `upstream-feature-matrix.json`, `upstream-matrix.md`, `usage.md`, and `verification.md`.

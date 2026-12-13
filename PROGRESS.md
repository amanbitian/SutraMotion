# Progress

## Initial implementation pass — 2026-11-22

- Read the complete reference set: spec, architecture, dual-GPU connection, plan, and verification checklist.
- Created a Python package/CLI/API scaffold, SQLite schema and idea service, local-first web studio screens, supplied brand asset copies, configuration examples, and starter projects.
- GPU state access and workers remain disabled. No app server, tests, provider setup, media render, GPU command, or training process was started.
- Verification status: **not run**. Checklist items remain unticked until their verification commands pass. The current implementation is a foundation/prototype and does not yet implement the full media engine, worker, secure auth, render pipeline, release workflow, or all routes.


## CPU implementation cross-check — 2026-11-22

- Added the missing FFmpeg runner and ffprobe helper; added model/compiler contract tests and a CPU encode/decode QC smoke test.
- Local HTTP dry run passed on 127.0.0.1: `/api/health`, `/`, `/web/app.js`, `/assets/emblem.png`, and `/openapi.json` returned 200; OpenAPI advertised 31 paths. Server was stopped after the check. No GPU hardware, driver, dual-GPU service, or training process was queried or started.
- `node --check web/app.js` passed. `.venv/bin/python -m pytest -q` passed (17 tests). `sutramotion check projects/fixture_demo --draft` wrote `plan.json` and `claims_report.md`. `scripts/check_gpu_boundary.sh` passed.
- `sutramotion doctor` correctly returned 6 because `espeak-ng` is absent. The CPU foreground build was attempted and stopped at that missing voice dependency before rendering. No completed output bundle is claimed.
- `ruff check sutramotion tests` remains failing with 207 style/import findings. `lint-imports` and the documented full feature suite are not present.
- Checklist evidence recorded for CK-CORE-04/05/09, CK-FACT-01, CK-ENG-01/06/07, and CK-JOB-02. All other checklist items remain open until verified; the application is not yet feature-complete.

## Compiler safety follow-up

- Added unknown cue rejection, nested template parameter text scanning, correct percentage matching, public visibility checks for comparison claims, and draft classification for draft facts referenced only by template parameters.
- `.venv/bin/python -m pytest -q` passed 19 tests; after the final classification change the 10 affected compiler/privacy tests passed.
- These changes do not complete the remaining checklist items. GPU hardware and training services were not accessed.

## Worker recovery and local model inventory

- Implemented single-worker locking, restart recovery of running jobs, and protection against overwriting cancellation on completion. Restricted cancel and retry routes to producers and owners.
- `.venv/bin/python -m pytest -q` passed 21 tests. Cancellation still does not terminate an active subprocess, so the cancellation checklist item remains open.
- Inspected the user-supplied ComfyUI model directory without loading models. It contains diffusion weights, lip-sync repositories and a Chatterbox cache with an empty snapshot directory; this does not establish a usable TTS installation. No model was connected or executed.

## Local Kokoro CPU integration

- Added an isolated Kokoro CPU worker using the downloaded local model and voice, and selected it for the fixture project. The app core does not import PyTorch.
- A 2.7-second narration smoke test produced non-silent 48 kHz audio. A full fixture scene generated 238,400 samples across 149 frames with no warnings. The CPU test suite passed 21 tests.
- Qwen3-TTS, Chatterbox, WhisperX and the dual-GPU scheduler are not yet integrated or tested. No GPU discovery, calibration, device execution or training process access occurred.

## Build and configuration repair, 2026-11-26

- Both projects exported draft YouTube and Reel bundles in the workspace. The Reel cut drives the selected scenes, narration, captions, thumbnail, and manifest. Artifact folders are versioned.
- Scene timing uses segment-level gaps, local voice takes, optional forced alignment, and a compensated audio master. The CPU renderer includes an avatar overlay, branding clips, a draft mark, and burned Reel captions.
- The authenticated studio now shows actual projects, queue activity, takes, facts, and bundle media. Retakes queue on the worker. Publishing revalidates the approved format and hashes, and media access is confined to build artifacts and media cache files.
- eSpeak NG, Kokoro, both Qwen3-TTS sizes, Chatterbox, and WhisperX were checked on the CPU. Qwen tests used only synthetic reference audio. A synthetic recorded release completed a full approval and publish cycle in a temporary workspace.
- The scheduler configuration, claims, lock isolation and fallback were exercised with simulated devices. Live GPU scheduling stayed disabled. No physical GPU or training process was accessed during this repair.
- The current suite passes 25 tests. Full Manim rendering, physical ROCm calibration and benchmarks, managed GPU LLM/B-roll/critic, full browser acceptance, and real release approval remain open. The studio database exists. The owner account, production artwork, privacy terms, voice consent, and checkpoint evidence require real owner input.

### Checklist evidence

CK-SEC-04: FastAPI in-process regression → legitimate artifacts and byte ranges worked. Project YAML and a symlink escaping build/ returned 404.
CK-JOB-03: pytest tests/test_cpu_core.py -k restart → interrupted jobs requeue and completed node recorded state stays intact.
CK-CAP-02: CPU fixture and SutraMotion exports → captions.vtt generated alongside captions.srt in all four output folders.
CK-AV-02: sutramotion avatar check assets/avatar/placeholder_v1 → all 19 layers report 1024×1024 RGBA. The rig is unapproved.
CK-QC-01: CPU builds of fixture_demo and sutramotion_intro → codec, size, fps, pixel format and audio rate passed on all four exports.
CK-QC-02: CPU builds of fixture_demo and sutramotion_intro → complete FFmpeg decode passed on all four exports.
CK-QC-03: CPU builds of fixture_demo and sutramotion_intro → A/V sample difference within 1,024 for all four exports.
CK-QC-04: CPU builds of fixture_demo and sutramotion_intro → −14.10 to −14.21 LUFS and true peaks below −1 dBTP.
CK-QC-05: Independent SRT timestamp parsing on both projects and formats → non-overlapping blocks within actual video duration.
CK-E2E-03: run_build(sutramotion_intro, [youtube, reel]) → both drafts built successfully. Reel contains reel_hook_a and architecture_01 only.
CK-GPU-05: pytest tests/test_workflow_regressions.py -k dual_gpu → the simulated scheduler refused a second simultaneous lease on the same UUID.
CK-GPU-07: pytest tests/test_workflow_regressions.py -k dual_gpu → claimed card falls back to CPU while the other simulated card remains available.
CK-GPU-13: pytest tests/test_workflow_regressions.py -k dual_gpu → two simulated UUIDs can hold independent concurrent leases.
CK-PRV-02: Both local Qwen3-TTS CPU models synthesized speech using a temporary synthetic reference. Missing consent was rejected before starting a worker.
CK-PRV-04: WhisperX and local wav2vec2 CPU smoke test → five expected script words aligned with increasing 30 fps frame ranges.
CK-PRV-06: pytest tests/test_workflow_regressions.py -k local_drafter → model response schema sent, malformed response repaired, and production storyboard unchanged in a simulated local endpoint.
CK-PRV-03: sutramotion voice bakeoff --providers espeak,chatterbox → both CPU providers generated blind samples and a score sheet. Chatterbox remains limited to the bake-off.

Final checks for this pass: 26 automated tests passed, the JavaScript and Python sources passed syntax checks, and the GPU boundary check passed. The recorded checklist shows 25 of 190 items verified.

## SutraMotion branding and AMD encoders

- The active project, studio download, cover, metadata and public manifest now use SutraMotion Reel / SutraMotion YouTube. Earlier drafts were removed from the studio and preserved privately. A scan of active source and export text found no previous name.
- After the owner confirmed training had finished, the workstation identified the two discrete cards. UUID-pinned ROCm memory operations and a paired 36-frame VA-API test passed on both. The application built both formats for both projects using the assigned hardware encoders, with QC and checksum validation. The R9700 encodes YouTube and the RX 9070 XT encodes Reels.
- A paired application fixture verified overlapping format stages with temporary configuration. The live configuration remains in single-lane mode pending the sustained benchmark. Scene drawing, audio and filters still run on the CPU.
- CK-GPU-03: sutramotion gpu calibrate → each configured UUID exposed exactly one intended PCI device and completed a 64 KiB GPU memory check.
- Test suite: 27 passing, including format-specific VA-API command construction.

## AI Video Editor, 2026-12-12

- Added a routed local editor, resumable original imports, project-owned revisions, manual editing, CPU previews and draft exports, visual highlight proposals, and editable OTIO packaging. The real browser workflow produced a 1080×1920 H.264 output at 30 fps and played a rendered range preview.
- Verified silent highlights, a timed-caption short with synthetic audio, multitrack composition, and migration of a copy of the existing database. Isolated an explainer export stall to 192 kb/s AAC with a mono PCM master in the Windows FFmpeg 9.1 build. Windows explainer export and peak recovery use 160 kb/s for mono masters. Windows claim publication also uses an exclusive rename in the destination directory.
- Repository-wide verification finished with 170 passed and 2 optional skips. The final editor-focused run finished with 32 passed and 2 optional skips, including later rotated VFR and disguised playlist coverage.
- Recorded the ten upstream sources and remaining gaps. Live provider, AMD, Kdenlive and optional model evidence is tracked separately. See [verification](docs/ai-editor/verification.md) and the [implementation ledger](docs/ai-editor/implementation-ledger.md).

## AI Video Editor review follow-up

- Continued from `d054e65` with bounded director operations, vision reranking, linked ripple edits, linear audio and video fades, piecewise retiming, multi-source highlights and onset-aligned cuts. The test evidence includes actual FFmpeg exports and simulated model responses.
- Added opt-in Linux VAAPI through the configured lease service and verified actual CPU fallback renders. Added bounded final-export samples for dark or quiet ranges and structural timeline gaps.
- The final Windows repository suite passed 190 tests with two optional skips. See the [verification report](docs/ai-editor/verification.md) for the command and media evidence.
- Recorded the [remaining implementation and live verification checklist](docs/ai-editor/remaining.md) against the original brief and independent review.

## Real DJI editing and repair

- The supplied Mangalore footage passed chunked import, silent analysis, multi-source editing, CPU export and gap repair in an isolated workspace. The deliberate 800 ms gap was found from decoded evidence. The repair candidate kept the originals and saved revision intact. A separate 4K optical derivative passed full decoding.
- Added source keep/reject ranges, cross-source duplicate evidence, Blackbox CSV timing, measured telemetry overlays, an optional independent output critic, and local review and stabilization jobs. The real-flight run had no paired log or live critic. See the [FPV evidence and usage](docs/ai-editor/fpv-workflow.md) and [remaining checklist](docs/ai-editor/remaining.md).
- Adapted per-clip SDR brightness, contrast and saturation in the FFmpeg render and preview paths. Matching Mangalore exports decoded fully with identical timing and changed color samples. The updated feature matrix records the subset and the open upstream contract. See [verification](docs/ai-editor/verification.md) and the [upstream audit](docs/ai-editor/upstream-matrix.md).

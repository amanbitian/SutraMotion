# Implementation ledger

## HyperFrames Phase 1

| Checkpoint | Implementation |
| --- | --- |
| Revision contract | Typed graphics extend a render request. The compiler reads the same immutable timeline and project originals as the existing worker. |
| Renderer | Pinned producer runs inside a bounded, network-disabled Linux container. Preview, export, single-frame capture, and alpha intermediates use the same compiler. |
| Editor integration | Verified runtime capability, existing preview and export controls, queue progress, cancellation, retry, media verification and checksum cache. |
| Setup and evidence | See [HyperFrames Phase 1](hyperframes.md) and the pinned dependency manifest. |

## Real DJI and FPV follow-up

| Work item | Checkpoint |
| --- | --- |
| Real source ingest | Two supplied 4K silent DJI originals went through chunked import, analysis, multi-source selection and local CPU export. The editor reports recognized DJI data tracks separately from a decoded gyro result. |
| Review and repair | Review jobs verify baseline integrity, protect authored and locked items, and test a single bounded gap repair. The actual Mangalore test revision used a deliberate 800 ms gap. The job returned a separate playable candidate. Applying it requires the same saved revision. |
| Independent output critic | The optional critic consumes decoded final-export samples through a separately configured model. It validates returned frame IDs and records their output timestamps. The simulated gateway regression uses actual frame extraction. Live provider verification remains open. |
| Optical stabilization | Native `vidstab` creates a derived asset and keeps roll. A real 5.572-second 4K Mangalore clip passed full decode and the editor worker registered the verified derivative against its original asset. Gyroflow remains unavailable under the tested CPU-only setup. |
| Flight constraints and telemetry | Rules preserve requested keep and reject ranges across sources and report likely repeated sample signatures. Viewer CSV, exported measurements and GPX support private alignment and editable readouts. Recorded-field tests used synthetic paired logs; the Mangalore folder did not supply a matching log. |
| FFmpeg color adjustments | The clip inspector and `set_grade` apply bounded brightness, contrast and saturation. The FFmpeg path grades preview and final frames with compositing alpha intact. The Mangalore comparison measured changed pixels at identical output timing. SutraMotion OTIO round-trips the adjustments in metadata and flags external portability. |

See [FPV use and evidence](fpv-workflow.md) and the [current remaining checklist](remaining.md).

## Second pass from `d054e65`

| Review finding | Code and evidence |
| --- | --- |
| Director only handled trims | `director.model_plan` runs bounded typed edit steps on a private timeline. Accepted tool results feed the next step. The operation catalog covers source insertion, tracks, captions, markers, gain, crop, speed, fades and ripple edits. Scope, project source IDs, source timing and locks go through the existing edit validator. `test_director_runs_multiple_typed_operations_on_draft` and `test_director_rejects_unknown_ids_and_repairs_in_scope` exercise the tool contract with simulated gateway replies. |
| Vision rendered an appendix to the report | `vision.observe` samples rules-selected and alternative source ranges with real FFmpeg-decoded frames. `analysis.apply_vision` scores validated observations, reselects ranges and preserves pinned, rejected and ordered ranges. `test_ai_editor_vision.py` exercises selection reversal, decode fallback and bounded observations. Jobs consume the returned selections. |
| A trim opened a gap | `operations.apply` exposes `ripple_trim` and `ripple_delete`. Cross-cut media splits by source time, later items move, captions and markers respond to the same edit, and locked tracks reject affected edits atomically. `test_ripple_trim_shifts_and_splits_linked_tracks` reproduces the ten-to-eight-second case. |
| One source and beat analysis only | The job filters project-owned video IDs, assembles up to four sources against one output budget, and optionally snaps eligible internal cuts back to local onsets within 180 ms. The output maps final source and timeline time. `test_multiflight_rules_plan_and_soundtrack_render` renders and decodes an actual multi-source MP4 with audio. |
| Editor hardware encoding missing | `gpu/editor_video.py` and the final FFmpeg job use the existing calibrated video assignments and training-aware leases. CPU remains the default. `test_ai_editor_amd.py` exercises simulated lease decisions and actual CPU MP4 fallback. Live AMD and Windows AMF verification remain open. |
| Sparse output review | `assurance.inspect_output` samples the final file, records dark and quiet intervals with the inspected windows, and flags structural timeline gaps. `test_export_sampling_reports_real_black_and_quiet_ranges` uses a decoded black and silent fixture. Findings are available in the manifest and job view. |

The [remaining checklist](remaining.md) separates open implementation from live verification and links to the per-feature audit.

## Initial delivery

| Stage | Checkpoint |
| --- | --- |
| Baseline and contracts | Clean `1d02af4` starting revision. Auth, jobs, media, model gateway and production entry points checked. [Baseline](baseline.md) |
| Editor core | Separate route and ownership, optimistic revisions, review notes, typed operations, bounded resumable imports, shared worker, range previews, and checked CPU export. |
| Browser editor | Home navigation, real upload/edit/preview/export, revision diff and restore, rule plans, frame notes and keyboard seek verified. Mobile layout checked. |
| Analysis and provider adapters | Silent motion analysis and beat evidence exercise real sources. CSV and GPX alignment, local transcript contracts, bounded text proposals and opt-in vision are implemented. Live ASR and model calls require provisioned software and checkpoints. |
| Upstream audit and interchange | Ten pinned source audits, 252 primary rows, eight reviewed skill mappings, native OTIO packaging/import and optional restricted MLT. Independent OTIO, MLT and Kdenlive checks require those tools. |
| Verification | Real outputs, browser observation, baseline issues and test records are in [verification](verification.md). |
| HyperFrames live preview | The shared compiler, browser monitor, editing proxies, and measured preview/export comparison are in [Phase 2](live-preview.md). |
| Object-level editing | Stable selection, gesture and inspector edits, bounded director proposals, revision review, and real browser and export fixtures are in [Phase 3](object-editing.md). |
| Advanced motion | Versioned keyframes, a shared frame evaluator, a reviewed component registry, native intermediates and export evidence are in [Phase 4](advanced-motion.md). |
| Executable editing skills | Data-only manifests, an existing-worker execution path, private live drafts, reviewed package lifecycle, authorized reference builder and versioned editorial feedback are in [Phase 5](executable-skills.md). |
| Real-footage verification and Presenter handover | The local provider workflow and deployment selector fix are in [Phase 6](phase6-verification.md). |
| DJI title and edge attribution | The approved revision, source comparison and renderer control are in [Phase 7](phase7-dji-edit.md). |
| DJI title entrance | The frame-by-frame inspection, grouped fade and local review are in [Phase 8](phase8-dji-entrance.md). |

## Remaining implementation

- The exact FFmpeg Skill contract and MCP transport, a local Remotion adapter, and complete renderer and style parity remain open. The [HyperFrames Phase 1](hyperframes.md) adapter is available for its supported subset.
- Dedicated workflow coverage remains incomplete for speech-aware short selection, speaker and cursor tracking, style recipes and reference analysis, higher-order timeline effects, waveform display, and editing-generated scene handoff.
- FPV analysis uses frame evidence and heuristics. Embedded DJI gyro and binary Blackbox decoding, Gyroflow runs, robust maneuver recognition, and musical phrase synchronization still require implementation. Optical stabilization and optional overlays from exported logs are available.
- Network intake needs enforced egress restrictions before enabling yt-dlp. MotionClone requires a reviewed license, runtime and checkpoint. Reviewed registry metadata is searchable. Installer, updater, quarantine controls and renderer bake-off remain open.
- Editorial review scoring, face-safe layout analysis, speech intelligibility, and policy-driven hard gates remain open. The current renderer verifies decoded output, timestamps and audio clipping, and samples dark or quiet intervals for review.

## Changed files

- Studio integration includes `sutramotion/api/app.py`, `sutramotion/api/routes/ai_editor.py`, `sutramotion/api/routes/api.py`, `sutramotion/cli.py`, `sutramotion/db/schema.sql`, `sutramotion/jobs/queue.py`, and `sutramotion/services/dashboard.py`.
- The editor package under `sutramotion/services/ai_editor/` includes `__init__.py`, `analysis.py`, `assurance.py`, `benchmark.py`, `catalog.py`, `cli.py`, `director.py`, `interchange.py`, `jobs.py`, `media.py`, `mlt.py`, `operations.py`, `render.py`, `speech.py`, `store.py`, `telemetry.py`, `timeline.py`, and `vision.py`. The second pass adds `sutramotion/gpu/editor_video.py` and extends the shared `sutramotion/gpu/video_encode.py`.
- Shared compatibility and tooling changes include `sutramotion/media/probe.py`, `sutramotion/media/loudness.py`, `sutramotion/services/builds.py`, `sutramotion/gpu/training.py`, `scripts/check_gpu_boundary.sh`, and `pyproject.toml`.
- Browser files are `web/ai-editor.html`, `web/ai-editor.css`, `web/ai-editor.js`, `web/app.js`, and `web/index.html`.
- Tests are `tests/test_ai_editor.py`, `tests/test_ai_editor_analysis.py`, `tests/test_ai_editor_amd.py`, `tests/test_ai_editor_assurance.py`, `tests/test_ai_editor_catalog.py`, `tests/test_ai_editor_fades.py`, `tests/test_ai_editor_interchange.py`, `tests/test_ai_editor_mlt.py`, `tests/test_ai_editor_vision.py`, and `tests/test_workflow_regressions.py`.
- Documentation includes `README.md`, `DECISIONS.md`, `PROGRESS.md`, `docs/providers.md`, `Reference_doc/checklist.md`, and the editor package under `docs/ai-editor/`. The editor package contains `architecture.md`, `baseline.md`, `benchmarks.md`, `dependency-license-manifest.json`, `examples/timeline.json`, `implementation-ledger.md`, `remaining.md`, `setup.md`, `upstream-feature-matrix.json`, `upstream-matrix.md`, `usage.md`, and `verification.md`.

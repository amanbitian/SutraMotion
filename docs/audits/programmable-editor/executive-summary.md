# Independent audit: five programmable editor phases

**Audit date:** 2026-12-13 (Asia/Kolkata)  
**Scope:** working tree against committed `3638d30`; audit-only changes are in this directory.  
**Disposition:** not production-ready. Phase-level fixture evidence is substantial, but this run cannot reproduce the container-backed renderer because Docker's Linux engine is inaccessible. Current full and focused test results are still running at report creation; see `integration-test-report.md` for recorded outcomes when finalized.

## Scores (provisional evidence-weighted)

| Phase | Score | Readiness | Verdict |
|---|---:|---|---|
| 1 HyperFrames | 66/100 | Significant gaps | Complete with verification limitations |
| 2 Live preview | 78/100 | Functional but incomplete | Complete with verification limitations |
| 3 Object editing | 72/100 | Functional but incomplete | Complete with verification limitations |
| 4 Motion graphics | 70/100 | Functional but incomplete | Partially complete |
| 5 Editing skills | 68/100 | Significant gaps | Partially complete |
| Combined system | 71/100 (unweighted mean) | Not production-ready | Do not approve real production editing yet |

Scores credit reviewed source/tests and earlier recorded fixture results, discount unrepeatable claims, and deny “verified” status to live provider, GPU, production-scale, or container checks that cannot be repeated here. Mandatory gates override the mean: isolated HyperFrames execution, production-scale/performance evidence, live model integration, and full regression status remain open.

## Evidence snapshot

- Commit: `3638d30` (`yo`), branch `main`, matching `origin/main`. Working tree already contained extensive user changes before this audit. No source edits were made.
- Earlier stable baseline: `3638d30` is the first phase-specific implementation baseline identified by the ledger; no separate pre-five-phase commit was found. Existing ledger says original AI editor baseline `d054e65`.
- Phase docs record successful fixture MP4 generation, full decode, browser parity samples, object operations, motion and skill proofs. They also record an existing Presenter handover failure, missing provider/hardware/OS runs, and product gaps.
- Current host: Windows, Node 26.12.1, FFmpeg/FFprobe 9.1, Docker CLI 29.9.3. Docker API pipe access denied. No production database was opened or migrated by this audit.
- Static verification: Python compile, selected JavaScript syntax checks and `git diff --check` passed. Focused Ruff reported 3 import-order errors in `jobs.py`.
- Current tests: default suite 33 passed/9 skipped; focused phase suite 257 passed/11 skipped/1 failed; explicitly enabled browser/API suite 24 passed/4 skipped; standalone Chromium suite 10 passed/4 skipped. The Presenter failure reproduced at baseline. Docker/live-model checks were blocked or unavailable.

## Critical findings

1. **P1, reproducibility blocker:** the primary HyperFrames rendering test depends on a Linux container, but this session cannot access Docker. The advertised renderer is therefore not live-verified in this audit environment.
2. **P2, pre-existing test mismatch:** the Presenter GPU handover test fails on both the current worktree and isolated committed baseline `3638d30` with the same extra `/api/bootstrap` call. It is not a regression from these phases, but remains a failing suite item that should be reconciled with intended gateway behavior.
3. **P1, scope incomplete:** Phase docs explicitly list unsupported keyframe/effect, speech-aware, tracking, lifecycle, renderer parity and production-scale workflows. Phase 4 and 5 are not feature-complete against the user's full checklist.
4. **P2, assurance gap:** previously reported measurements use synthetic short fixtures; no repeated p50/p95 production-like workload benchmark is evidenced for 30s/60s/5m/10m or multiple 4K inputs.

The attached 27-row matrix contains 12 `VERIFIED_WORKING`, 9 `IMPLEMENTED_NOT_LIVE_VERIFIED`, 4 `BLOCKED_ENVIRONMENT`, 1 `PARTIALLY_IMPLEMENTED`, and 1 `MISSING`. It is a representative cross-phase gate matrix, not a complete decomposition of every bullet in the longer source brief.

## Regression answers

The inspected diff is additive for the new editor tables/routes and mostly preserves existing rendering defaults (FFmpeg CPU remains default). It does touch shared `app.js`, `styles.css`, `anime.js`, `cinematic.js`, `builds.py`, `drafting.py`, GPU gateway, queue/cancellation, and Three.js rendering. Therefore feature removal, default parity, AMD/GPU isolation, existing API compatibility, and all project migration claims cannot be certified from diff review alone. No actual data loss was observed; no production DB was touched. Rollback is documented but safe disabling must be exercised on an isolated copy before approval.

## Required next steps

See `prioritized-fix-roadmap.md`. Minimum release gates: run the complete suite with the container runtime available; document/resolve the baseline Presenter test mismatch; run live Dual GPU model and scheduler boundary tests; run the full UI regression matrix; measure production-like workloads; and complete isolated migration/rollback and security tests.

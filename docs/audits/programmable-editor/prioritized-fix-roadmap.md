# Prioritized fix roadmap

## P0 — release blockers / safety

1. Document/resolve the Presenter handover test mismatch (extra bootstrap call); it reproduces at `3638d30`, so keep it distinct from phase regressions.
2. Add an available Linux CI runner with Docker to build the pinned image, execute adversarial sandbox tests, render MP4/alpha/range artifacts and run full decode/cancellation/cache checks.
3. Test copied database migration and rollback with row-level snapshots and `quick_check`; prove feature disable and legacy project reopen/render.
4. Verify project/asset/job/skill authorization, CSRF, traversal, hostile SVG and malicious media using isolated fixtures. Fix any confirmed issue before release.

## P1 — missing required functionality / live evidence

1. Run all eleven object-editing prompts through configured authorized Dual GPU gateway; record tool input/output, revision, tokens, latency, retries and untouched-object diff.
2. Complete Phase 4 property/ease/transition parity and Phase 5 lifecycle/upstream coverage or explicitly gate unsupported UI controls.
3. Repeat browser end-to-end controls and all old studio workflows with current branch and inspect network requests/job records.
4. Run GPU lease/training-protection tests on approved host, both GPU lanes and CPU recovery; distinguish simulated from hardware results.

## P2 — quality and performance

1. Benchmark fixed 30s, 60s, 5m, 10m and multi-4K workloads with 20+ repetitions, p50/p95 and resource telemetry against baseline.
2. Add cache invalidation and cancellation cleanup stress tests; test browser 1080p/4K proxy behavior and full-resolution export.
3. Fix Ruff import-order findings in `jobs.py` after audit approval and rerun lint (do not alter source as part of this audit).

## P3 — optional enhancements

Finish remaining product items already listed in `docs/ai-editor/remaining.md`: Remotion, generalized transition library, speech-aware workflows, automatic reframing, broader telemetry, renderer bake-off and additional skill presets. Keep these feature-gated and make unsupported actions explicit.

**Dependency order:** P0 baseline/regression + container/runtime + data/security gates; then P1 live integration and browser parity; then P2 measurement; then P3 breadth.

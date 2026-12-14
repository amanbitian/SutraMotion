# Architecture review

## Baseline and change scope

`HEAD` is `3638d30` (`yo`), matching `origin/main`. Initial worktree was dirty before audit: 35 tracked files modified plus numerous untracked phase modules, tests, scripts, assets and docs. The audit preserved all of it. The implementation ledger identifies `d054e65` as an earlier AI editor baseline; there is no distinct clean commit immediately preceding the five phases. Consequently phase attribution is working-tree delta against `3638d30`, while older editor work is already in HEAD.

The diff is broad: shared worker cancellation/queue, GPU gateway, API route registration and response helpers, SQLite schema, Three.js scene renderer, gallery and existing `app.js`, `anime.js`, `cinematic.js`, and CSS. Main additive boundaries are `services/ai_editor/{hyperframes,live,objects,motion,skill_*}`, API routes, versioned composition metadata, editor UI modules and tests.

## Data and execution flow

Canonical persisted timeline/revisions are in the existing editor store. Live preview projects the saved revision into browser layers; editing saves optimistic revisions. Worker jobs handle proxy, preview/export, object proposals and skill runs. HyperFrames compiles trusted templates and invokes a pinned producer in a bounded container; FFmpeg remains the default backend. Motion metadata is versioned inside composition revisions. Skills are data manifests, validated, stored/versioned and pinned; execution creates private drafts and routes through the existing worker.

This is additive in design, but the two renderers (browser projection/FFmpeg and HyperFrames) and native Three.js intermediate path create parity boundaries that need continuing differential tests. A project may carry newly versioned metadata that older code cannot interpret; rollback instructions explicitly recommend restoring a compatible revision.

## Strengths observed

- Optimistic revision checks, project-owned assets, typed contracts, scoped edit proposals and existing shared worker integration.
- HyperFrames templates avoid arbitrary user JavaScript; the container recipe uses non-root execution, read-only inputs, resource bounds and no network.
- Skills are validated data, with quarantine/review/pin lifecycle rather than executing imported package code.
- Motion contracts bound count/range/property values; output validation and checksum cache are integrated.

## Risks / open decisions

- The Docker engine is inaccessible here; no independent inspection of effective runtime mount/network/limit configuration or actual output was possible in this run.
- Browser preview executes trusted local UI code with source media served by the existing app; production CSP, authentication/CSRF, cross-project denial and hostile SVG/media cases need explicit end-to-end probes.
- `app.js` and shared rendering/GPU code were modified, so a dedicated old-workflow behavior diff is required, beyond checking routes still exist.
- `skills` provide editorial memory and optional gateway prompts, but live model invocation is not the same as local rule editing and must be separately identified in status reporting.
- Windows-only execution evidence does not establish Linux worker parity.

## Compatibility conclusion

Database changes appear additive in `schema.sql`; the phase docs report a copied database migration and quick check. This audit did not rerun that migration due to time and did not access production data. API compatibility and existing project rendering are **not independently verified**. See `backward-compatibility-report.md`.

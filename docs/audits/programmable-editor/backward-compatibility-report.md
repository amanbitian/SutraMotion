# Backward compatibility and regression report

## Evidence and limits

Committed baseline is `3638d30`; current working tree changed shared routes, UI entry points/styles, GPU gateway, queue/cancellation, Three.js renderer, build/drafting/explainer services and schema. New skill tables and route registration are additive. The phase documentation says an isolated copied SQLite database was migrated with record counts preserved and `PRAGMA quick_check`, and says legacy gallery/form payload checks passed. Those claims are not independently repeated in this audit.

## Required answers

1. **Removed features:** no deletion found in the current diff inventory; additions/modifications are broad enough that runtime preservation still requires regression coverage.
2. **Changed defaults:** phase docs say FFmpeg CPU remains default and HyperFrames is opt-in after runtime verification. Diff review suggests new composition look behavior is gated, but every old style/renderer default has not been exhaustively compared.
3. **Existing projects broken:** no actual break observed; isolated old database/project open and render were not repeated here.
4. **Unintended renderer output changes:** unresolved. Shared `three_film` and `builds.py` changed; parity checks reportedly passed for selected fixtures, not all formats/styles.
5. **API contracts broken:** unresolved. Existing route smoke claims exist, but no complete OpenAPI contract comparison was run in this audit.
6. **Performance regressions:** unknown; no comparable baseline benchmark was run.
7. **GPU integration disturbed:** not established. Gateway changed and live hardware/training state was not queried. Existing simulated scheduler test evidence is not hardware evidence.
8. **Can new features be safely disabled:** docs describe disabling HyperFrames via local runtime record and fallback to FFmpeg. Rollback with new metadata recommends restoring compatible revisions. Safe disable/rollback was not exercised against a copied production-like database here.

## Release gate

Run old project revisions through Classic, Three.js, Programmable Motion, Presenter, Anime, Cinematic, Story and traditional editor workflows, compare payloads and output hashes/visual samples, and test schema upgrade/rollback on a database copy. The Presenter handover mismatch reproduces at baseline and is not attributed to this phase work.

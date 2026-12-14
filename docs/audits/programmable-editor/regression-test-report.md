# Regression test report

The repository diff touches shared user-facing workflows and renderer services, so tests must cover old and new routes.

Phase records claim legacy gallery identifiers/assets and form-payload parity, additive database migration on a copy, unchanged FFmpeg default, and selected real output comparisons. The Presenter handover test sees an extra `GET /api/bootstrap`; an isolated archive of `3638d30` reproduces the same failure (1 failed, 3 passed), so this is not a new regression. Another object-region browser fixture failed once historically and passed on rerun.

This audit did not run a live Studio browser or migrate a database copy. It started the complete pytest suite and a focused suite; final results belong in `integration-test-report.md`. Do not interpret old phase reports as success for this run.

Required manual regression set: every classic renderer and visual preset; Three.js, Programmable Motion, Presenter voice/TTS/lip sync, Anime, Cinematic, Story, traditional editor, FPV/multisource/audio analysis/stabilization, AMD encoders, histories, saved styles, galleries, GPU lease/training protection and worker restart/cancel. Use copied projects/database and preserve original media hashes.

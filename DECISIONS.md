# Decisions

- The workspace was empty except for the reference documents and brand images, so this pass creates the repository foundation.
- GPU access defaults to disabled: no device UUIDs, discovery command, scheduler polling, or automatic workers. This honors the active training constraint.
- The first UI is a dependency-free browser client so the workspace does not need package installation while the model is training. It persists local edits in browser storage; production multi-user persistence still needs the API/service integration.
- Example model values from the spec are all marked `draft`. They are not verified checkpoint facts and cannot be presented as approved.
- Supplied PNG logo assets are copied to `web/assets`; SVG tracing is deferred to designer artwork.

## AI Video Editor

- Use a separate browser route and project API with the existing session, CSRF and worker. Store originals on disk and use additive, project-owned SQLite tables for revisions and job evidence.
- Use integer millisecond source and timeline clocks with explicit output FPS. The canonical timeline drives the FFmpeg preview and final compiler and a restricted OTIO/MLT interchange path.
- Use local motion analysis by default. Scope the model director to typed proposals and require the user to apply them as a revision. Enable vision only through an explicitly verified local deployment.

# Decisions

- The workspace was empty except for the reference documents and brand images, so this pass creates the repository foundation.
- GPU access defaults to disabled: no device UUIDs, discovery command, scheduler polling, or automatic workers. This honors the active training constraint.
- The first UI is a dependency-free browser client so the workspace does not need package installation while the model is training. It persists local edits in browser storage; production multi-user persistence still needs the API/service integration.
- Example model values from the spec are all marked `draft`. They are not verified checkpoint facts and cannot be presented as approved.
- Supplied PNG logo assets are copied to `web/assets`; SVG tracing is deferred to designer artwork.

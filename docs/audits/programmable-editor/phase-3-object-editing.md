# Phase 3 — Object-level AI editing

The object contracts and endpoints are in `objects.py`, `motion_edits.py` and `api/routes/ai_editor.py`; the browser implementation is in `web/object-editor.js`. Source/docs describe individual layer selection and transforms, stable IDs, range/project scope, revision-bound private proposals, explicit apply/reject, history and undo. Picture footage is accurately represented as one layer rather than pixel-editable objects. Tests exercise locks, stale revisions, scope and invalid IDs. Prior docs report a real API/browser workflow with local rule edits and a test double for model responses.

The current Chromium/API object interaction fixture passed, including region selection and project edits; screenshots and operation trace are in `cache/programmable-editor-audit/object`. The actual Dual GPU Studio gateway and authorized live model were unavailable per phase ledger, so 11 example prompts and exact inference/token/tool metrics were not verified. Rule-based operations and simulated model response are not live inference. Nested selection and transformed region mapping remain higher-risk cases.

**Score:** 72/100. **Verdict:** complete with verification limitations; live AI remains unverified. Run live provider cases and prove no unrelated object mutation; run cross-project, stale, locked and filesystem attack probes against actual endpoints.

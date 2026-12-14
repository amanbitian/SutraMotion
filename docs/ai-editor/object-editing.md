# Object-level editing

Open **Live composition** in the AI Video Editor. Click a title, caption, graphic, imported image, or picture layer and the **Objects** inspector opens. Shift-click to add or remove objects from the selection. Use the layer buttons to choose overlapping or hidden layers. Drag the selection to move it, or use its resize and rotation handles. The property form exposes the same controls from the keyboard, plus text, fonts, colors, opacity, visibility, timing, locks, and layer order.

Use the **Edit scope** control before editing. **Selected objects** restricts changes to the current selection. **Selected time range** accepts objects entirely within the entered interval. **Project** enables composition-wide effects such as changing the background. Adding a new image uses an imported still from the same project. Grouping covers top-level authored graphics. Ungrouping an identity group preserves its children’s IDs and absolute timing. Reset a group’s styling, transform, and animation before ungrouping it.

Choose **Circle region** to pause and mark the current frame. When the mark intersects several layers, select the intended layers before requesting an edit. Type the correction and choose an editing profile. **Local rules** handles explicit percentage sizing, colors, side placement, animation delay and duplication offline. An explicitly enabled vision model can receive an attached frame image annotated with the selected region. Text-only requests send structured layer information with an explicit record of the evidence used.

The editor shows operations on a private working revision using the live player. Use **Show before**, **Show draft**, **Apply object edits**, or **Reject object edits** at the same playhead position. History, Undo and Redo use the existing revision service. The opt-in automatic apply checkbox applies the validated proposal for that request and creates an undoable revision. The app rejects a proposal if another edit has already advanced the project.

## Contracts

- Stable IDs come from the saved timeline and composition. The shared compiler exposes layer order, animation, transforms and asset dependencies. The editor reports normalized bounds from the live canvas and uses browser hit testing for transformed layers. A picture clip is editable as one composition object. Pixel-level objects and Three.js scene graphs inside flattened video remain outside this editor.
- Object inspection and patch requests are project-owned and revision-bound. The worker receives scoped object metadata only, plus the optional user-provided frame. IDs, asset references, locks and properties are checked before displaying a preview and checked again before committing. The gateway supplies JSON operations. Trusted renderer templates produce the HTML and media paths.
- Explicit range edits reject objects that straddle a selected boundary. Independent property keyframes inside a longer object remain unsupported. The supported animations are fade and rise with an optional delay. For presenter stacking, use a separately imported transparent still. A flattened presenter video is a single opaque layer.
- The `object-inspection` endpoint supports composition, visible frame, selection, individual object, and editable-property inspection. `object-proposals` queues a model proposal. `object-patch` validates, previews, commits, or discards a patch. Existing revision detail and restore routes provide comparison and undo. The private preview creates no video render job.
- The monitor, region mark, and frame-aware note take inspiration from the MIT-licensed Final Phase Lite implementation at `bf3114a`. SutraMotion implements those interactions with its own UI, project assets, typed operations and revisions. [Region interaction](https://github.com/Jadouminou/final-phase-lite/blob/bf3114a/public/app.js#L370) · [Frame-aware notes](https://github.com/Jadouminou/final-phase-lite/blob/bf3114a/lib/notes.mjs#L19) · [MIT license](https://github.com/Jadouminou/final-phase-lite/blob/bf3114a/LICENSE)

## Model configuration

Creative and Detailed use `SUTRAMOTION_EDITOR_CREATIVE_MODEL`; Fast uses `SUTRAMOTION_EDITOR_FAST_MODEL`. Both inherit the configured Dual GPU Studio model when their override is unset. For an explicitly attached image, set the existing `SUTRAMOTION_EDITOR_VISION_MODEL` to a gateway model that accepts images and structured responses. Requests use the same gateway, scheduler and the `editor-director` role as the existing director.

By default, Fast allows one round, 850 total output tokens and a 25-second deadline. Creative allows two rounds, 1,500 tokens and 50 seconds. Detailed allows three rounds, 2,300 tokens and 75 seconds. The worker checks its deadline before each call and uses a bounded gateway timeout. Override with `SUTRAMOTION_EDITOR_OBJECT_ROUNDS`, `SUTRAMOTION_EDITOR_OBJECT_TOKENS` and `SUTRAMOTION_EDITOR_OBJECT_SECONDS` within the supported bounds of 1–3, 300–3,000 and 5–90, respectively. Set the operation limit in the editor between 1 and 16. Optional frame images are part of the local job input. Use the regular job and database retention policies for those attachments.

## Verification and rollback

The acceptance fixture exercises relative title sizing and title color, lower-third movement, image/logo sizing, independent caption animation delay, background-only changes, duplication, stacking behind a transparent presenter, a range-local edit, and restoration of the original revision. It asserts unrelated layers remain unchanged and rejects foreign asset IDs, invalid values, stale revisions, locked edits, ambiguous selections, malformed model responses, and out-of-scope model proposals.

The browser test runs Chromium against the actual editor API, local worker and real project assets. It runs a natural-language request through the offline rules profile. A separate worker test supplies model responses through a test double. Browser coverage includes click and multi-select, resize, rejection, region disambiguation, before/after, commit, undo, redo, preserved playhead and zero export requests. The real HyperFrames test separately decodes its MP4, checks the exported layer records against the browser projection, and samples pixels inside and outside the presenter silhouette to verify occlusion. The installed Dual GPU Studio endpoint returned unavailable, with no model catalog, so live inference was unavailable in this run.

The full pytest run reported 237 passed, two skips, a region-gesture browser fixture failure, and the pre-existing Presenter handover failure. The corrected region test passed on rerun. The 11 existing Gallery, HyperFrames and Live Preview Chromium checks passed, including the 13-frame and six-edge Phase 2 parity comparison.

Run these checks from the existing Python environment with Node and Chromium installed and the optional HyperFrames runtime verified.

```powershell
$env:SUTRAMOTION_TEST_HYPERFRAMES = '1'
$env:SUTRAMOTION_OBJECT_BROWSER = '1'
$env:SUTRAMOTION_OBJECT_EVIDENCE = Join-Path $PWD '.pytest_cache/object-evidence'
python -m pytest -q tests/test_object_editor.py
```

Object editing adds optional composition metadata and a shared worker job kind. The database schema and original files stay intact. To roll back the application, drain or cancel pending object-proposal jobs before starting the older worker. Back up the database and assets. For projects with new object styles or authored image layers, restore a compatible Phase 2 revision from History before rolling back. Keep the newer backup to recover Phase 3 changes.

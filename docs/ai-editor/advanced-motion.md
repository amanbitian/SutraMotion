# Advanced animation and motion graphics

Open **AI Video Editor → Live composition → Motion**. Choose a layer and property, move the playhead, and add a key. The timeline’s **Motion** lane shares the edit ruler and zoom. Select a marker to edit its value, drag it to stage a new time, or copy it and paste at the playhead. The interpolation graph supports editable Bézier handles and numerical controls. **Retime keys** stretches the selected property track. Presets also accept the selection from the Objects inspector. Preview a change and apply or reject it in the revision review panel. Undo and Redo use the existing revision history.

## Animation contract

The optional **composition.motion** contract has its own version. Key times are absolute integer timeline milliseconds. The first value holds before the first key and the last value holds after the final key. Each key’s easing controls the segment to its right. Duplicate timestamps are rejected. For a hold segment, the new value takes effect at the next key. The live monitor and HyperFrames use the same evaluator at an explicit frame time. Random access and reverse evaluation use the same values as forward playback. Reverse playback seeks source frames with audio muted.

| Area | Supported |
| --- | --- |
| Layer animation | Position offsets, scale and rotation relative to the authored transform, opacity multiplier, sRGB color on supported graphics, anchor, inset crop, mask progress and component progress. |
| Interpolation | Linear, hold, ease-in, ease-out, ease-in-out, cubic Bézier and deterministic damped spring. Gain supports linear and hold so the FFmpeg and browser envelopes agree. |
| Effects | Ellipse, rounded and diamond masks, blend modes, shadows, brightness, saturation, bounded velocity blur, parallax, background color animation and a composition camera with pan, rotation and zoom. The velocity blur uses a bounded spatial filter. |
| Transitions | Cut, dissolve, fade through the underlying stage, slide, wipe, zoom, blur, push, mask reveal and geometric reveal. An overlap uses two active picture clips on separate tracks. Stack the incoming clip above the outgoing clip. The overlap starts at the incoming clip’s in-point and ends at the outgoing clip’s out-point. A cut joins adjacent clips with zero overlap. |
| Timing and audio | Approved word, narration, beat and event markers, measured cues from completed project transcription or onset jobs, beat-anchored transitions, source clip fades, gain keys and explicitly ranged ducking. Editing an input trim or speed can invalidate a measured cue until it is remapped. Estimated cues are displayed with their provenance and are ineligible for synchronization. |
| Transparent media | Reusable, verified transparent ProRes MOV intermediates through the existing HyperFrames intermediate API. Animated backgrounds require an opaque export. |

Audio gain multiplies the saved clip gain. Ducking applies a configurable multiplier with symmetric ramps on its interval. A measured cue must match the original job, asset, source timestamp and the current clip’s mapping. Word evidence comes from provider word timings. A segment-only transcript supplies no measured word cues.

## Components and engines

The versioned registry includes local previews, bounded input contracts and editor or native adapter capability information. Editable templates cover title and lower third, text and presenter callouts, subtitle emphasis, word reveal, kinetic text, graphics, timeline, panels, charts, route paths, diagrams, token groups and mathematical text. Chart and diagram labels and values come from supplied parameters. The **Load synthetic example** button is explicit, and its data serves as a fixture. A route is a schematic of its supplied coordinates.

The two-picture layout entries use existing picture-layer controls for split screen, picture-in-picture and screen-recording arrangements. The image overlay layout uses an imported still. Native 3D and procedural entries reuse the Three.js and Programmable Motion workflows. Import their completed video as a whole editable picture clip. The Motion inspector can register the declared engine against the imported file’s verified asset hash. The clip is still a rendered intermediate with a flattened scene graph.

| Existing subsystem | Phase 4 integration |
| --- | --- |
| HyperFrames | The current trusted HTML, CSS and SVG compiler renders motion and transitions. The isolated producer evaluates the same authored time function as the live monitor. |
| Three.js | The r180 canvas renderer keeps its existing scene styles and camera paths. The optional native turntable adds bounded bottle, device and case geometry with optional part separation. Other scenes use their existing settings. |
| Programmable Motion | Existing style versions, procedural components and Rapier integration keep their native workflow. Use a native export as an intermediate. |
| FFmpeg | Existing source editing, grading and final assembly remain available. HyperFrames uses the existing FFmpeg mix with the optional gain and duck envelopes. A revision containing editor-only motion requires HyperFrames for final video. |
| Cinematic and Anime | The existing classic film graphics, cinematic scenes, illustrated and hybrid anime pipelines retain their own authored timing and render entry points. Their exported assets can be imported for composition. |

Automated element tracking, editing a Three.js scene graph inside the 2D editor, and directional shutter blur are outside the verified capabilities. The editor accepts approved position keys and native asset intermediates for those workflows. Unsupported transition names and incompatible track, crop or mask combinations are rejected.

## Typed authoring and limits

Animation actions use the existing project-scoped object patch endpoint. Keyframe, interpolation, preset, component, transition, cue synchronization, camera, effect and duck edits are validated against the saved revision and layer locks before preview and again before commit. An AI request can supply an **Approved components** JSON array. The director may instantiate only those exact supplied component inputs. New measured cue claims and intermediate provenance require a human-authored patch.

The contract allows up to 80 tracks, 64 keys per track, 1,024 total keys, 32 layer effects, 16 transitions and 128 cues. Registry templates cap labels at 12, word reveals at 32 and route samples at 64. Compiled component geometry is reused through a bounded cache. The monitor reuses unchanged media nodes and the existing preview resolution, decoder limits and proxies. Native rendering keeps the existing device selection and worker paths. HyperFrames retains the isolated render slot, disk limits and verified output cache. Opening Motion does not enqueue a render.

## Verification

The fixture set includes an animated title, known-time kinetic typography, a synthetic quarterly chart, an architecture diagram, simultaneous layers, a dissolve, a transparent overlay, a composition camera and a timed word explanation. A separate native Three.js fixture generates a product turntable. The real browser workflow seeks forward and backward in arbitrary order, reverse-plays, edits a Bézier key, reviews the draft, copies and pastes, and undoes the committed edit. The rendered comparison checks six frames, chart bounds and dissolve colors. PCM measurements verify a 0.250 gain ratio against a 0.25 target and a 0.200 duck ratio against a 0.20 target. The independent alpha fixture verifies a decoded alpha channel.

On this workstation’s small fixture the browser opened and decoded its first frame in 478 ms, displayed a staged key update in 54 ms, and completed its tested seeks in roughly 8–24 ms. The isolated two-second, 25 fps export took 4.696 s and a verified cache hit took 0.086 s. A synthetic evaluator loop sampled 64 tracks with 1,024 keys over 360 timestamps at about 0.094 ms p95 on the tested Node runtime. The evaluator benchmark excludes browser drawing and media decoding. These measurements describe the fixture and current workstation.

The full regression run had 243 passes and two skips. The existing Presenter handover assertion failed because the gateway call sequence included an extra bootstrap request. The seven focused Phase 4 tests passed, including the real renderer and Chromium providers. The existing gallery, HyperFrames and live preview browser checks and the shared evaluator checks passed. The Phase 2 comparison also verified 13 frames and six audio edges.

From the project environment, use the following commands to regenerate the evidence.

~~~powershell
$env:SUTRAMOTION_TEST_HYPERFRAMES = '1'
$env:SUTRAMOTION_MOTION_BROWSER = '1'
$env:SUTRAMOTION_MOTION_THREE = '1'
$env:SUTRAMOTION_MOTION_EVIDENCE = Join-Path $PWD '.pytest_cache/phase4-evidence'
python -m pytest -q tests/test_advanced_motion.py
node --test tests/motion-evaluator.cjs
python -m scripts.verify_motion_parity $env:SUTRAMOTION_MOTION_EVIDENCE
~~~

## Rollback

Ordinary timelines serialize as before. To remove animation from a Phase 4 project, restore a compatible pre-motion revision in History. Before rolling back the application code, finish or cancel outstanding renders and back up the project database and media directory. A prior app can open a revision that contains only its supported composition fields. Keep the newer backup to recover motion tracks and reviewed components. Re-run the HyperFrames verification command after changing the renderer adapter revision.

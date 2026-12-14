# Executable editing skills

Open **AI Video Editor → Editing skills** in a project. Search or filter the versioned cards by workflow and renderer, compare two versions, favorite a skill, or open a precomputed sample. Browsing serves local static assets. The workflow catalog, saved styles, channel profiles, preset IDs, and existing export defaults keep their current schemas and entry points.

1. Choose the skill and project media, or enter a script. Set the desired duration and add approved labels, values, or a reviewed transcript if needed. A script alone creates an original editable graphic plate with estimated captions. Supply an audio asset for a music bed or source footage with narration for spoken audio.
2. Use **Manual** for explicit cuts, **Assisted** for a proposed cut and component plan, or **Autonomous** for a verified and automatically saved revision. Assisted and manual runs open a private draft. Preview it in the live monitor or render a verification MP4 before deciding. An intervening project change makes an older draft stale.
3. Apply the draft, select an object on the canvas, and request or make changes with the existing object editor. The live monitor can show these changes before a full export. Use the editor’s existing export action to deliver revisions made after the proof.

## Skill collection

| Skill | Proof path | Executable behavior and coverage |
| --- | --- | --- |
| Minimal Editorial | HyperFrames | Restrained titles and cuts with a presenter-friendly layout. Accepts supplied clips and a reviewed transcript. |
| Cinematic Dark | HyperFrames | High-contrast SDR treatment, title animation and a controlled composition push. Scene lighting stays in the source or the native studio. |
| Paper Physics | HyperFrames | Layered graphics and procedural spring motion. Physical paper simulation at scene level requires a rendered source from the appropriate engine. |
| Scientific Explainer | HyperFrames | Progressive diagrams and reviewed topic labels. Values and relationships come from the operator. |
| Financial Story | HyperFrames | Animated bars, labels and numerical components driven by supplied fixture data. |
| Software Demo | HyperFrames | Screen footage, callouts and approved architecture diagrams. Cursor-follow motion from the component catalog uses authored positions. Automatic cursor detection is open. |
| Podcast | HyperFrames | Multi-clip cuts, dialogue captions and restrained graphics. Automatic active-speaker detection and camera synchronization are open. |
| FPV Cinematic | HyperFrames | Measured source motion and optional music-onset alignment. Explicit translation-only stabilization is available for one compatible clip if the host provides vid.stab filters. |
| FPV Freestyle | FFmpeg | Motion-ranked cut candidates and energetic pacing. The worker preserves source rotation and reports heuristic observations. Reliable semantic maneuver recognition is open. |
| Whiteboard | HyperFrames | Progressive diagrams and authored captions. Reviewed source transcript timings can drive captions. |
| 3D Showcase | HyperFrames + optional Three.js | A local procedural Three.js turntable can become a source for an editable composition. Native geometry edits and arbitrary exploded scene imports are outside the editor integration. |
| Anime Story | HyperFrames | Handoff of approved character or scene media with authored dialogue timing and styled cuts. Generated character identity and lip synchronization require other workflows. |

Each bundled manifest identifies its implementation status and source dependencies. The runtime chooses a verified backend from the skill contract. Existing programmable motion and studio output can be used as project media. The executable registry never loads arbitrary third-party code or creates a new renderer.

## Builder, review, and memory

- The builder requires an owned reference or an existing project and explicit authorization. It samples palette, layout density and visual motion, measures shot and audio timing when possible, and uses structured caption and graphic metadata when available. Reference-video typography and transition classification are estimates. A builder job returns a reviewable original specification. Preview it with approved project media, refine the specification and explicitly save it. Reference frames and source designs are excluded from the package.
- Imported JSON starts in quarantine. Review the validated manifest, enable it, and explicitly pin the desired version on each project. **Pin version** also upgrades or rolls back that project. Export is available for reviewed packages. Duplicates get their own ID, and saved version content is immutable.
- Accepted and rejected draft notes become local, project-specific decision evidence with revision references. An explicit preference can apply globally, by channel, by skill, or by project. It only enters retrieval after approval. An edit creates a pending version. Disabling and restoring also create versions. Use a linked one-off note for history without retrieval.
- Technical acceptance checks timeline ownership and structure, caption bounds estimates and decoded source samples. Verified output adds a full decode, profile/duration/timestamp checks, sampled black ranges, and audio peak evidence. Output failures prevent autonomous acceptance. Editorial evidence is separately reported with measured pacing, sample observations, timing provenance and optional frame findings. It cannot override technical acceptance. Automatic corrections are bounded layout passes. Uncertain narrative or semantic claims remain open for review.
- Planning uses local rules by default. The optional configured local model receives at most three instructions from the matched skill, six approved relevant preferences, and IDs, types and durations of explicitly selected sources. Measure reported prompt tokens when provided, an input-size estimate, and elapsed time independently. The optional critic uses sampled JPEGs from the verified output. Both providers can be tested via the existing local gateway.

## Dependencies and licenses

FFmpeg and ffprobe are required. HyperFrames proof uses the pinned local 0.10.40 image and existing isolated worker. Three.js uses the local module-directory setting and the existing browser renderer. Use the installed optional speech models and vision model settings described in [setup](setup.md). The exact upstream sources below supplied general design and editing techniques. Phase 5 ships original code and fixture media.

| Source | Pin and license | Adopted technique |
| --- | --- | --- |
| Motion Skills | [e8ba1f4, MIT](https://github.com/iart-ai/motion-skills/tree/e8ba1f4eb2bcca3d1639d7545b9cd2bcfe4a3c6f) | Small recipe-driven motion components and restrained presets. |
| Final Phase Lite | [bf3114a, MIT](https://github.com/Jadouminou/final-phase-lite/tree/bf3114a2faa60d981ac5c00632e463a721e4b3de) | Evidence-based reference analysis and a reviewable editorial brief. |
| Claude Shorts | [a369fad, MIT](https://github.com/AgriciDaniel/claude-shorts/tree/a369fad9d84287edbb8fa3ab515f268e770f683b) | Hook, shot and caption pacing techniques. |
| Ghost Editor | [d71bdb6, MIT](https://github.com/kurbaitaev/ghost-editor/tree/d71bdb62d8e8280f05d6271bb72610ca83d38d8a) | Reviewable edit plans and separation of draft decisions from learned rules. |
| Three.js Skills | [0e18186, MIT](https://github.com/CloudAI-X/threejs-skills/tree/0e181866f095b5f06d005133876e926515390d95) | Bounded procedural geometry and camera choreography in the existing local renderer. |

## Reproduce the verification

Run from an initialized checkout. The proof pack contains the editable canonical timeline, referenced source media and checksums, MP4 and stage-by-stage QC report. Its `project.json` maps canonical source IDs to local files. To reuse it in another editor project, import those files and map their new asset IDs in the timeline. The fixtures are original generated artwork and tones, including illustrated studio and flight scenes. They exercise the workflows without claiming live speech, camera synchronization, or footage of a real flight.

```powershell
python scripts/generate_editing_skill_fixtures.py .pytest_cache/skill-fixtures
$env:SUTRAMOTION_SKILL_FIXTURES = '.pytest_cache/skill-fixtures'
$env:SUTRAMOTION_SKILL_EVIDENCE = 'skill-evidence'
$env:SUTRAMOTION_SKILL_PROOFS = '1'
$env:SUTRAMOTION_ALL_SKILL_PROOFS = '1'
$env:SUTRAMOTION_SKILL_BROWSER = '1'
python -m pytest -q tests/test_editing_skills.py tests/test_editing_skill_guards.py
python scripts/generate_editing_skill_previews.py skill-evidence
```

Set `SUTRAMOTION_SKILL_ONLY` to a comma-separated list of skill IDs to repeat individual exports into a complete proof pack.

The JavaScript tests use Chromium. The real API test uses the existing worker and records time from submitting the draft to its live preview becoming available. The MP4 suite exercises local rendering. Provider contract tests use simulated structured replies. Live Qwen and visual-reviewer inference require a connected, authorized local gateway and installed models.

## Verification ledger

| Milestone | Observed result |
| --- | --- |
| Registry, retrieval and drafts | All 12 bundled skills generated technically accepted editable drafts. Tests exercised existing project revisions, exact source cuts and asset scopes, script-only plate generation, and explicit pin upgrades and rollback. |
| Builder and memory | Authorized reference analysis measured local frames. Tests covered quarantine, edited specification previews, and scope-aware approval, disable and restore history. One-off decisions did not enter preference retrieval. |
| Browser workflow | Chromium opened an actual local gallery sample on request, submitted to the FastAPI worker, showed a private editable draft, applied it and requested an object-level change. It approved a scoped preference through the UI. |
| Real exports | All 12 projects produced fully decoded 1920×1080, 30 fps MP4s. Eleven used HyperFrames, including a Three.js-rendered input, and FPV Freestyle used FFmpeg. Verified outputs included file duration, stream timing, peak and black-window evidence. The archive includes original sources and the exact revision-1 canonical timeline for each export. |
| Regression | The final full pytest run with provider fixtures enabled had 266 passes, two optional OTIO/MLT skips and the existing Presenter handover failure. The mock sees an extra `GET /api/bootstrap` call. All 13 browser and evaluator regression checks passed, including exact legacy form payload parity. The real live-to-export comparison verified 13 frames and six audio edges. |
| Model providers | No connected local gateway or configured visual reviewer was available on the verification host. Simulated provider tests verified prompt scope, token count recording and frame-bound findings. The worker decoded real frames for the critic contract test. |

Across the 12 synthetic examples, the median verified proof stage took 10.1 seconds and the median recorded worker time was 13.1 seconds. Recorded worker time ranged from 5.5 to 16.5 seconds, excluding queue wait and media upload. The final focused Chromium run took 1.9 seconds from submitting the draft to its preview control becoming available. The twelve WebP covers total 28,258 bytes. The muted motion samples total 175,597 bytes and load on request or eligible hover. These measurements apply to the short fixture projects on the Windows verification host.

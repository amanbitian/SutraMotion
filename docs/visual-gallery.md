# Visual gallery

Open **Explainers** to browse creation routes and presets. Use the search and category controls to narrow the gallery, and use the star to keep a local favorites list. The selection uses native form controls. Arrow keys, Home, and End move through visible choices. **Preview** opens a dialog where you can switch sample sources and explicitly play a muted clip. Mouse hover starts a preview after 450 ms. With reduced motion enabled, playback starts only through the play button.

**Visual editing workflows** on Home shows the complete workflow catalog. Studio-specific views show relevant entries. Implemented features may require a local provider. Experimental entries describe workflows with provider-dependent or limited integrations. Planned entries are informational.

## Samples and compatibility

The [presentation registry](../web/gallery-registry.js) supplies labels, categories, and preview URLs. The [sample manifest](../web/assets/gallery/v1/manifest.json) records fingerprints and asset hashes. Each engine sample comes from the production scene-rendering path.

| Renderer | Rendered samples | Scope |
| --- | --- | --- |
| Classic SutraMotion | All ten existing visual presets | One standard render per preset |
| Three.js | All ten existing visual presets | Standard and enhanced versions of the same scene per preset |
| Programmable Motion | All six existing motion styles at version 1.0.0 | One sample per style with procedural motion. The six existing images remain available as curated covers |

Classic and Three.js consume the existing visual preset IDs. Programmable Motion uses its own six style IDs in the existing motion manifest. The ten visual presets do not map to Programmable Motion styles, and the six motion styles do not map to Classic or Three.js. Sample clips cover landscape scene rendering. Full-film composition, portrait formats, avatar overlays, Rapier variants, and external provider output are outside the sample matrix.

**Use enhanced Three.js visuals** applies version 1.0.0 to native Three.js Explainer scenes. The opt-in is stored in `three-look.json` alongside the project. The existing project and saved-style schemas are preserved, and the optional request field is omitted for legacy creation. Classic, imported footage, and Programmable Motion use their existing treatments. Gallery viewing and playback never enqueue jobs.

Project browsing and saved-style selection use the latest available registered cover from the existing bundle system. Undelivered or unavailable covers show a fallback. Story and cinematic lists use their existing cover routes, and the AI Video Editor uses its existing asset thumbnail route. These use the original cover or thumbnail sizes. Workflow illustrations are labeled separately from engine samples.

## Reproduce the samples

Use the existing render environment with Pillow, FFmpeg, Node.js, and the repository's configured Chromium renderer. Once the local dependencies are installed, generation and application playback work offline.

```console
python -m scripts.generate_gallery --workers 3
python -m scripts.generate_workflow_covers
node --test tests/gallery.browser.cjs
python -m pytest -q
```

Use `--engine classic`, `--engine threejs`, or `--engine programmable` to regenerate one renderer. The engine generator uses deterministic scenes and checks both inputs and asset hashes before rendering. It regenerates a sample when its fingerprint changes or a cached file is missing or damaged. Increment the generator's preview version when changing the encoding or sample rendering options. Keep older Three.js look versions when introducing a new version so saved projects retain their look.

## Verification

| Milestone | Evidence |
| --- | --- |
| Existing behavior | Baseline regression run recorded the GPU handover failure before edits. A short pytest temp directory resolved the Windows long-path failures. |
| Engine samples and opt-in | FFprobe verified all 36 clips as 480 × 270 video-only H.264 streams, each 2.4 seconds. Standard Three.js produced byte-identical MP4 and PNG files against checkout `3638d30` for every preset on the same CPU browser. All ten enhanced stills differ from their standard counterparts. |
| Gallery and request compatibility | Chromium verified exact legacy request bodies and the explicit Three.js opt-in, plus renderer switching, saved-style reuse, project browsing, missing images and clips, search, categories, favorites, keyboard focus, reduced motion, hover, and a 375 px layout. |
| Project and asset integration | Pytest verifies that the opt-in and saved-style reuse preserve the existing project schema, the cover route serves an existing registered cover, and all sample assets match their manifest. |

The 36 WebP frames total about 237 KiB, with each frame between 4.3 and 9.0 KiB. The 36 MP4s total about 951 KiB and range from 10.2 to 39.6 KiB each. The eight original workflow illustrations add about 33 KiB. Initial gallery browsing sent zero clip requests in the browser test. A repeat generator run verified all asset hashes in 0.68 seconds and rendered zero clips. Render time and font rasterization vary with the host.

The full pytest run finished with 227 passing, two skipped, and one failing. The skips require optional OpenTimelineIO and MLT dependencies. The baseline GPU handover failure is `test_a_job_borrows_the_lane_once_and_reloads_the_chat_model`. Its mock expects a deployment without the bootstrap request made by the existing gateway. On Windows, use a short `--basetemp` path for the existing media regression fixtures.

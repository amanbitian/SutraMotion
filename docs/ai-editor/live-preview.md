# Live composition preview

Phase 2 adds a source-backed monitor to the AI Video Editor. A project opens in its existing Source view. Use **Live composition** to open the saved revision. The monitor needs browser-decodable project media. The optional, verified HyperFrames image is required for HyperFrames export. The Source, Rendered and Compare modes and the default FFmpeg export remain available.

## Edit and review

Use the timeline scrubber or the monitor’s frame-step buttons. Space and the arrow keys work from the focused monitor. Choose **Selected scene** to play the selected clip or caption, or the current marker interval. Choose **Selected range** to set explicit timeline in and out points. The live monitor supports looping, playback speed, fullscreen, landscape, portrait, square and optional safe areas. **Live vs. rendered** aligns live playback against the selected completed render using the job’s range offset. The rendered side is muted in this mode.

Edit trims, speed, crop and gain in **Clip**. **Composition** edits the background, caption animation, selected picture transform, and top-level graphics properties. Save creates a validated revision and fetches only changed layer records. The monitor keeps the playhead and any unchanged media elements. Concurrent saves fail with a revision conflict. **Reload saved revision** recovers a stale live projection. HyperFrames export uses the saved composition when one is present.

The media bin offers **Create editing proxy** for video. Choose a 360, 540, 720 or 1080-pixel longest edge. The shared worker verifies the proxy and generates a thumbnail before publishing it. **Draft** prefers an eligible verified proxy. **Auto** can use one when the preview is downscaled or the decoder reports dropped frames. **Full** decodes the original behind the selected display cap. Existing original assets are the source for final exports. Gallery and editor opening perform no encoding.

## Timing and resource limits

- Saved revisions and stable clip, layer and asset IDs feed one compiler for both the browser projection and HyperFrames export. The browser uses the first frame at or after a cut or cue boundary. It seeks to `source_in + (timeline_time − clip_start) × speed` on the container-relative PTS clock. Export keeps VFR preroll and samples the frame covering that same instant on its output frame grid.
- Proxy generation keeps the same container-relative picture clock. Publication requires identical frame counts, at most 3 ms of picture timestamp drift, and first-stream audio start and length agreement within 55 ms. The worker decodes the result, verifies source identity, and serves originals and proxies through project-authorized byte-range endpoints. A changed file invalidates the existing proxy. Reimport changed originals. The local cache stores up to 12 proxies with a 512 MiB limit per file. Proxy generation supports video up to 30 minutes.
- The live monitor holds up to eight simultaneous media layers and prefetches metadata for at most one nearby clip. It cancels stale projection requests, pauses in a hidden tab, and releases media when leaving the live monitor or changing projects.
- Use **Draft** for an original that the browser cannot decode, after creating a proxy. The player reports missing assets, decoder failures, unsupported effects and its media-layer limit. Browser audio covers single-stream sources and the verified stream-one proxy. Alternate audio streams, browser-specific high-rate audio, sample-identical mixing, and multi-stream proxy audio are outside the verified subset. The compiler warns for SDR grades, HDR and picture sources outside the HyperFrames export limit. Authored crossfades and transition effects remain outside the HyperFrames subset. Hard cuts and linear in/out fades are supported. Browser font rasterization, color conversion and encoded output can produce small pixel differences. The output fixture checks those differences separately from structural parity.
- Overlay timing is bounded by the revision’s media duration. Shorten or remove an affected overlay before an edit that would move that endpoint beyond the edited media. The app discards an associated picture transform when its clip is deleted.

## Verification and measurements

The Windows workstation ran Chromium via Playwright and rendered the comparison using HyperFrames 0.10.40 in its verified isolated image. The browser fixture used the same saved timeline and API projection as the real export, plus actual locally generated source, proxy and rendered video files. Browser API routing was local to the test. The backend request, worker and range contracts were also exercised through the editor API tests.

| Measurement | Observed | Method |
| --- | ---: | --- |
| Open live composition and paint the first picture | 570 ms | Warm browser, one VFR source |
| Save and display a background change | 57 ms | Revision request through to painted background, retaining the video element |
| Seek on the 540-pixel proxy | 19 ms | Scrubber input through to video ready at the requested source time |
| 1080p source playback | 29 decoded, 0 dropped | Chromium playback counters over 1.04 s of a synthetic, variable-cadence source |
| Proxy clock | 0.000 ms drift across 25 frames | Timestamp probe against the original |

These are fixture measurements. The proxy and save results exclude slow storage, large projects, and network latency. Sustained 1080p performance across representative multi-layer projects remains unmeasured.

The parity check compares 13 frames spanning text and caption rise, crop, nested SVG and shapes, VFR frames, and both sides of a hard cut. The title in a real selected-range export also matched the live title within 1 pixel on the tested frame. The check fails on a missing or unexpected source flash, a displacement beyond the geometric tolerance, an image difference beyond the RGB threshold, or a missing or additional audio pulse edge. Six browser Web Audio pulse edges agreed with the MP4 within 40 ms. Browser sampling runs at the display callback cadence, with a 75 ms acceptance window. The separate export PCM check uses 10 ms windows and measured at most 10 ms of difference from the canonical trim and speed calculation.

The full Python run executed the opted-in HyperFrames tests. It reported 233 passed, two optional-tool skips, and the existing Presenter handover failure `test_a_job_borrows_the_lane_once_and_reloads_the_chat_model`, which also failed before Phase 2 because of an extra `/api/bootstrap` request. Chromium checks cover live playback, scene/range controls, frame stepping, keyboard access, portrait and square layouts, fullscreen, mode switching, property updates without a render job, playhead preservation, revision conflicts, missing media, caching, and media cleanup. The existing gallery and Phase 1 browser checks ran alongside them.

To regenerate evidence in PowerShell from the repository root, use the project’s Python environment and the installed Chromium used by the existing browser tests.

```powershell
$env:SUTRAMOTION_TEST_HYPERFRAMES = '1'
$env:SUTRAMOTION_LIVE_EVIDENCE = Join-Path $PWD '.pytest_cache/live-evidence'
python -m pytest -q tests/test_live_composition.py tests/test_hyperframes.py
node --test tests/live.browser.cjs tests/hyperframes.browser.cjs tests/gallery.browser.cjs
python -m scripts.verify_live_parity $env:SUTRAMOTION_LIVE_EVIDENCE
```

The evidence directory contains the exported MP4, VFR source, original and proxy for the 1080p fixture, browser timings, a WebP comparison sheet, and the frame and audio parity measurements.

## Rollback

For ordinary use, return to **Source** or **Rendered**. For a code rollback, drain or cancel outstanding proxy jobs before starting the earlier worker. Back up the editor database and media directory. Revisions without Phase 2 composition metadata remain usable by the Phase 1 app. The older strict model cannot open a revision containing the Phase 2 `composition` field. Restore a pre-Phase-2 database backup for those projects, or restore a compatible earlier revision from History while the Phase 2 app is still running. Keep the newer backup to recover authored overlays. Proxy files are derived data and may be left in place or regenerated when Phase 2 is restored.

# Verification

## Real DJI and FPV pass

The supplied Mangalore footage passed hash-verified ingest, silent-footage analysis, multi-source planning, 1080p rendering, decoded gap inspection and one verified repair attempt. The two sources were 4K H.264 at 30000/1001 fps. The retained test gap was intentionally inserted to exercise repair. Both originals and the saved revision were checked afterward. See [FPV workflow evidence](fpv-workflow.md).

| Local artifact | Observed result |
| --- | --- |
| `cache/editor-fpv-evidence/mangalore-1080/before.mp4` | 1920×1080 at 30 fps, silent, 12.333 s. The test revision contains the deliberate 800 ms gap. |
| `cache/editor-fpv-evidence/mangalore-1080/repaired.mp4` | 1920×1080 at 30 fps, silent, 11.533 s. The repair report identifies the removed interval as 5.572–6.372 s and verifies the new join. |
| `cache/editor-fpv-evidence/mangalore-1080/evidence.json` | Exact source hashes, source/output mapping, kept revision, action and measured job timings. |
| `cache/editor-fpv-evidence/mangalore-optical.mp4` | 3840×2160 H.264, silent, 5.572 s. Distinct light translation-stabilized derivative with roll preserved. |
| `cache/editor-fpv-evidence/mangalore-1080/stabilization-job.json` | The editor worker registered a separate 3840×2160 project asset at 5.572 s, with source and derivative hashes and a full decode result. |
| `cache/editor-fpv-evidence/mangalore-color/` | Matched 1080p SDR renders before and after applying brightness `0.04`, contrast `1.06`, and saturation `0.82`. Both decoded fully at 5.567 s. Matching samples at 2.5 s differed by a mean of 10.12 RGB levels on a 0–255 scale. The source hash matched after both renders. |
| `cache/fpv-telemetry-proof/test_recorded_telemetry_cues_r0/burned-telemetry.mp4` | Recorded-value overlays from a synthetic paired log, confirmed in real FFmpeg output. |

The focused FPV, stabilization, critic and editor test run passed 35 tests. The critic test uses actual rendered JPEG frames and mocked gateway replies. The color, interchange and MLT tests passed 16 checks with two optional runtime skips. The portable editor suite still requires external evidence for installed MLT, OpenTimelineIO, a live critic gateway and paired real flight telemetry. Both source and output were processed locally.

## Second-pass evidence

The local starting commit was `d054e65`. The final Windows repository suite completed with **190 passed and 2 skipped** in 221.07 seconds. The earlier focused editor suite completed with **50 passed and 2 skipped**. The later focused output sampling, silent footage and multi-source run passed all three selected tests. The skips are the independent OTIO parser and installed `melt` executable. The supplied independent review reported those integrations ran in its environment. The second-pass tests here covered actual FFmpeg frame extraction followed by simulated vision scoring, typed model operations with simulated gateway responses, multi-track ripple validity, Linux lease and training denial through a simulated scheduler, and actual CPU fallback videos.

The final command was `.venv-win\Scripts\python.exe -m pytest -q --basetemp F:\SutraMotion\cache\editor-followup-full --tb=short`. Console evidence is in `cache/editor-second-delivery/final-suite.log`. The final code passed focused Ruff, JavaScript syntax, Python compilation and `git diff --check`. Both GPU boundary predicates passed in PowerShell.

| Artifact | Observed output |
| --- | --- |
| `cache/editor-second-delivery/multi-source-beat-edit.mp4` | 320×180, 24 fps, 2.917 s, with audio. Two separately generated sources and a synthetic click soundtrack. The plan verifies that a real transition point uses a measured onset. |
| `cache/editor-second-delivery/piecewise-speed.mp4` | 180×320, 24 fps, 2.000 s. The two source pieces run at 0.5× and 2×, using a rotated VFR original. |
| `cache/editor-second-delivery/fades-preview-proof.mp4` | 160×160, 25 fps, 4.520 s, with audio. The test checks decoded RGB and RMS against previews that begin inside both fades. |
| `cache/editor-second-delivery/rules-benchmark.json` | Six-second synthetic source with a 3000 ms highlight target. Probe 0.0300 s and CPU analysis 0.1516 s, with eight coarse and 13 dense frames. Human labels and live model timings remain open. |

All three MP4s passed FFprobe and a separate complete FFmpeg decode. Browser transport for the new second-pass checks was blocked by loopback reachability. The second-pass JavaScript checks and state tests ran against the actual client functions. Live Qwen and AMD runs require an authorized host and configured providers.

Final-export inspection samples the opening, middle, ending and up to two gaps from the timeline. The manifest records the sample ranges and which checks ran. It flags near-black picture and quiet audio only inside those sample ranges, and also reports structural gaps in active video tracks. Findings can reflect intentional choices. The checks use [FFmpeg’s detection filters](https://ffmpeg.org/ffmpeg-filters.html).

## Verified end to end

Windows 11, Python 3.12 in `.venv-win`, FFmpeg/FFprobe 9.1 and CPU encoding. The API tests generated fixture media locally and submitted actual shared worker jobs. The desktop browser smoke used a separate SQLite database and an isolated loopback server with the same application routes.

| Evidence | Observed result |
| --- | --- |
| `cache/ai-editor-delivery/silent-highlights.mp4` | 320×180, 30 fps, 2.500 s, video-only. Decoded motion samples selected the source window. |
| `cache/ai-editor-delivery/captioned-short.mp4` | 360×640, 30 fps, 4.000 s, with audio, crop, still overlay, burned caption, SRT, VTT and ASS. The source was a synthetic motion pattern with a synthetic tone and a manually supplied caption. |
| `cache/ai-editor-delivery/range-preview.mp4` | 360×640, 30 fps, 1.800 s. Preview sample used the authored timeline range from 700 to 2500 ms. |
| `cache/ai-editor-delivery/browser-portrait.mp4` | 1080×1920, 30 fps, 4.000 s, video-only with a burned caption. Created through the browser. |
| `cache/ai-editor-delivery/rotated-vfr.mp4` | 180×320 at 24 fps from a rotated VFR original, with a trimmed 0.5× speed span. The export passed full decode. |
| `cache/ai-editor-delivery/editable-project.zip` | Browser-requested OTIO package with relative media references and effect portability notes. |
| `cache/ai-editor-delivery/benchmark.json` | Six-second synthetic video, 2.500 s highlight budget, eight coarse frames and eight dense frames. Probe 0.032 s and analysis 0.168 s on this run. No human labels were supplied. |

The named MP4s passed FFprobe checks and complete `ffmpeg -xerror` decoding. The browser flow exercised home navigation, project creation, file selection and chunk upload, add/scrub/split, caption entry, undo/redo, portrait profile, preview playback, compare, export, revision comparison and restore, rule-plan application, saved frame notes and resolution, and OTIO export. Browser console warnings and errors were absent in the final verified manual edit flow. At 390×844 the timeline scrolled independently of the document.

A SQLite backup of the existing database passed additive initialization, preserved record counts in the existing project, job and user tables and passed `PRAGMA quick_check`. The migration test used the backup only. The test suite also exercises optimistic-revision conflicts, source integrity, range ownership, CSRF, stopped job retry, restart recovery, and byte-for-byte cache reuse.

## Test commands

```powershell
.\.venv-win\Scripts\python.exe -m pytest -q tests --basetemp F:\SutraMotion\cache\ai-all-checked --tb=short -o faulthandler_timeout=45
.\.venv-win\Scripts\python.exe -m pytest -q tests/test_ai_editor.py tests/test_ai_editor_analysis.py tests/test_ai_editor_interchange.py tests/test_ai_editor_catalog.py tests/test_ai_editor_mlt.py --basetemp F:\SutraMotion\cache\editor-delivery-test --tb=short
ruff check sutramotion/services/ai_editor sutramotion/api/routes/ai_editor.py tests/test_ai_editor*.py
.\.venv-win\Scripts\python.exe -m compileall -q sutramotion
node --check web/app.js
node --check web/ai-editor.js
git diff --check
```

The repository-wide run finished with **170 passed and 2 skipped**. The final editor-focused run, which also covered the added rotated VFR and disguised playlist cases, finished with **32 passed and 2 skipped**. The skips were the optional OpenTimelineIO parser and `melt` checks. Focused Ruff, Python compilation, JavaScript syntax and `git diff --check` passed. The browser uncovered a diagnostics import error, which was fixed and covered by the passing capability endpoint regression test. The independent captioned fixture measured −20.91 dBTP and −21.75 LUFS, with 4000 ms audio and 4000 ms video.

Global `python -m pytest -q` had baseline collection failures caused by missing global dependencies and an ignored local backup with duplicate tests. The project now limits default discovery to `tests/`. The existing Windows virtual environment and a short temporary directory avoid global dependency and path-length issues. The Bash launcher was denied an MSYS namespace in the Windows environment. The two `rg` predicates from `scripts/check_gpu_boundary.sh` passed in PowerShell with the same globs, including the two existing isolated presenter entry scripts.

## Verification still pending

The independent OpenTimelineIO parser and live `melt` smoke require optional binaries unavailable on this host. Kdenlive import, speech inference with real checkpoints, live Qwen and vision, live AMD, MotionClone and Gyroflow were outside observed runs. The director tests simulated responses and exercised timed validation and repair. No model checkpoints, training jobs or GPU calibration ran. The status of each upstream capability is in the [feature matrix](upstream-feature-matrix.json).

# Verification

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

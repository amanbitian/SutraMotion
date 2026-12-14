# Phase 2 — Live composition preview

`live.py` derives a browser projection from a saved revision and computes layer upserts/removals; `proxies.py` owns generated proxy artifacts. The ledger describes browser transport controls, actual video elements and API-backed editing. Existing phase evidence reports 1080p fixture playback, range seeks, cache reuse, VFR proxy with timestamp drift checks, no render job on ordinary object property updates, and a 13-frame/six-audio-edge browser/export comparison.

This audit ran the standalone Chromium regressions (live player controls passed) and focused API/proxy tests. The proxy fixture and revision patch/stale rejection checks passed. Live model and large project behavior remain unverified. The accepted quality tolerance is documented, but it does not establish parity across all fonts, codecs, GPU/browser combinations or 4K multilayer projects.

**Score:** 78/100. **Verdict:** complete with verification limitations. Core preview is materially implemented; full controls and production parity remain incomplete.

Open: rerun Playwright/browser controls on current tree; prove no worker/render/cache mutation for each live edit; reopen/refresh/undo/redo/concurrent conflict; test 4K/VFR proxies, audio stream selection, missing proxy regeneration, and full-resolution export preservation. Measure p50/p95 seek, edit paint, startup and dropped frames under realistic load.

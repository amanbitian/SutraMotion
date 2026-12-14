# HyperFrames Phase 1

HyperFrames is an experimental renderer for a saved AI Video Editor revision. The browser's Preview and Export dialogs default to FFmpeg CPU. HyperFrames becomes selectable after a real smoke render verifies a local image. The existing worker handles both backends.

## Install on Windows or Ubuntu

On Windows x64, start Docker Desktop in Linux-container mode. Use PowerShell in the SutraMotion checkout with the existing `.venv-win` environment and FFmpeg and FFprobe on PATH. On Ubuntu x64, start Docker Engine and make the local Unix socket available to the account that runs SutraMotion. Use the existing Python virtual environment and install the host FFmpeg tools if needed. The container contains the renderer's own Node, Chromium, FFmpeg, and fonts.

```sh
docker build -t sutramotion-hyperframes:0.10.40 sutramotion/services/ai_editor/hyperframes
python -m sutramotion.services.ai_editor.hyperframes verify
python -m sutramotion.services.ai_editor.hyperframes status
```

Use `.venv-win\Scripts\python.exe` in PowerShell or the activated Ubuntu environment for the last two commands. Building the image downloads the locked runtime dependencies. Verification and rendering use an existing local image and a network-disabled container. The project checkout and the editor data directory must be accessible to the local Docker engine. The image builds for Linux x64 and the smoke test checks the local runtime before writing its verification record.

Run the existing `sutramotion serve` and `sutramotion worker` commands. Open the AI Video Editor and choose **HyperFrames** in the preview or export dialog. The ordinary jobs display progress, errors, retry controls, and the downloadable MP4 when verification succeeds. Rebuild and run verification again after changing the renderer image or adapter. Queued jobs retain their selected image identity.

## Composition contract

The project and its immutable editor revision define the media tracks, clips, timings, captions, and output profile. A render request can supply a version-1 `composition` object for graphic overlays and visual transforms. The job retains this input alongside its project, revision, asset checksums, and renderer identity. Saving another timeline revision leaves an already queued render bound to its original revision. The timeline must contain a clip to define its duration. Mute its track to render an intermediate containing graphics alone. Existing SQLite projects load directly.

Use the API's existing preview or render job endpoint, or pass a local JSON file with `--composition` to the existing editor CLI. This file supplies parameters to trusted templates. For example, this overlay fits a project with at least 1,200 milliseconds of edited media.

```json
{
  "schema_version": 1,
  "id": "intro",
  "caption_animation": "rise",
  "overlays": [
    {"id": "title", "kind": "text", "start_ms": 0, "end_ms": 1200,
     "text": "A signal in motion", "animation": "rise"}
  ]
}
```

```sh
sutramotion editor queue PROJECT_ID render REVISION --backend hyperframes --composition title.json
```

Timing uses half-open intervals. Each millisecond boundary maps to `ceil(ms × fps / 1000)`. The selected output frame interval starts at frame zero in the delivered clip. Picture source trims use the adjusted frame timestamp and rational speed. The audio mix uses the existing millisecond source ranges, stream selection, tempo, gain, fades, and stereo limiter. The output report records media properties, both ranges, and layer provenance.

| Capability | Phase 1 support |
| --- | --- |
| Timeline media | Video, still images, and audio from originals owned by the project. Trim, speed, order, fit, opacity, and fades. |
| Text and graphics | Existing captions, trusted text, rectangles, ellipses, built-in SVG primitives, and one-level nested graphics. Fade and rise animation, normalized positions, uniform scaling, and rotation. |
| Export and preview | CPU H.264/AAC MP4. Full export up to five minutes, preview up to one minute, and landscape or portrait up to 1920 × 1080 or 1080 × 1920. |
| Frame and alpha | The Python adapter exposes deterministic frame PNG capture and a silent ProRes 4444 MOV intermediate. The editor queues MP4 previews and exports. |
| Unsupported in Phase 1 | Crop, color grades, HDR, custom HTML, custom CSS and JavaScript, uploaded SVG, external media, arbitrary nested timelines, and GPU rendering. Unsupported clip treatments return a capability error. |

## Isolation and caching

SutraMotion compiles data into HTML, local CSS and a fixed script. The renderer validates paths against imported assets, checks original hashes, and mounts only a per-job staging directory read-only. It runs as a non-root Linux user with no egress or device grants, a read-only container filesystem, two CPUs, 3 GiB of RAM, PID limits, bounded temporary storage, a maximum output size, and a ten-minute worker timeout. The host receives the output and progress through two bound files. The container verifies it has only loopback interfaces. Local offline GSAP and Liberation Sans assets are installed in the image.

The worker validates decoded dimensions, frame rate, frame count, duration, audio and full decode before publishing. The dedicated checksum-verified cache retains up to twelve results and keys on composition and revision provenance, source hashes, compiler identity, verified container image, range, and output settings. Cancellation removes the named container. The existing queue marks interrupted work for retry after restart. A hard host termination can leave a temporary directory until local cleanup. The adapter uses the shared worker and never requests GPU leases.

## Rollback

Drain or cancel HyperFrames jobs in the existing worker before rolling back the source. Remove the local verification file `data/ai-editor/hyperframes-runtime.json` to disable HyperFrames while keeping FFmpeg available. You can keep the optional image, cache, and completed files. Neither project revisions nor existing renderer settings need conversion.

## Audit and tests

The starting checkout and remote tip were `3638d308affb06245a07c7df64c9d0e1009fcc0d`. Earlier gallery work was present in the working tree and preserved. The feature inventory included Classic, Three.js, Programmable Motion, Presenter Studio, Voice Lab, Anime, Cinematic Studio, Story Studio, AI Video Editor, and their existing galleries. This phase audited the AI Editor timeline, renderer, jobs, store, routes and frontend, plus the existing motion engine, worker cancellation and recovery, cache, GPU boundary and editor documentation.

The unchanged database schema begins from `sutramotion/db/schema.sql`, SHA-256 `b7a0ac0fe65f95eb40f26ea15e59078a62bdd0f9e96dd523ce1dabd4086de94b`. The integration reuses the editor project, revision, asset and job result tables and the shared job queue and node tables.

The baseline was 227 passing, two capability skips, and the existing Presenter GPU handover test failure. The final run with the real HyperFrames fixture enabled finished with **230 passed, two skipped, and the same single failure** in 200 seconds. The skipped capabilities were OpenTimelineIO and MLT. The handover failure is an additional gateway bootstrap call asserted differently by the existing mock. All eight Chromium checks and the GPU boundary check passed.

The Windows x64 provider run rendered 1.80 seconds of landscape MP4 in 4.15 seconds and a 1.00-second portrait range in 3.34 seconds. The cached portrait render took 0.12 seconds. The landscape audio cue led the picture cue by 14 ms at 25 fps. A transparent portrait intermediate took 3.47 seconds, and the two separately rendered PNG frames had identical SHA-256 hashes. These are small synthetic fixtures with a warmed Docker engine.

```sh
python -m pytest -q
node --test tests/gallery.browser.cjs tests/hyperframes.browser.cjs
bash scripts/check_gpu_boundary.sh
SUTRAMOTION_TEST_HYPERFRAMES=1 python -m pytest -q tests/test_hyperframes.py
```

In PowerShell, set `$env:SUTRAMOTION_TEST_HYPERFRAMES='1'` before the last command. To retain the synthetic clips and report, set `SUTRAMOTION_HYPERFRAMES_EVIDENCE` to a local output directory. On Windows use a short pytest `--basetemp` path inside a drive shared with Docker.

Upstream references for the pinned integration include the producer API, source and project model. [v0.10.40 release](https://github.com/heygen-com/hyperframes/releases/tag/v0.10.40) · [Pinned producer README](https://github.com/heygen-com/hyperframes/blob/v0.10.40/packages/producer/README.md) · [Pinned render orchestration source](https://github.com/heygen-com/hyperframes/blob/v0.10.40/packages/producer/src/services/renderOrchestrator.ts) · [Composition documentation](https://hyperframes.heygen.com/concepts/compositions) · [Dependency and license manifest](dependency-license-manifest.json)

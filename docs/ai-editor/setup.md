# AI Video Editor setup

Use the existing project environment with Python 3.11 or newer and FFmpeg and FFprobe on `PATH`. The verified Windows build is FFmpeg 9.1 with `libx264`, AAC, and the `subtitles` filter backed by libass. Ubuntu users can check their installed build with `sutramotion editor doctor`. The editor uses the same environment and startup as the other studios.

```text
sutramotion editor doctor
sutramotion serve
sutramotion worker
```

Open the local studio at `http://127.0.0.1:8420/ai-editor`. Start the shared worker in a second terminal. Reuse the current commands with `.venv-win\Scripts\sutramotion.exe` on this checkout or `.venv/bin/sutramotion` in an Ubuntu virtual environment. Existing `--login` and `--lan` options continue to apply. The default local editor uses CPU encoding.

| Optional capability | Setup |
| --- | --- |
| Optical flow | Provide OpenCV in a compatible Python environment. NumPy frame differences remain available when OpenCV is absent. |
| faster-whisper | Reuse `SUTRAMOTION_WHISPER_PYTHON` and `SUTRAMOTION_MODEL_ROOT` with an existing `faster-whisper-small/model.bin`. The editor uses the existing CPU worker and disables model downloads. |
| whisper.cpp | Set `SUTRAMOTION_EDITOR_WHISPER_CPP` to an installed `whisper-cli` and `SUTRAMOTION_EDITOR_WHISPER_CPP_MODEL` to a local authorized GGML checkpoint. Execution requests CPU mode. The pinned upstream contract has parser tests and requires a live installation check. |
| Vision | After confirming the deployment supports image inputs and JSON-schema responses, set `SUTRAMOTION_EDITOR_VISION_MODEL` to its actual ID in the local Dual GPU Studio catalog. Request it explicitly with `--vision`. The app does not load models on setup or doctor checks. |
| MLT | Install the optional local `melt` command with avformat and mix services. Run doctor to check capabilities. Choose `editor queue … render … --backend mlt` for supported static cuts. Use the default FFmpeg profile for effects and captions. |
| HyperFrames | Build and verify the optional local Linux image. Installation, supported treatments, and rollback are in [HyperFrames Phase 1](hyperframes.md). |
| Live composition | Select the live monitor explicitly in the AI Video Editor. Browser-compatible originals are ready for playback. The shared worker can prepare editing proxies on request. [Live preview setup and limits](live-preview.md) |
| AMD H.264 export | On Linux, use the existing [GPU service setup](../gpu.md) to configure and calibrate `video_youtube` or `video_reel` when authorized. Choose VAAPI for a final FFmpeg render. Auto selects the Reel assignment for portrait, and the YouTube assignment otherwise. Availability is decided per job through the GPU lease service. CPU is the default and remains available for denied leases or encoder and verification failures. |
| Kdenlive and OTIO | Enable an OTIO import capable Kdenlive installation. Use the package instructions in [usage](usage.md). `opentimelineio` in a separate environment can independently validate the timeline export. |

Browser imports use 8 MiB chunks, a default 12 GiB per source and a shared default 50 GiB originals quota. Operators can adjust byte limits with `SUTRAMOTION_EDITOR_MAX_FILE_BYTES`, `SUTRAMOTION_EDITOR_QUOTA_BYTES`, and `SUTRAMOTION_EDITOR_EXPORT_QUOTA_BYTES`. The export quota defaults to 32 GiB, with a maximum of 12 GiB for each export. A local-file or folder import is explicit and does not fetch online media. The approved formats are MP4/MOV/M4V/M4A, MKV/WebM, WAV/MP3/FLAC/AAC/Ogg/Opus and PNG/JPEG/WebP. Rendering PQ or HLG HDR requires a local SDR conversion first. Review source rights before sharing an export.

On first studio or queue startup the schema creates `editor_projects`, `editor_revisions`, `editor_uploads`, `editor_assets`, `editor_job_results`, and `editor_review_notes`. Back up an active database with SQLite’s backup API, or stop the server and worker before making a database and media copy. For rollback, stop the worker with editor jobs drained or cancelled and restore the previous application source. The new tables and `data/ai-editor` can be preserved for later use. An older worker cannot dispatch queued editor jobs, so drain them before rollback. Existing directory and database backups remain the recovery path.

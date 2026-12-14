# SutraMotion

Local studio for fact-checked YouTube explainers and Instagram Reels. The workspace includes the fixture and SutraMotion storyboards, a render pipeline with AMD hardware encoding on this workstation, a local web app, and an isolated set of speech providers.

## Local studio

From the repository root:

```sh
.venv/bin/sutramotion doctor
.venv/bin/sutramotion serve
```

On this computer the studio opens without a username or password. To ask for one, create an account with `.venv/bin/sutramotion user add YOUR_NAME --role owner` and start with `serve --login`. Sharing on your network with `serve --lan` always asks for one.

Open the studio at http://127.0.0.1:8420. Run `.venv/bin/sutramotion worker` in a second terminal to process queued builds and retakes. To build directly, run `.venv/bin/sutramotion build projects/fixture_demo --format all --foreground`. Each build stores its own artifacts under `projects/<id>/build/output`.

Local Studio opens without sign-in or consent forms. Changes to those workflows require the workspace owner's explicit approval.

## AI Video Editor

Open **AI Video Editor** to import local video, audio and stills, assemble a multitrack cut, add captions, review previews and export a draft MP4. Silent and FPV footage can use motion-based highlight proposals, optical stabilization and verified gap repair. The existing local worker processes editor jobs alongside production jobs. See [setup](docs/ai-editor/setup.md), [DJI and FPV workflow](docs/ai-editor/fpv-workflow.md) and [verification](docs/ai-editor/verification.md).

See the [Local video run history](run_history.md) for prompts, model settings, shot plans, exports, and verification from the footage comparisons.

## Animated explainers

In **Explainers**, enter a topic or editing direction, choose a style and formats, and create a draft. SutraMotion writes the storyboard with a local model, times the motion to narration, and queues a video. Preview the draft in the studio. To change a section, choose its scene and describe the edit. A scene preview renders just that section. A full rebuild reuses cached visuals and narration for unchanged scenes.

To bring your own narration, choose **Explainers → New explainer → Paste script**. Enter a title and paste the words you want narrated. SutraMotion preserves those words, uses blank lines as narration beats, and supports `## Chapter` and `### Scene title` headings. The duration follows the script and narration. Scene planning and rendering run locally, and scripts can be up to 200,000 characters. Use the CLI equivalent with `sutramotion explainer "My video title" --script narration.txt`.

Open **Chapters and scene editor** to reorder chapters, change scene narration, or add a visual cue. A cue can match a phrase in the selected narration section and advance the diagram to a chosen position. WhisperX times captions and cues against speech. Fast draft timing estimates locations from the script. YouTube exports embed chapters and optional English subtitles, with text chapter marks and caption sidecars included. An audio true-peak failure can trigger a remaster that copies the finished video stream. The draft panel reports render notes, timing, the final encoding device and scene cache reuse.

Choose from eight visual presets or save a palette as a reusable style. Upload an image or a short MP4/MOV reference to extract colors. Add a photo, a WAV or MP3 music bed, an animated guide, or a local narrator. The Episodes field creates up to four short films with a shared visual style. The target duration guides the script and can vary with narration and transitions. A YouTube video can be as long as you like (up to three hours); a Reel runs up to 180 seconds. Past about two minutes, the local model outlines the film and then writes it a few scenes at a time, one chapter per part. The Queue and Explainers pages show the time left for each job and each of its steps, estimated from the jobs this computer has already finished.

New explainers use background music by default. To add a soft tap at a specific moment, choose **Music and marked sound cues** or **Marked sound cues only**, then set `sound: true` on the matching entry under `visual_beats` in the storyboard. Scene changes and ordinary narration cues are silent.

To edit footage, supply an English MP4/MOV presenter recording and optionally a screen recording synchronized to the same starting point. Each input can be up to 36 MB. SutraMotion uses the first two minutes, transcribes the presenter with faster-whisper, then selects the cuts, keeps the original speech, and adds captions and graphic callouts. A footage project is a single episode. Review the transcript and the cuts before sharing a draft.

### 3D animated explainers

Choose **Three.js animated workflow** to draw each scene as a labelled 3D diagram. The local model picks the diagram (flow, fork, matrix, stack, bar chart and others) with its labels and any formulas, and a revision such as "show this as a matrix of the example words" changes that one scene. Everything runs offline: Three.js is included in `sutramotion/nodes/three_film/vendor`.

It needs Node.js, FFmpeg with `libx264` on PATH, Chrome, Edge or Chromium, and one package: run `npm install` in `sutramotion/nodes/three_film`. Scenes are drawn on the GPU and fall back to the CPU; the draft shows which was used. **CPU only** forces software drawing.

For narration on Windows with Kokoro installed in WSL, set these for both the web process and the worker:

```powershell
$env:SUTRAMOTION_KOKORO_WSL_DISTRO = 'Ubuntu-24.04'
$env:SUTRAMOTION_KOKORO_MODEL_DIR = 'G:\SutraMotion\kokoro-82m'
```

Small language models sometimes fail the storyboard checks, for example by writing a spelled-out number. Queue the brief again or use a larger model.

### Dual GPU Studio for language models

Start the AMD Dual GPU Studio service on the same Windows or Ubuntu host. SutraMotion uses its gateway at `http://127.0.0.1:8090/v1` for all LLM work. The default model is `Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002`, and you can choose another under **Local model** on the Explainers or Settings page. The gateway loads the model on first use. You can also connect to another loopback gateway port there. The choice is saved in `data/llm.json`. Without a saved choice, `SUTRAMOTION_DUAL_GPU_URL` and `SUTRAMOTION_LLM_MODEL` apply. Existing project files can select a model, while the application uses the shared gateway address. The gateway handles model placement, GPU memory admission, and request attribution. Use `sutramotion explainer --help` for authored JSON plans and foreground rendering. [Gateway API contract](https://github.com/amanbitian/AMD-RCOM-configuration-for-dual-GPU-for-LLM/blob/main/API_CONTRACT.md)

### Optional local ComfyUI artwork

To show **Generate scene artwork**, start your local ComfyUI instance and set `SUTRAMOTION_COMFYUI_URL=http://127.0.0.1:8188` for both SutraMotion's web process and worker. The connector uses the installed `DreamShaper_8_pruned.safetensors` checkpoint by default. ComfyUI can resolve it through its existing shared model directory in `extra_model_paths.yaml`. Set `SUTRAMOTION_COMFYUI_CHECKPOINT` to select another compatible image checkpoint. When you generate artwork, the worker places it in the selected scene and queues a scene preview. Choose **Short cutaway** in the scene editor to show the generated still briefly with a slow push-in and return to the diagram. Existing training claims pause new artwork requests.

See the six [explainer workflow references](docs/explainer-samples.md).

Use [Programmable Motion](docs/motion-engine.md) for cue-driven styles, physics, scene review and scheduled explainer drafts.

For a new checkout, install the core packages in a Python 3.11 or newer virtual environment with `pip install -e '.[dev]'`. See [provider setup](docs/providers.md) for local speech dependencies.

On Linux, the configured automatic encoder can use separate AMD GPU lanes for YouTube and Reel. **CPU only** keeps software rendering and encoding available without the hardware scheduler. See [GPU operation](docs/gpu.md) for calibration and fallback behavior. The [verification checklist](Reference_doc/checklist.md) tracks the original specification and the remaining acceptance checks.

## Anime Creation

Open **Anime Creation → Cast** and create your recurring characters. In **Channels**, choose a cast, format, duration, and beat order. Add literal dialogue rules for phrases the script must include or avoid. Use mandatory instructions and preferences for criteria that need editorial judgment. **Check requirements** shows how the studio will evaluate each rule. Saving an edit creates a new profile version. Each queued job keeps the channel and character versions it started with.

In **Episodes**, supply a topic or leave it blank for local topic discovery. Queue up to eight episodes at a time. **Schedules** creates a bounded run of new episodes at a chosen interval. Keep the existing `sutramotion worker` running to process both. Episodes reuse verified scene files after interruption. A quarantined episode includes the gate results and can be retried. Accepted episodes have an in-app player and can expose MP4, SRT, cover art, and an export manifest.

An educational channel needs a reviewed source URL, supporting quotation, and the exact wording approved for narration. The writer selects evidence IDs. The application resolves those IDs and the critic reviews the script against the supplied quotations. Anyone adding evidence is responsible for checking it against the primary source. The studio uses these saved passages for offline research.

Story Studio uses the Dual GPU Studio gateway for writing and review. Set `SUTRAMOTION_STORY_CRITIC_MODEL` to choose a separate model in the same catalog. The render worker needs FFmpeg and FFprobe on PATH. Choose **Captioned · silent** to try the full render path without setting up Kokoro. For an existing Kokoro installation, point `SUTRAMOTION_KOKORO_PYTHON` at its Python executable and `SUTRAMOTION_KOKORO_MODEL_DIR` at the folder containing the weights, config, and voices. Local ComfyUI can supply scenery when configured, and the renderer layers consistent character illustrations and camera motion onto each shot.

If you enable visual review, set `SUTRAMOTION_STORY_VISION_MODEL` to a Dual GPU catalog model whose deployment accepts images and JSON schemas in the same request. If you enable speech verification, install the local faster-whisper environment and model used for footage. The compliance report shows which checks ran. Exports are local files under `data/story-studio/`.

### Cinematic Studio

Open **Anime Creation → Cinematic Studio**. Edit reusable actors, moves, cameras, sets, and shot lengths, or direct the sequence with a brief. Queue a 24 fps playblast to see the staged 3D motion. The same worker renders it on Windows and Ubuntu with Python and FFmpeg. Edit a completed project's shots to start a new version. The worker reuses unchanged playblasts and verifies and decodes the export before delivery. [Cinematic and H3 setup](docs/cinematic.md)

### Windows CPU setup

Install Python and put FFmpeg and FFprobe on PATH, then run `py -m venv .venv` and `.venv\Scripts\python.exe -m pip install -e .`. Use `.venv\Scripts\sutramotion.exe` for the studio and worker. Set `SUTRAMOTION_MODEL_ROOT` to the local speech-model directory and install optional providers in their documented virtual environments. Native Windows uses software video encoding. AMD VAAPI encoding and ROCm lane calibration use the Linux path.

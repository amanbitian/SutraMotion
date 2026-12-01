# SutraMotion

Local studio for fact-checked YouTube explainers and Instagram Reels. The workspace includes the fixture and SutraMotion storyboards, a render pipeline with AMD hardware encoding on this workstation, a local web app, and an isolated set of speech providers.

## Local studio

From the repository root:

```sh
.venv/bin/sutramotion doctor
.venv/bin/sutramotion user add YOUR_NAME --role owner
.venv/bin/sutramotion serve
```

Open the studio at http://127.0.0.1:8420. Run `.venv/bin/sutramotion worker` in a second terminal to process queued builds and retakes. To build directly, run `.venv/bin/sutramotion build projects/fixture_demo --format all --foreground`. Each build stores its own artifacts under `projects/<id>/build/output`.

## Animated explainers

In **Explainers**, enter a topic or editing direction, choose a style and formats, and create a draft. SutraMotion writes the storyboard with a local model, times the motion to narration, and queues a video. Preview the draft in the studio. To change a section, choose its scene and describe the edit. A scene preview renders just that section. A full rebuild reuses cached visuals and narration for unchanged scenes.

To bring your own narration, choose **Explainers → New explainer → Paste script**. Enter a title and paste the words you want narrated. SutraMotion preserves those words, uses blank lines as narration beats, and supports `## Chapter` and `### Scene title` headings. The duration follows the script and narration. Scene planning and rendering run locally, and scripts can be up to 200,000 characters. Use the CLI equivalent with `sutramotion explainer "My video title" --script narration.txt`.

Open **Chapters and scene editor** to reorder chapters, change scene narration, or add a visual cue. A cue can match a phrase in the selected narration section and advance the diagram to a chosen position. WhisperX times captions and cues against speech. Fast draft timing estimates locations from the script. YouTube exports embed chapters and optional English subtitles, with text chapter marks and caption sidecars included. An audio true-peak failure can trigger a remaster that copies the finished video stream. The draft panel reports render notes, timing, the final encoding device and scene cache reuse.

Choose from eight visual presets or save a palette as a reusable style. Upload an image or a short MP4/MOV reference to extract colors. Add a photo, a WAV or MP3 music bed, an animated guide, or a local narrator. The Episodes field creates up to four short films with a shared visual style. The target duration guides the script and can vary with narration and transitions.

New explainers use background music by default. To add a soft tap at a specific moment, choose **Music and marked sound cues** or **Marked sound cues only**, then set `sound: true` on the matching entry under `visual_beats` in the storyboard. Scene changes and ordinary narration cues are silent.

To edit footage, supply an English MP4/MOV presenter recording and optionally a screen recording synchronized to the same starting point. Each input can be up to 36 MB. SutraMotion uses the first two minutes, transcribes the presenter with faster-whisper, then selects the cuts, keeps the original speech, and adds captions and graphic callouts. A footage project is a single episode. Review the transcript and the cuts before sharing a draft.

### Local storyboard model

Start an OpenAI-compatible local endpoint. The default endpoint is LM Studio at `http://127.0.0.1:1234/v1` with a model identifier of `sutramotion-storyboard`. Load the installed Gemma 3 12B Instruct model on the CPU:

```sh
lms server start --bind 127.0.0.1 --port 1234
lms load gemma-3-12b-it --gpu off --identifier sutramotion-storyboard -c 8192
```

Use `SUTRAMOTION_LLM_URL` and `SUTRAMOTION_LLM_MODEL` to select a different local provider. Use `sutramotion explainer --help` for the CLI, including authored JSON plans and foreground rendering.

### Optional local ComfyUI artwork

To show **Generate scene artwork**, start your local ComfyUI instance and set `SUTRAMOTION_COMFYUI_URL=http://127.0.0.1:8188` for both SutraMotion's web process and worker. The connector uses the installed `DreamShaper_8_pruned.safetensors` checkpoint by default. ComfyUI can resolve it through its existing shared model directory in `extra_model_paths.yaml`. Set `SUTRAMOTION_COMFYUI_CHECKPOINT` to select another compatible image checkpoint. When you generate artwork, the worker places it in the selected scene and queues a scene preview. Choose **Short cutaway** in the scene editor to show the generated still briefly with a slow push-in and return to the diagram. Existing training claims pause new artwork requests.

See the six [explainer workflow references](docs/explainer-samples.md).

For a new checkout, install the core packages in a Python 3.11 or newer virtual environment with `pip install -e '.[dev]'`. See [provider setup](docs/providers.md) for local speech dependencies.

On Linux, the configured automatic encoder can use separate AMD GPU lanes for YouTube and Reel. **CPU only** keeps software rendering and encoding available without the hardware scheduler. See [GPU operation](docs/gpu.md) for calibration and fallback behavior. The [verification checklist](Reference_doc/checklist.md) tracks the original specification and the remaining acceptance checks.

### Windows CPU setup

Install Python and put FFmpeg and FFprobe on PATH, then run `py -m venv .venv` and `.venv\Scripts\python.exe -m pip install -e .`. Use `.venv\Scripts\sutramotion.exe` for the studio and worker. Set `SUTRAMOTION_MODEL_ROOT` to the local speech-model directory and install optional providers in their documented virtual environments. Native Windows uses software video encoding. AMD VAAPI encoding and ROCm lane calibration use the Linux path.

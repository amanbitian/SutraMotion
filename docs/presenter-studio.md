# Presenter Studio

Open **Presenter Studio → Video Editor**. Start with an existing clone render to compose a video without using a model. Use **Add scene** to assemble a sequence, **Preview scene** on the scene you want to check, and **Queue video** to export. Finished jobs provide MP4 playback, download, and a quality report. The worker checks decoding, frame count, format, audio timing, and the embedded caption track before making the video available. A retry can reuse completed narration and lip sync from the original job. Saved projects keep each revision, and a saved template can be copied into a new project.

Each scene can use a clone render, a presenter take, a talking photo, or a segment from a translated recording. Choose a voice and presenter per scene to script alternating speakers. Scenes support full screen, side by side, a corner bubble, or a hidden presenter. The editor accepts image and MP4/MOV backgrounds, color, a logo, pronunciation substitutions, and embedded caption tracks. The solid backdrop control removes a selected color with chroma key. A rendered Three.js scene can be imported as a video background.

Open **Voice Cloning** to import or record a voice reference, save a voice profile, or train an adapter. Use **Avatar Creation** to import a video take, adjust its framing, or preview an avatar using a saved take or photo. Separate avatar profile names can identify recorded looks or performances. Voice profiles can use delivery direction or continuation from an exact transcript. Local profiles are stored by SutraMotion. Existing clone profile and render records are read from the clone database.

Use **Draft a script with Dual GPU Studio** for an idea. **Document to video → Open in presenter editor** opens the reviewed narration from a PDF with selectable text, DOCX, TXT or Markdown. CSV batches substitute column placeholders in titles, narration and captions and queue each video separately. Use the job list to cancel or retry individual outputs.

For translation, import a presenter recording, choose a language, and draft translated scenes. Review the text before rendering. The worker fits the new narration to source segment lengths, then runs MuseTalk on each source segment. Talking photos use MuseTalk lip movement on a still image. Voice training uses separate training and validation recordings. A completed adapter can be downloaded and selected with the same voice profile version in the editor.

## Runtime setup

On Windows, SutraMotion resolves the clone's existing model paths from its `.studio/engines.json` file. `HIP_PATH` points to the installed AMD ROCm SDK. The engine launcher matches the configured PCI bus with Dual GPU Studio's hardware report and the HIP device inventory. It verifies that HIP exposes only that GPU, locks the SutraMotion lane, and monitors telemetry while the process runs. The Windows admission checks currently reserve 12 GiB of free VRAM for VoxCPM, 10 GiB for MuseTalk, and 14 GiB for training, along with 10 GiB of free system RAM.

Voice, lip-sync and training run on the R9700 (`config/gpu.yaml`). The RX 9070 XT drives the desktop and rarely has that much free memory. Before a job uses the R9700, SutraMotion asks Dual GPU Studio to unload the chat model there (running requests finish first). It then leases the lane so nothing loads meanwhile. When the worker job ends, even after a failure, it releases the lease and loads the same model again. A film with many scenes borrows the card once. While the lane is leased, chat requests to Dual GPU Studio are refused with a "lane unavailable" message.

Stock narration uses Kokoro voices for English, Hindi, Spanish, French, Italian and Portuguese. Kokoro has no German voice, so a German scene needs a cloned voice, or espeak-ng installed on the PATH.

On Linux, configure the calibrated scheduler and point `SUTRAMOTION_VOXCPM_PYTHON`, `SUTRAMOTION_VOXCPM_MODEL`, `SUTRAMOTION_MUSETALK_PYTHON`, `SUTRAMOTION_MUSETALK_REPO`, and `SUTRAMOTION_VOXCPM_TRAINING_REPO` at installed environments and weights. Those variables can also override the Windows defaults. Set `SUTRAMOTION_CLONE_DATABASE` to use a different clone database. Recording translation uses the local faster-whisper checkpoint under `SUTRAMOTION_MODEL_ROOT`. An optional `SUTRAMOTION_WHISPER_PYTHON` selects its interpreter. All script drafting and text translation use the Dual GPU Studio gateway.

## Verification and remaining work

The scene editor has rendered and streamed a two-scene film from existing presenter renders. Automated worker tests cover personalization, project revisions, image backgrounds, branding, audio and video decoding, captions, and retries after a simulated lip-sync or export failure. A fresh Windows R9700 test generated speech with VoxCPM2, synchronized a sample presenter take with MuseTalk, and completed the final video with media checks. Talking photos, translated lip sync, trained adapters, and word-level alignment of cloned speech still need end-to-end hardware tests.

The **Interactive illustrated avatar** answers questions through Dual GPU Studio and animates the existing SutraMotion rig during playback using an installed English speech voice in the browser. Photoreal live lips and streaming cloned speech remain open. Automatic matting for ordinary backgrounds and generated gestures, expressions and outfit changes also remain open. The editor supports switching recorded profiles and takes between scenes.

The authenticated endpoints are described in the local SutraMotion OpenAPI document. Editor routes sit under `/api/presenter-studio/editor` and use the same authentication, queue, and result files as the UI.

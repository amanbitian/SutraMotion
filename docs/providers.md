# Speech providers

The core app runs provider programs as subprocesses. Each model environment uses CPU PyTorch in this workspace. Downloaded models are under `/media/pratap/Models/SutraMotion`. `SUTRAMOTION_MODEL_ROOT` can point Qwen, Chatterbox and WhisperX at another model library.

| Provider | Environment | Use |
| --- | --- | --- |
| Kokoro-82M | `.venv-tts-kokoro` | Draft narration, selected in both starter projects |
| eSpeak NG | System binary or `data/tools/espeak/usr/bin/espeak-ng` | CPU draft fallback |
| Qwen3-TTS 0.6B and 1.7B Base | `.venv-tts-qwen` | Cloned narration. Configure the model as `0.6b` or `1.7b`. |
| Chatterbox | `.venv-tts-chatterbox` | Blind CPU comparison using its built-in voice |
| WhisperX and local wav2vec2 | `.venv-align` | Forced alignment against the script. Select `whisperx` for a project in Settings. |
| Proportional timing | Core environment | Default word timing and WhisperX fallback |

Qwen3-TTS reads `ref.wav` and its exact transcript from `ref.txt` under `private/voices/<voice>`. The default voice directory is `presenter_v1`. The package and local weights passed CPU smoke tests with synthetic references. Production releases require current accepted takes, approved facts, a populated private denylist, and the configured approved rig.

WhisperX uses a local `wav2vec2-base-960h` checkpoint and NLTK `punkt_tab` data. Set `SUTRAMOTION_NLTK_DATA` to override the default private path `~/.local/share/sutramotion/nltk`. The downloaded faster-whisper checkpoint is present for transcription workloads. Current word alignment uses the known script and wav2vec2.

Run `.venv/bin/sutramotion voice bakeoff --providers kokoro,espeak,chatterbox` to produce randomized WAV labels, timing results, and a score sheet. For script drafting, configure the project LLM endpoint and model or set `SUTRAMOTION_LLM_URL` (a loopback URL ending in `/v1`) and `SUTRAMOTION_LLM_MODEL`. Drafts are validated and saved separately from production storyboards.

## AI Video Editor speech and vision

The editor uses the same local faster-whisper worker for ASR and can select a separately installed whisper.cpp CPU binary. The optional vision operation uses the current local gateway and an explicitly configured image-capable model, with decoded frame samples labeled by source timestamp. Manual and rule-based editing work without model setup. See the [editor provider settings](ai-editor/setup.md) and [observed verification](ai-editor/verification.md).

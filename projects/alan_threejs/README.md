# Alan · Inside one answer

A short explainer that follows a spoken answer through Alan's local interview workflow. The source is the [existing Alan script](../film_d61b27fe40ca_1/script.txt). The Three.js renderer outputs a high-detail 1920×1080 video, plus English captions.

[beats.json](beats.json) contains the narration and on-screen copy. Three.js animates the two GPU paths according to the narration timeline. SutraMotion's Kokoro worker generates the voice, and SutraMotion assembles the audio timing and captions.

## Render

Install the pinned JavaScript dependencies with `npm ci --prefix projects/alan_threejs`. Use a Python environment with SutraMotion, Kokoro, and SoundFile installed. Put FFmpeg on PATH or install `imageio-ffmpeg` in that environment. Then run from the workspace root.

```powershell
.venv-win/Scripts/python.exe projects/alan_threejs/render.py <path-to-local-Kokoro-model-directory>
```

The local model directory needs `config.json`, `kokoro-v1_0.pth`, and `voices/af_heart.pt`. By default the renderer uses installed Chrome. Set `ALAN_BROWSER` to use another Chromium executable or `ALAN_SOFTWARE_GL=1` to use Chromium's software WebGL renderer. The MP4, narration, captions, and timeline go into `build/`. 

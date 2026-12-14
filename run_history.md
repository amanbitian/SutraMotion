# Local video run history

Run records link to files on this workstation. Media, model replies, source samples, and render evidence live under `cache/`. The older records vary by run. Full prompt and response logging begins with the autonomous beach comparison.

## Mangalore cinematic films

Both films use October trip footage from `E:/Drone shots/Mangalore trip`. The run indexed 62 video files and prepared 49 candidate windows from 20 flights. Each model received the same three stills per window and independently proposed 24 shots. The runner enforced the soundtrack grid and resolved repeated selections automatically.

| Setting | Value |
| --- | --- |
| Picture | 1920 × 1080, 16:9, 30 fps, duration 4:27 |
| Framing | Contain the original image, including 4:3 footage and any DJI telemetry. Zero added text |
| Audio | Original locally synthesized 80 BPM instrumental, stereo 48 kHz, common to both cuts |
| Model inference | Local Dual GPU Studio at `127.0.0.1:18098/v1`, mode `single_gpu`, R9700 lane, 16,384-token context |
| Planning | JSON schema, maximum 1,100 output tokens per request, up to three attempts, trim increments of 750 ms |
| Excerpt encoding | FFmpeg `libx264`, CRF 18, `veryfast`, 30 fps, native aspect ratio at 1080 pixels high |
| Final encoding | SutraMotion FFmpeg CPU, H.264 and stereo AAC |
| Wall time | 13 min 16 sec for both films, including sample preparation, score, model loading, imports, rendering, and checks |

| Model | Planning | Render and verification | Records |
| --- | --- | --- | --- |
| Gemma 4 31B Vision Q4_K_M | 29.66 s, one attempt, three automatic substitutions, 11 source flights | 191.3 s | [Video](cache/mangalore-local-films/Mangalore-Cinematic-Gemma.mp4) · [Recovered request metadata](cache/mangalore-trend-reels/historical-recovery/Gemma-requests.json) · [Recovered plan](cache/mangalore-trend-reels/historical-recovery/Gemma-plan.json) · [Export manifest](cache/mangalore-local-films/Gemma-export.json) |
| Qwen 4 35B-A3B Vision UD-Q4_K_XL | 25.20 s over two attempts, one automatic substitution, nine source flights | 188.3 s | [Video](cache/mangalore-local-films/Mangalore-Cinematic-Qwen.mp4) · [Recovered request metadata](cache/mangalore-trend-reels/historical-recovery/Qwen-requests.json) · [Recovered plan](cache/mangalore-trend-reels/historical-recovery/Qwen-plan.json) · [Export manifest](cache/mangalore-local-films/Qwen-export.json) |

The later reel run wrote its replies into this run’s log directory. The linked 4:27 plans were recovered from the saved SutraMotion revisions. The original 4:27 prompt, timing records, and exports are available. The raw replies from that run are unavailable. [Recovery script](cache/mangalore-trend-reels/recover_previous.py)

[Exact prompt](cache/mangalore-local-films/Prompt.md) · [Source inventory](cache/mangalore-local-films/inventory.json) · [Sample windows](cache/mangalore-local-films/candidates.json) · [Score](cache/mangalore-local-films/Mangalore-Chill-Score.wav) · [Run configuration and orchestration](cache/mangalore-local-films/run.py) · [Media and score configuration](cache/mangalore-local-films/media_run.py) · [Gateway and model configuration](cache/beach-local-model-trial/trial.toml) · [SutraMotion project and job IDs](cache/mangalore-local-films/studio.json) · [Run log](cache/mangalore-local-films/run.log) · [Run summary](cache/mangalore-local-films/run-summary.json)

## Mangalore 90-second travel reels

Both models received the same 49 candidate windows from the Mangalore trip and the same 24-slot beat grid. The first 1.5 seconds use a visual hook. Subsequent cuts alternate scale and energy before longer closing holds. The format and hook follow the linked Reels guidance. [Meta Reels guidance](https://fa-ir.facebook.com/business/learn/lessons/create-fb-ig-reels) · [Travel editing benchmarks](https://blossai.com/blog/travel-tactic-benchmarks)

| Setting | Value |
| --- | --- |
| Picture | 1080 × 1920, 9:16, 30 fps, exactly 1:30, 24 shots |
| Framing | Center the whole original frame over a darkened, defocused extension. Keep any baked-in DJI telemetry and add zero text |
| Audio | Shared original 120 BPM instrumental, stereo 48 kHz, target −14.5 LUFS and −1.6 dBTP. Source audio muted. Cut boundaries use 500 ms beat increments |
| Model inference | Local Dual GPU Studio `127.0.0.1:18098/v1`, `single_gpu`, R9700 lane, 16,384-token context. JSON schema, temperature 0.4, up to 1,100 output tokens per request |
| Clip preparation | FFmpeg `libx264`, CRF 18, `veryfast`, 30 fps. Trim offsets in 750 ms steps. Affected excerpts were rebuilt at timestamp zero with an exact frame count |
| Final export | SutraMotion FFmpeg CPU `libx264` with stereo AAC in MP4. Both exports passed full decode and profile checks |

| Model | Final plan | Records |
| --- | --- | --- |
| Gemma 4 31B Vision Q4_K_M | 29.56 s planning, 11 source flights, four automatic substitutions | [90-second reel](cache/mangalore-trend-reels/Mangalore-90s-Reel-Gemma.mp4) · [Requests and raw reply](cache/mangalore-trend-reels/Gemma-requests.json) · [Plan](cache/mangalore-trend-reels/Gemma-plan.json) · [Export manifest](cache/mangalore-trend-reels/Gemma-export.json) |
| Qwen 4 35B-A3B Vision UD-Q4_K_XL | 13.69 s planning, nine source flights, four automatic substitutions | [90-second reel](cache/mangalore-trend-reels/Mangalore-90s-Reel-Qwen.mp4) · [Requests and raw reply](cache/mangalore-trend-reels/Qwen-requests.json) · [Plan](cache/mangalore-trend-reels/Qwen-plan.json) · [Export manifest](cache/mangalore-trend-reels/Qwen-export.json) |

[Exact system and user prompts](cache/mangalore-trend-reels/Prompt.md) · [Run configuration and beat grid](cache/mangalore-trend-reels/Configuration.json) · [Full gateway configuration](cache/mangalore-trend-reels/Gateway.toml) · [Runner](cache/mangalore-trend-reels/reel.py) · [Score](cache/mangalore-trend-reels/Mangalore-Coastline-120BPM.wav) · [Score settings and synthesis](cache/mangalore-trend-reels/music.py) · [SutraMotion project and revision IDs](cache/mangalore-trend-reels/studio.json) · [Full process log](cache/mangalore-trend-reels/Run.log) · [First attempt](cache/mangalore-trend-reels/First-attempt-summary.json) · [Second attempt](cache/mangalore-trend-reels/Second-attempt-summary.json) · [Frame-timing recovery](cache/mangalore-trend-reels/Preparation-recovery.json) · [Completed run summary](cache/mangalore-trend-reels/Run-summary.json)

The sampled model inputs are saved as seven contact sheets. [1](cache/mangalore-trend-reels/source-board-01.jpg) · [2](cache/mangalore-trend-reels/source-board-02.jpg) · [3](cache/mangalore-trend-reels/source-board-03.jpg) · [4](cache/mangalore-trend-reels/source-board-04.jpg) · [5](cache/mangalore-trend-reels/source-board-05.jpg) · [6](cache/mangalore-trend-reels/source-board-06.jpg) · [7](cache/mangalore-trend-reels/source-board-07.jpg)

### Full-screen vertical versions

Gemma and Qwen reviewed three frames per shot and chose a centered crop for all 24 shots in each reel. The 9:16 picture fills the screen without a surrounding background. The 1080 × 1920 canvas, 30 fps, original 1:30 sequence, and 120 BPM soundtrack carry over from the earlier versions. The crop removes parts of the sides, which can include edge telemetry. SutraMotion rendered these as separate project revisions.

| Model | Records |
| --- | --- |
| Gemma 4 | [Full-screen reel](cache/mangalore-fullscreen-reels/Mangalore-Fullscreen-Gemma.mp4) · [Crop plan](cache/mangalore-fullscreen-reels/Gemma-framing-plan.json) · [Raw reply](cache/mangalore-fullscreen-reels/Gemma-framing-requests.json) · [Export manifest](cache/mangalore-fullscreen-reels/Gemma-export.json) |
| Qwen 4 | [Full-screen reel](cache/mangalore-fullscreen-reels/Mangalore-Fullscreen-Qwen.mp4) · [Crop plan](cache/mangalore-fullscreen-reels/Qwen-framing-plan.json) · [Raw reply](cache/mangalore-fullscreen-reels/Qwen-framing-requests.json) · [Export manifest](cache/mangalore-fullscreen-reels/Qwen-export.json) |

[Exact prompt](cache/mangalore-fullscreen-reels/Prompt.md) · [Configuration](cache/mangalore-fullscreen-reels/Configuration.json) · [Gateway configuration](cache/mangalore-fullscreen-reels/Gateway.toml) · [Runner](cache/mangalore-fullscreen-reels/fullscreen.py) · [Project and revision IDs](cache/mangalore-fullscreen-reels/studio.json) · [Process log](cache/mangalore-fullscreen-reels/Run.log) · [Run summary](cache/mangalore-fullscreen-reels/Run-summary.json)

## Earlier DJI beach runs

| Run | Videos | Prompt, configuration, and evidence |
| --- | --- | --- |
| Qwen 3.5 9B versus Qwen 4 | [9B smoke test](cache/dji-beach-qwen/Qwen-3.5-9B-smoke-test.mp4) · [9B edit](cache/dji-beach-qwen/Qwen-3.5-9B-beach-edit.mp4) · [Qwen 4 edit](cache/dji-beach-qwen/Qwen-4-beach-edit.mp4) · [Side by side](cache/dji-beach-qwen/DJI-beach-side-by-side.mp4) | [Gateway settings](cache/dji-beach-qwen/gateway.toml) · [Smoke test](cache/dji-beach-qwen/smoke-report.json) · [9B plan](cache/dji-beach-qwen/Qwen-3.5-9B-plan.json) · [Qwen 4 plan](cache/dji-beach-qwen/Qwen-4-plan.json) · [9B export](cache/dji-beach-qwen/Qwen-3.5-9B-export.json) · [Qwen 4 export](cache/dji-beach-qwen/Qwen-4-export.json) |
| Coastal Rush portrait variants | [First cut](cache/coastal-rush-reel/Coastal-Rush-Reel.mp4) · [Final reel](cache/coastal-rush-reel/Coastal-Rush-Final-Reel.mp4) · [Full telemetry](cache/coastal-rush-reel/Coastal-Rush-Full-Telemetry-Reel.mp4) · [Native portrait with telemetry](cache/coastal-rush-reel/Coastal-Rush-Portrait-Original-HUD.mp4) · [Shararat-ready silent version](cache/coastal-rush-reel/Coastal-Rush-Shararat-Ready-Silent.mp4) · [Clean first pass](cache/coastal-rush-reel/Coastal-Rush-Clean-Pass1.mp4) · [Clean candidate](cache/coastal-rush-reel/Coastal-Rush-Clean-Candidate.mp4) | [Planner and prompt](cache/coastal-rush-reel/plan.py) · [Model selection](cache/coastal-rush-reel/model-selection.json) · [Plan](cache/coastal-rush-reel/qwen4-reel-plan.json) · [Beat verification](cache/coastal-rush-reel/final-beat-verification.json) · [Native portrait project](cache/coastal-rush-reel/native-portrait-project.json) · [Telemetry verification](cache/coastal-rush-reel/full-telemetry-verification.json) |
| Cinematic widescreen | [80-second video](cache/beach-cinematic-widescreen/DJI-Beach-Cinematic-Widescreen.mp4) | [Prompt and model setup](cache/beach-cinematic-widescreen/choose_shots.py) · [Qwen draft](cache/beach-cinematic-widescreen/qwen4-original-shot-plan.json) · [Final timeline plan](cache/beach-cinematic-widescreen/widescreen-shot-plan.json) · [Score script](cache/beach-cinematic-widescreen/score.py) · [Export manifest](cache/beach-cinematic-widescreen/widescreen-export-report.json) · [Quality check](cache/beach-cinematic-widescreen/widescreen-quality-check.json) |
| Shoreline Flights | [67-second video](cache/beach-second-cut/DJI-Beach-Shoreline-Flights.mp4) | [Prompt and model setup](cache/beach-second-cut/direction.py) · [File review](cache/beach-second-cut/qwen-file-census.json) · [Qwen proposal](cache/beach-second-cut/qwen-edit-proposal.json) · [Final plan](cache/beach-second-cut/final-edit.json) · [Score script](cache/beach-second-cut/score.py) · [Export manifest](cache/beach-second-cut/export-report.json) · [Quality check](cache/beach-second-cut/verification.json) |
| Autonomous beach comparison | [Gemma cut](cache/beach-local-model-trial/DJI-Beach-Autonomous-Gemma.mp4) · [Qwen recovery cut](cache/beach-local-model-trial/DJI-Beach-Autonomous-Qwen.mp4) | [Detailed comparison](cache/beach-local-model-trial/Edit-log.md) · [Common planner and prompt](cache/beach-local-model-trial/director.py) · [Gateway configuration](cache/beach-local-model-trial/trial.toml) · [Gemma requests](cache/beach-local-model-trial/Gemma-requests.json) · [Qwen requests](cache/beach-local-model-trial/Qwen-requests.json) · [Qwen recovery requests](cache/beach-local-model-trial/Qwen-recovery-requests.json) · [Gemma verification](cache/beach-local-model-trial/Gemma-verification.json) · [Qwen verification](cache/beach-local-model-trial/Qwen-verification.json) |

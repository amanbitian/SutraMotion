# SutraMotion — Build Spec v4 (spec.md)

> **Document set.** This repository is built from five documents. When they disagree, the higher one wins:
>
> 1. `spec.md` — **what** SutraMotion must do (this file; the source of truth).
> 2. `architecture.md` — **how** the parts fit, with schemas and reference code.
> 3. `dual_gpu_connection.md` — the dual-GPU service: requirements, protocol and reference code.
> 4. `plan.md` — **in what order** to build it, step by step, with tests.
> 5. `checklist.md` — **how to prove** each feature exists; tick an item only when its verification passes.
>
> Product name: **SutraMotion** everywhere (Python package `sutramotion`, CLI `sutramotion`, the SutraMotion web app). Do not invent other product or module names.
>
> SutraMotion is the product name. The example storyboard explains an unnamed language model.


Version 4 · 22 Nov 2026 · Owner: Aman Pratap

## Summary: what v4 changes

SutraMotion is a local, dual-GPU video production app that turns approved scripts into branded YouTube explainers and Instagram Reels, run from a web app that matches the SutraMotion logo. v4 keeps v3's foundations (audio-first timing, scene-level caching, fact gating, fallback-first build). It adds your review suggestions, a dual-GPU scheduler, a team web app, a second output format, and features borrowed from proven open-source projects.

| Area | v3 | v4 | Why |
| --- | --- | --- | --- |
| Name and package | Unnamed prototype | **SutraMotion** everywhere: Python package `sutramotion`, CLI `sutramotion`, the SutraMotion web app | One product name everywhere |
| GPUs | One guard, training lock blocks all GPU work | Two GPU lanes, each card reserved by UUID; the scheduler owns its worker processes; training declares which cards it holds | Both cards work in parallel; training on one card no longer blocks the other |
| Draft vs release | `--draft` flag only | Two build classes. Placeholder voice and avatar are draft-only; private facts block every render; release needs accepted cloned-voice takes | A test build can never be published by mistake |
| Approval | Per scene + final video | Bound to the exact release bundle: video, captions and thumbnail hashes per format; any edit reopens it | What was approved is exactly what ships |
| Recovery | Cache resume | Resume only from verified artifacts; retakes add candidates; GC never deletes accepted takes or approved bundles | Approved work survives crashes and cleanups |
| Interface | CLI only | CLI plus the SutraMotion web app: ideas board, production control, frame-accurate review comments, live progress and GPU status | Team control, idea sharing, progress tracking |
| Formats | 16:9 only | Format profiles: YouTube 16:9 and Reels 9:16 from one storyboard, sharing narration audio | One script, two platforms |
| Captions | Sentence-level SRT | Plus word-level animated captions for Reels, aligned to the known script | Reels are mostly watched with sound off |
| Draft voice | espeak-ng | Kokoro-82M (Apache-2.0) for drafts; espeak-ng as last resort | Drafts sound good enough to review pacing |
| Look | Neutral dark style | Brand system from the logo: indigo, saffron, ember, gold, parchment; Warli-style motifs | App and videos match the brand |
| B-roll | Out of scope | Optional GPU worker with its own visual acceptance test; never required for export | AMD reports a Wan2.2 colour issue on some Radeon cards including the R9700 |

**First production milestone:** one 30-second scene (presenter plus Transformer diagram) in your cloned voice, with animated avatar, captions and thumbnail, exported as both 16:9 and 9:16 and approved as a release bundle. The full 85-second explainer is a separate script and production milestone after that.

**Single-pass definition of done:** with no GPU, no voice model and no LLM, `sutramotion build projects/fixture_demo --format all` produces draft MP4s for both formats, SRT, thumbnails and manifest; the web app shows the build live; all tests pass. Switching to real providers changes config only.

## Build contract and design principles

These fifteen rules are binding on the implementation. When a design choice is unclear, the rule higher in the list wins.

1. **Fallback-first.** Every provider ships with a working fallback in the same build. The default config uses fallbacks only, and the end-to-end test runs with fallbacks only.
2. **Fail closed on facts and privacy, fail soft on media.** A fact, privacy or schema error blocks the build. A media failure falls back and records a warning in the manifest.
3. **Drafts can never ship.** Anything produced with a placeholder voice, placeholder avatar or draft fact is a draft build, watermarked, and cannot enter a release bundle.
4. **Declarative inputs, compiled plan.** YAML files go in, are validated, and are compiled by a pure function into `plan.json`. No pipeline node reads YAML directly.
5. **One source of truth for facts.** Numbers reach narration, captions, diagrams and thumbnails only through fact references.
6. **Narration is the timing authority.** Video length follows audio length, snapped up to whole frames. Audio is never stretched.
7. **Content-addressed everything.** A node's output location is the hash of its inputs. Same inputs, same output, no recomputation.
8. **Templates are code, storyboards are data.** Manim templates are parameterised Python classes. Neither the LLM nor a storyboard can introduce new Python at runtime.
9. **CPU-only core.** The core pipeline never needs a GPU. GPU work happens only in workers the scheduler starts, on a card it has reserved.
10. **Training wins its cards.** A card that training has declared is never used by SutraMotion until training releases it.
11. **Isolated heavy dependencies.** PyTorch-based providers run in their own virtual environments as subprocess workers. The core and web environments never import torch.
12. **The web app is a client.** The UI calls the same service layer as the CLI; it never runs media work in the web process.
13. **Approvals bind to content.** An approval is stored against content hashes, so any edit reopens it automatically.
14. **Reproducible by manifest.** Every render records config hash, fact snapshot, git commit, tool versions, model file hashes, GPU UUIDs used and every node hash.
15. **Accepted takes, not regeneration.** TTS output is not bit-reproducible, so accepted takes are pinned and reused. A retake adds a new candidate; it never replaces one.

## System architecture

SutraMotion is a web app and CLI over one service layer. A worker daemon compiles YAML into a plan, renders audio first, then derives visuals, avatar and captions per format from the audio's cue maps, while a GPU scheduler runs each card as its own lane.

```mermaid
flowchart TB
  subgraph Clients
    WEB["Web app<br/>ideas · storyboard · review · queue · GPU panel · publish"]
    CLI["CLI: sutramotion<br/>same service layer"]
  end
  TRAIN["Training job<br/>declares the GPUs it uses"]
  SVC["Services · SQLite job queue · worker daemon<br/>(web process never runs media)"]
  COMP["Compiler (fails closed)<br/>facts · tense · comparison · privacy lints · build class → plan.json"]
  GPU["GPU scheduler<br/>cards reserved by UUID<br/>R9700: tts, align, broll<br/>9070 XT: drafter, critic"]
  AUDIO["Audio engine = timing source<br/>Kokoro* · recorded · Qwen3-TTS clone · WhisperX align<br/>→ scene.wav · cuemap.json · words.json"]
  VIS["Visuals per format<br/>Manim 16:9 + 9:16 · brand sting · end card"]
  AV["Avatar + captions<br/>visemes · 2D rig · word-level ASS captions"]
  FMT["Format profiles<br/>youtube 1920x1080 · reel 1080x1920"]
  ASM["Composite + assembly per format<br/>overlay + caption burn-in · stream-copy concat · loudnorm −14 LUFS"]
  QC["Quality gates<br/>per-format QC · privacy re-scan · draft vs release"]
  BUN["Release bundle → publish<br/>approval bound to video + captions + cover hashes"]
  WEB --> SVC
  CLI --> SVC
  SVC --> COMP --> AUDIO
  TRAIN -- claims --> GPU
  GPU -- lanes --> AUDIO
  AUDIO -- cue map --> VIS
  AUDIO -- audio, words --> AV
  VIS --> ASM
  AV --> ASM
  FMT --> ASM
  ASM --> QC --> BUN
```
*\* = draft-only fallback. Every node is cached by a hash of its inputs, so runs resume and rebuild only what changed.*

Read top to bottom: nothing renders until the compiler passes, every visual waits on the audio engine because the cue map is its clock, and nothing ships without an approved release bundle.

### Process boundaries

| Process | Runs | Environment |
| --- | --- | --- |
| `sutramotion serve` | FastAPI API, Server-Sent Events, built front end | Core `.venv` |
| `sutramotion worker` | Job queue, compiler, executor, light nodes (audio assembly, captions, covers, QC), GPU scheduler | Core `.venv` |
| Manim render | One subprocess per scene per format, in parallel up to the CPU cap | Core `.venv` |
| Avatar render | One subprocess per scene per format, streaming frames to FFmpeg | Core `.venv` |
| Kokoro worker | Persistent, CPU | `.venv-tts-kokoro` |
| GPU workers (Qwen3-TTS, WhisperX, llama-server, vision critic, B-roll) | Persistent, pinned to one card by UUID, started and stopped by the scheduler | Provider venvs or binaries |
| FFmpeg, espeak-ng, Rhubarb | Short-lived binaries via `media/` or a provider | System |
| External LLM server | LM Studio or any OpenAI-compatible server; detected, not controlled | External |

## Open-source building blocks

No existing project does what SutraMotion needs (fact-gated technical explainers, frame-exact sync, approval bundles, dual-GPU AMD). Several do parts of it well. SutraMotion borrows code only from permissively licensed projects (MIT, BSD, Apache), and only ideas from copyleft or restricted ones.

| Project | License | What we borrow | How | SutraMotion layer on top |
| --- | --- | --- | --- | --- |
| [MoneyPrinterTurbo](https://www.github.com/harry0703/MoneyPrinterTurbo/blob/main/README-en.md) | MIT | 9:16 and 16:9 output presets, batch variants (render several, pick the best), subtitle styling options, API and web UI separated from the engine | Ideas plus small code pieces with attribution | Variants become **hook variants** for Reels (alternative first 3 seconds) rendered on the cached body; every variant passes fact gates |
| [OpenMontage](https://github.com/calesthio/OpenMontage) | AGPL-3.0 | Live "Backlot" production board, named pipelines with checkpoint approval gates, cost shown before committing | **Ideas only.** Copying AGPL code into a web app obliges you to publish your source to its users | SutraMotion's live board shows per-node progress, GPU lanes and an estimated render time before you press Build |
| [Code2Video](https://github.com/showlab/Code2Video) | MIT | Planner, coder and critic agents; a critic that inspects rendered frames | Pattern | Optional **visual critic**: a local vision model reviews key frames after the deterministic bounds checks pass, and only flags |
| [TheoremExplainAgent](https://github.com/TIGER-AI-Lab/TheoremExplainAgent) | MIT | Storyboard planner, RAG over Manim docs | Pattern | A **dev-time template assistant** that drafts new Manim templates as pull requests with tests; never runs inside a build |
| [Revideo](https://github.com/midrender/revideo) | MIT | Browser `<Player/>` previews with live inputs; parallel headless rendering | Evaluate later | Candidate engine for brand motion (intro sting, lower thirds) if Manim proves limiting; telemetry off via `DISABLE_TELEMETRY=true` |
| [WhisperX](https://github.com/m-bain/whisperx) | BSD | Forced alignment for word-level timestamps | Library | Aligns against the **known script**, not a guessed transcript, then snaps word times to frames for animated captions and spoken-number QA |
| [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) | Apache-2.0 | Small, fast CPU text-to-speech | Library | Default **draft voice**; cannot clone, so it is draft-only by rule |
| [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS) | Apache-2.0 | Voice cloning from a short reference | Library (worker) | Release voice after the bake-off, pinned takes |
| [Rhubarb Lip Sync](https://github.com/DanielSWolf/rhubarb-lip-sync) | MIT | Mouth shapes from audio | Binary | Smoothed, frame-snapped, overridable visemes |

### Considered and not used

| Project | Reason |
| --- | --- |
| [Remotion](https://www.remotion.dev/docs/license/faq) | Free only for individuals and companies of up to 3 people; a growing team would need a paid company license |
| ShortGPT | License unclear: listed as MIT in some places, but copies carry a two-tier commercial license; also self-described as experimental |
| Caption apps (pycaps, ai-video-captions) | Good style references (word pop, karaoke highlight); licenses not verified, so styles are re-implemented in SutraMotion's own ASS caption generator |

Before copying any code, record the source URL, commit and license in `THIRD_PARTY.md`; the build fails if a vendored file lacks an entry.

## Technology stack

The engine is Python 3.11, Manim Community and FFmpeg; the web app is FastAPI plus a React front end. Versions are pinned in `uv.lock` and `package-lock.json`, and actual versions are recorded in every render manifest.

| Component | Choice | Environment | Role | Notes |
| --- | --- | --- | --- | --- |
| Language and envs | Python 3.11, `uv` | all | Engine, API, workers | One `uv` project for core, one per torch provider |
| CLI | Typer + Rich | core | `sutramotion` command | Exit codes in the CLI section |
| Schemas | Pydantic v2, `extra="forbid"` | core | Inputs, plan, cue maps, API models | `model_json_schema()` also feeds the LLM and the front end's TypeScript types |
| YAML | ruamel.yaml | core | Round-trip editing | Keeps comments when the UI or LLM rewrites a file |
| Diagrams | Manim Community (latest 0.19+ at install) | core | Technical scenes, both layouts | `Text`/`MarkupText` only; no LaTeX |
| Media | FFmpeg 6.1 with libass | system | Resample, overlay, concat, loudnorm, ASS caption burn-in, mux, probe | One wrapper module |
| Arrays and images | NumPy, Pillow, soundfile | core | Audio assembly, avatar, thumbnails |  |
| Draft TTS | Kokoro-82M | `.venv-tts-kokoro` | Draft narration | Apache-2.0, runs on CPU |
| Last-resort TTS | espeak-ng | system | Used only if Kokoro is missing |  |
| Recorded narration | WAV files | core | Quality baseline | Release-eligible |
| Clone TTS | Qwen3-TTS-12Hz Base (0.6B, 1.7B to test) | `.venv-tts-qwen` | Release narration | Released January 2026; needs a reference transcript; ROCm support to be verified on the R9700 |
| Clone TTS, comparison | Chatterbox Nano | `.venv-tts-chatterbox` | Bake-off only | Archived upstream in August 2026; watermarks output |
| Word alignment | WhisperX forced alignment | `.venv-align` | Word timings for Reels captions, number QA | Aligns the known script |
| Lip-sync | Amplitude mapper (fallback), Rhubarb | core / binary | Visemes |  |
| LLM drafting | OpenAI-compatible endpoint (LM Studio default) | HTTP | Storyboard drafts, idea expansion | `json_schema` structured output |
| Job queue and state | SQLite (WAL mode) + `sutramotion worker` daemon | core | Jobs, GPU leases, users, ideas, comments, approvals index | Project content stays in YAML files |
| API | FastAPI + Uvicorn, Server-Sent Events | `.venv` (web extras) | REST + live progress | Binds to localhost or LAN only |
| Front end | React 19, TypeScript, Vite, Tailwind CSS, Radix UI primitives, TanStack Query, dnd-kit | Node 22 | SutraMotion web app | Themed with brand tokens |
| Auth | Local accounts, argon2 password hashes, HTTP-only session cookies | core | Roles: owner, producer, reviewer, viewer |  |
| Fonts | Montserrat (headings), Inter (UI and body), JetBrains Mono (code, tokens) | vendored | App and videos | All open-licensed |
| Tests | pytest, hypothesis, Playwright | core / Node | Unit, property, golden, end-to-end, UI |  |

Verification sources: [Qwen3-TTS repo](https://github.com/QwenLM/Qwen3-TTS) · [Chatterbox retirement note](https://www.resemble.ai/resources/chatterbox-nano-and-flash-speed-at-the-edge-throughput-at-scale) · [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) · [WhisperX](https://github.com/m-bain/whisperx) · [LM Studio structured output](https://lmstudio.ai/docs/app/api/structured-output) · [ROCm GPU isolation](https://rocm.docs.amd.com/understand/gpu_isolation.html).

## Project inputs and schemas

A video is defined by four hand-editable YAML files; everything else is derived. Each maps to a Pydantic model with `extra="forbid"`, so a typo in a key is an error, not a silent default.

### project.yaml

```yaml
id: sutramotion_intro
title: 'I Built a Small Language Model From Scratch'
facts: ../../public_facts/example_model.yaml
fact_snapshot: example-2026-11-ckpt-0420   # must equal facts.snapshot_id
lexicon: ../../config/lexicon.yaml
brand: ../../config/brand.yaml        # palette, fonts, logo files, caption styles
formats: [youtube, reel]              # profiles defined in config/formats.yaml
timing: {fps: 30, sample_rate: 48000} # fixed: 1,600 samples per frame
loudness: {lufs: -14, true_peak_dbtp: -1.0}
providers:
  tts: {name: kokoro, voice: am_michael}   # kokoro | espeak | recorded | qwen3tts | chatterbox
  align: {name: whisperx}                  # whisperx | none
  lipsync: {name: amplitude}               # amplitude | rhubarb
  llm: {name: none}                        # none | openai_compat
  critic: {name: none}                     # none | vision_llm (optional frame review)
avatar: {rig: ../../assets/avatar/placeholder_v1}
privacy: {denylist: ../../private/denylist.txt}
defaults: {gap_frames: 8, head_frames: 9, tail_frames: 15}
```

### facts.yaml (public fact snapshot)

```yaml
snapshot_id: example-2026-11-ckpt-0420
checkpoint: {id: ckpt-0420, config_sha256: '<sha of model config>'}
facts:
  - id: model.name
    value: Example model
    display: Example model
    kind: concept            # concept | implemented | measured | target
    status: approved         # draft | approved
    visibility: public       # public | internal
  - id: architecture.layer_count
    value: 30
    display: '30'
    spoken: thirty
    kind: implemented
    status: approved
    visibility: public
    evidence: {type: model_config, ref: 'config.json#n_layers', checkpoint: ckpt-0420}
  - id: model.parameter_count
    value: 347472384
    unit: parameters
    display: 347.47 million parameters
    spoken: three hundred forty-seven million parameters
    kind: implemented
    status: draft            # blocks render until verified against the checkpoint
    visibility: public
    evidence: {type: model_config, ref: null, checkpoint: null}
  - id: context.target
    value: 65536
    unit: tokens
    display: 65,536 tokens
    spoken: sixty-five thousand tokens
    kind: target             # may only appear in segments with tense: planned
    status: approved
    visibility: public
```

Rules: `kind: measured` requires evidence of type `eval_run` or `training_log` tied to the snapshot's checkpoint. `display` is used on screen and in captions, `spoken` (defaulting to `display`) goes to TTS.

### lexicon.yaml

```yaml
pronounce:            # applied to spoken text only, whole-word, case-sensitive
  SutraMotion: Sutra Motion
  SwiGLU: swig-loo
  RoPE: rope
  GQA: G Q A
literal_tokens:       # digit-bearing names allowed in narration without a fact
  - GPT-2
  - R9700
```

### storyboard.yaml

```yaml
thumbnails:
  youtube: {title: 'A Small Language Model, Built From Scratch', from: {scene: architecture_01, frame: 150}, avatar: true}
  reel:    {title: 'I built an AI model from scratch', from: {scene: architecture_01, frame: 150}}
reel:                               # optional: how the 9:16 cut differs
  scenes: [hook_01, architecture_01, outro_01]   # subset and order; default = all scenes
  hook_variants: [hook_01, hook_01b]            # render both, pick one in the UI
  captions: {style: sutramotion_pop}                  # word-level, burned in
scenes:
  - id: architecture_01
    title: Inside the architecture
    template: TransformerStack
    params:
      total_layers: '@architecture.layer_count'
      local_layers: '@architecture.local_layers'
      global_layers: '@architecture.global_layers'
    avatar: {mode: corner, expression: explaining}   # off | corner | full; position comes from the format layout
    segments:
      - id: s1
        text: 'Those vectors flow through {{architecture.layer_count}} transformer layers.'
        cue: reveal_stack
        tense: implemented          # concept | implemented | measured | planned
      - id: s2
        text: '{{architecture.local_layers}} use local attention over nearby tokens.'
        cue: highlight_local
        tense: implemented
    head_frames: 9                  # optional overrides of project defaults
```

Narration is shared between formats: a scene used in both the YouTube and Reels cut is voiced once. Only the visual nodes are rendered per format.

### Pydantic models

| Model | Key fields | Validation beyond types |
| --- | --- | --- |
| `Project` | id, paths, output, providers, defaults | fps must be 30 and sample\_rate 48000; all paths exist |
| `FactSet` / `Fact` | snapshot\_id, checkpoint, facts | unique ids; `measured` needs matching evidence; `spoken` contains no digits |
| `Lexicon` | pronounce, literal\_tokens | keys unique; no key is a substring of another |
| `Storyboard` / `Scene` / `Segment` | scenes, segments, cue, tense | unique scene and segment ids; template exists; params match the template's own model; every required cue is used exactly once per scene |
| `Plan` (compiled) | resolved display text, spoken text, resolved params, node list | produced only by the compiler; never edited by hand |
| `CueMap` (derived) | total\_frames, per-cue start and end frames | written by the timing node; read by templates, avatar and captions |

## Fact binding and privacy engine

Fact checking is a compiler pass, not a review step: `sutramotion check` (or Save in the storyboard editor) turns the four YAML files into `plan.json` or returns a list of errors. It runs before any media work, in under a second.

### Compiler passes, in order

1. **Load and validate** every file against its Pydantic model.
2. **Snapshot check.** `project.fact_snapshot` must equal `facts.snapshot_id`. A mismatch means the script was written against a different checkpoint.
3. **Resolve placeholders.** Each `{{id}}` becomes the fact's `display` in display text and its `spoken` form in spoken text. Each `@id` param becomes the fact's `value`. Unknown id is an error.
4. **Status and visibility.** A fact with `status: draft` or `visibility: internal` is an error. With `--draft` a draft fact becomes a warning and every frame gets a DRAFT watermark; an internal (private) fact still blocks every render, draft or not.
5. **Raw-number lint.** After placeholders are removed, narration, scene titles and thumbnail text may not contain digits, number words (one to billion, dozen, half, twice), `%` or multipliers like `10x`. Tokens listed in `lexicon.literal_tokens` are exempt.
6. **Tense lint.** A `target` fact may only appear in a segment with `tense: planned`; a `measured` fact only in `tense: measured`. This is how a planned 65,536-token context can never be narrated as achieved.
7. **Comparison lint.** Phrases such as *better than, outperforms, beats, faster than, state-of-the-art, rivals* are errors unless the segment carries `claim_fact:` pointing to an approved `measured` fact.
8. **Template params.** Resolved params are validated by the template's own params model, including cross-field rules (for example, local plus global layers must equal total).
9. **Cue coverage.** Every cue the template requires is assigned to exactly one segment; no segment names an unknown cue.
10. **Label pre-check.** Each template's `labels(params)` method returns every string it will draw. Those strings go through the privacy scan and a length check before anything renders.
11. **Lexicon pass** on spoken text, then a final check that spoken text contains no digits (TTS engines read numbers unpredictably).
12. **Privacy scan** (below), then write `plan.json` and `claims_report.md`.

`claims_report.md` lists, per scene, every fact used, its kind, evidence and checkpoint. It is the one page you read before approving a script.

### Privacy scan

The denylist lives at `private/denylist.txt`, one literal term or `re:` regex per line: dataset names, source sites, internal hostnames, bucket paths, people's names. Built-in patterns are always on: URLs, email addresses, absolute file paths, and anything shaped like a percentage mix.

The scan covers every text surface that can leave the machine:

| Surface | When scanned |
| --- | --- |
| Display and spoken narration | Compile |
| Scene titles, template labels | Compile |
| Thumbnail text | Compile |
| SRT and VTT captions | After caption generation |
| MP4 metadata tags | After mux (all tags stripped except title) |
| Public section of the render manifest | After manifest write |

A hit blocks the build and names the file, the field and the matching rule, but never prints the denylist term itself into logs that might be shared.

### Isolation boundaries

- The LLM drafter receives only `facts_public.json`, exported from approved public facts, plus the template catalogue. It has no filesystem or tool access.
- `private/` is gitignored and read by exactly two modules: the TTS provider (voice reference) and the privacy scanner (denylist). A `Paths` helper raises if any other module resolves a path under it.
- Media workers write only under `cache/` and the project's `build/` directory.
- This is enforced in code, not by an OS sandbox. If stronger isolation is wanted later, run workers under bubblewrap with the same allowed paths.

## Pipeline DAG, cache and resume

The build is a directed graph of small nodes, each cached by a hash of its inputs. Resume, incremental rebuilds and "what changed" all fall out of that one mechanism; there is no separate job database.

### Node catalogue

| Node | One per | Hashed inputs | Output |
| --- | --- | --- | --- |
| `tts` | segment | spoken text, provider name + config + version, voice reference sha256, take number | raw WAV |
| `audio_norm` | segment | `tts` hash | 48 kHz mono float WAV, silence-trimmed |
| `scene_audio` | scene | ordered `audio_norm` hashes, gap and pad frames | `scene.wav` (exactly frames x 1,600 samples) + `cuemap.json` |
| `visemes` | scene | `scene_audio` hash, lipsync provider + version, transcript, override file | `visemes.json` |
| `manim` | scene | template name + source-file hash + version, resolved params, cue map, style hash, resolution | video-only MP4 |
| `avatar` | scene | rig directory hash, visemes, expression, mode, total frames | RGBA FFV1 MKV |
| `composite` | scene | `manim` + `avatar` hashes, layout, draft flag | `scene.mp4` (video only) |
| `captions` | project | all cue maps + display texts | `captions.srt`, `captions.vtt` |
| `master_audio` | project | all `scene_audio` hashes, loudness targets | `master.wav` (normalised) |
| `final` | project | all `composite` hashes, `master_audio` hash, metadata | `final.mp4` |
| `thumbnail` | project | thumbnail spec, resolved text, source frame hash, style | `thumbnail.png` |
| `qc` | project | `final`, `captions`, `thumbnail` hashes | `qc_report.json` |
| `manifest` | project | everything above | `render_manifest.json` |

Visual nodes (`manim`, `avatar`, `composite`, `captions`, `final`, `thumbnail`, `qc`) include the format profile in their key and exist once per format. Audio nodes (`tts`, `audio_norm`, `scene_audio`, `visemes`) do not, so YouTube and Reels cuts share narration. An `align` node per scene adds word timings for animated captions.

### Hashing

A node key is `sha256(canonical_json({node, node_version, inputs, upstream_keys}))`. Canonical JSON means sorted keys, no whitespace and floats rounded to 6 decimals. `node_version` is a constant in each node's code, bumped when its behaviour changes. Template nodes also hash their own source file, so editing a template invalidates exactly the scenes that use it.

### Cache layout and atomicity

```text
cache/<node>/<key[:2]>/<key>/
    <outputs>
    meta.json        # written last: inputs, timings, tool versions, warnings
```

A node writes into `cache/tmp/<random>/`, then renames the directory into place. A key directory without `meta.json` counts as missing. A crash therefore never leaves a half-written output that looks valid, and re-running a build resumes from the last verified node (verification rules are in the release section). `projects/<id>/build/current/<format>/` holds symlinks to the latest outputs for easy browsing.

### Invalidation examples

| You change | Rebuilt | Untouched |
| --- | --- | --- |
| One sentence in scene 4 | that segment's tts and norm; scene 4 audio, visemes, manim, avatar, composite; captions, master audio, final, qc | every other scene's audio and video |
| A lexicon entry | only segments whose spoken text contains that word, then their scenes | display text, captions (if display unchanged) |
| A fact's `display` only | captions and any scene drawing that label | audio, if `spoken` is unchanged |
| The thumbnail title | thumbnail, qc, manifest | all video and audio |
| `transformer_stack.py` | manim and composite for scenes using it, then final | audio, avatar |
| TTS provider in config | everything downstream of tts | nothing audio-dependent survives, by design |

### Executor

- The executor runs inside the `sutramotion worker` daemon, which takes jobs from the SQLite queue. The CLI and the web app both enqueue; `sutramotion build --foreground` runs the same executor in the terminal.
- Topological order; independent nodes run in parallel. CPU-heavy nodes (manim, avatar, composite) use a process pool; GPU nodes go to the GPU lane of the card that role is assigned to (dual-GPU section).
- Default CPU parallelism is `min(4, cores // 4)`, capped at 2 while training holds any card.
- Every node start, progress tick, finish, skip and failure goes to `build/journal.jsonl` and to the live event stream the web app subscribes to.
- `sutramotion explain <node>` (or "Why is this rebuilding?" in the UI) shows which input hash differs from the last successful build.
- TTS takes: the take number is part of the `tts` key. `takes.yaml` records the accepted take per segment, so a retake is a deliberate new key and an accepted take is never silently regenerated.
- `sutramotion gc` deletes unreferenced cache entries but never pinned ones: accepted takes, anything in an approved or published bundle, and the last three builds per format.

## Audio engine

Audio is generated per segment, normalised to one format, and only then assembled into scenes. Loudness is set once on the master, never per segment.

### Provider interface

```python
class TTSProvider(Protocol):
    name: str
    def version(self) -> str: ...            # included in the cache key
    def available(self) -> Availability: ...  # binary/model present, GPU guard result
    def synthesize_batch(self, items: list[TTSItem]) -> list[TTSResult]: ...

@dataclass
class TTSItem:
    key: str           # node cache key
    text: str          # final spoken text (lexicon applied, no digits)
    out_wav: Path
    seed: int          # derived from key, for providers that accept one

@dataclass
class TTSResult:
    key: str
    ok: bool
    sample_rate: int
    seconds: float
    error: str | None
```

Batching matters: a cloning model loads once per build, not once per sentence.

### Providers

| Provider | How it runs | Build class | Use |
| --- | --- | --- | --- |
| `kokoro` | Persistent worker in `.venv-tts-kokoro`, CPU | Draft only | Default; reviewing pacing and wording |
| `espeak` | `espeak-ng -v en-us -s 155 -w out.wav "text"` | Draft only | Last resort; CI without model downloads |
| `recorded` | Reads `recordings/<scene>/<segment>.wav`; missing file is an error naming the path | Release | Your own narration; quality baseline |
| `qwen3tts` | Persistent worker in `.venv-tts-qwen`, on the card holding the `tts` role or CPU | Release (accepted takes) | Cloned presenter voice |
| `chatterbox` | Persistent worker in `.venv-tts-chatterbox` | Bake-off only | Comparison |

### Worker protocol (torch providers)

The GPU scheduler starts `python -m sutramotion.providers.tts.<name>_worker` with the provider's own interpreter and, for GPU work, `ROCR_VISIBLE_DEVICES` set to the reserved card's UUID. Messages are JSON lines over stdin and stdout.

```text
-> {"op": "load", "voice": {"ref_wav": "...", "ref_text": "..."}, "device": "cpu|gpu"}
<- {"op": "ready", "model": "Qwen3-TTS-12Hz-0.6B-Base", "model_sha256": "...", "version": "..."}
-> {"op": "synth", "key": "...", "text": "...", "out": "/abs/path.wav", "seed": 1234}
<- {"op": "done", "key": "...", "ok": true, "sr": 24000, "seconds": 3.41}
-> {"op": "exit"}
```

Logs go to stderr only. A worker that crashes or exceeds a per-item timeout (default 10x real time) is restarted once; a second failure falls back to `espeak` for that segment and records a warning, so the build still completes.

### Voice reference

`private/voices/presenter_v1/` holds `ref.wav` (10 to 20 seconds of clean speech, no music, mono), `ref.txt` (its exact transcript, required by Qwen3-TTS) and `consent.md` (who the voice belongs to and that cloning is authorised). The provider refuses to load a voice directory without `consent.md`.

### Segmentation rules

- One segment is one or two sentences, ideally 6 to 25 words and under 12 seconds.
- Lint warns above 30 words; it errors above 45, because long generations drift in prosody.
- Segments end on sentence boundaries. The pauses between them are deliberate (`gap_frames`), so independent generation does not create unnatural joins.

### Normalisation per segment

1. Resample to 48 kHz mono float32 with FFmpeg's soxr resampler (`-af aresample=resampler=soxr -ar 48000 -ac 1`).
2. Trim leading and trailing silence below -45 dBFS, keeping 40 ms on each side.
3. Flag clipping (any sample above -0.1 dBFS) and excessive internal silence (over 40% of the segment) as warnings.
4. No loudness normalisation here: per-segment normalisation makes level jump between sentences.

### Word alignment

The `align` node runs WhisperX forced alignment on each scene WAV against the known spoken text, never a free transcription, so the words are always the script's words. Each word's start and end are snapped to frames and written to `words.json` beside the cue map. Uses: word-level animated captions for Reels, the spoken-number check in QA, and finer avatar emphasis. When alignment fails or is disabled, words are spread across each segment in proportion to character count and captions fall back to phrase level.

### Voice bake-off

`sutramotion voice bakeoff --providers qwen3tts,chatterbox,recorded` (or Voice Lab in the web app) renders the sentences in `config/bakeoff.txt` (include "SutraMotion", "SwiGLU", "tokenisation" and one long sentence) with each provider. It plays them blind as A, B, C, collects scores from each reviewer (naturalness, resemblance, pronunciation, stability, 1 to 5) and reports real-time factor per provider and per card. Pick the winner by listening, then set `providers.tts`.

## Timing engine

Every segment starts exactly on a frame boundary, so drift is impossible by construction rather than corrected afterwards. At 30 fps and 48 kHz one frame is exactly 1,600 samples.

### Frame math

For segment i with n\_i samples after normalisation:

```latex
f_i = \left\lceil \frac{n_i}{1600} \right\rceil
```

The scene timeline is laid out as head pad, then each segment followed by a gap, then tail pad (the last segment has no gap):

```latex
s_0 = h, \qquad s_{i+1} = s_i + f_i + g, \qquad F = s_{k-1} + f_{k-1} + t
```

where h, g and t are head, gap and tail frames, s\_i is the start frame of segment i, k is the number of segments and F the scene's total frames.

### Scene audio assembly

1. Allocate a zero buffer of exactly F x 1,600 samples.
2. Copy segment i's samples starting at sample s\_i x 1,600. The unused tail of its last frame stays silent.
3. Write `scene.wav` and assert its length equals F x 1,600.

No resampling, stretching or rounding happens after step 1, so the error is zero, not small.

### Cue map

Each segment names one cue, so a cue spans its segment's frames. Templates read only this file.

```json
{
  "scene_id": "architecture_01",
  "fps": 30,
  "total_frames": 612,
  "cues": {
    "reveal_stack":     {"start": 9,   "end": 171},
    "highlight_local":  {"start": 179, "end": 330},
    "highlight_global": {"start": 338, "end": 597}
  },
  "segments": [
    {"id": "s1", "start": 9, "frames": 162, "samples": 258133}
  ]
}
```

Word-level cues are out of scope. If an animation must start mid-sentence, split the sentence into two segments with `gap_frames: 0`.

### Using cues inside Manim

`CueScene` (a Manim `Scene` subclass) keeps its own integer frame counter and exposes three helpers. All durations are whole frames converted to seconds as frames / 30, so Manim's internal rounding cannot accumulate.

| Helper | Behaviour |
| --- | --- |
| `self.during(cue, *anims, share=0.6)` | Plays the animations over the first 60% of the cue's frames, then waits for the rest |
| `self.at(cue)` | Waits until the cue's start frame |
| `self.hold_to_end()` | Waits until `total_frames`; called automatically after `build()` |

After rendering, the `manim` node probes the frame count. If it is off by one frame (Manim edge cases), FFmpeg pads or trims the last frame; off by more is an error.

### Captions from the same map

One caption block per segment, at most 42 characters per line and 2 lines. A segment too long for one block is split at word boundaries, and its frames are divided in proportion to character count. Each block shows for at least 1 second, blocks never overlap, and times are frame / 30 formatted to milliseconds.

## Visual engine: Manim templates

Six parameterised templates cover the first video. A template is a Python class registered by name; storyboards choose a template and fill its params, nothing more.

### Template contract

```python
class Template(ABC):
    name: ClassVar[str]                  # 'TransformerStack'
    version: ClassVar[int]               # bump on visual change (also part of cache key)
    Params: ClassVar[type[BaseModel]]    # extra='forbid', cross-field validators
    cues: ClassVar[tuple[str, ...]]      # required cue names, in narrative order
    avatar_modes: ClassVar[set[str]]     # which avatar modes the layout supports

    @abstractmethod
    def labels(self, p: BaseModel) -> list[str]:
        """Every string this template will draw, for compile-time checks."""

    @abstractmethod
    def build(self, scene: CueScene, p: BaseModel, layout: Layout) -> None:
        """Create mobjects and call scene.during()/scene.at() per cue."""
```

`Layout` carries the format profile (16:9 or 9:16), frame size, safe area, the caption band and the `content_box` (the safe area minus the avatar and caption zones). Every template implements both orientations; the template test renders each one in both.

### How a scene renders

1. The `manim` node writes a job file: template name, resolved params, cue map path, style, layout, output path.
2. It spawns `python -m sutramotion.render.manim_entry <job.json>` in the core environment.
3. The entry script sets Manim config in code (`frame_rate=30`, pixel size, `disable_caching=True`, media dir under `cache/tmp`), instantiates the template inside a `CueScene` and renders.
4. After `build()`, `CueScene` asserts that every `Text` mobject lies inside `content_box` and that its rendered height is at least 28 px at 1080p. A violation fails the node with the offending label named, so clipped labels never reach a render.
5. The node probes the output frame count against the cue map.

Each template fades in from the background over its first 6 frames and out over its last 6. That gives smooth scene changes while the scenes themselves join with hard cuts.

### Style tokens (from config/brand.yaml)

| Token | Value | Use |
| --- | --- | --- |
| `bg` | #120A2B deep indigo | Background of technical scenes |
| `surface` | #1B1140 indigo | Panels, layer blocks |
| `text` | #FFFFFF | Primary text (the Warli figures' white) |
| `text_dim` | #B9B2D6 | Secondary labels |
| `accent` | #F58A07 saffron | Highlights, active element, brand moments |
| `global` | #F58A07 saffron | Global attention |
| `local` | #4FA3FF sky | Local attention (a cool colour so it never reads as saffron) |
| `flow` | #D4950F gold | Active information flow (the logo's network nodes) |
| `warn` | #DD5A0A ember | Limitations and planned items |
| `font_display` | Montserrat SemiBold | Titles, matches the wordmark's geometric sans |
| `font_body` | Inter | Labels |
| `font_tech` | JetBrains Mono | Tokens, IDs |
| `motif_border` | Triangle band (Warli) | Title cards, section breaks, lower thirds |
| `motif_strip` | Film-strip perforations | Progress and timeline graphics |

All values come from `config/brand.yaml`, which the web app reads too, so the app and the videos cannot drift apart. The hex values are sampled from the supplied logo files; replace them with the designer's exact values if you have the source artwork. No LaTeX: all text uses `Text` and `MarkupText`.

### Template catalogue

| Template | Params | Cues, in order | Built-in assertions |
| --- | --- | --- | --- |
| `TitleCard` | `title`, `subtitle?` | `title_in`, `hold` | Title fits in 2 lines |
| `ModelScale` | `items: [{label, value: @fact, unit}]`, `scale: log`, `highlight: label` | `show_items`, `highlight_ours` | Every value comes from a fact; log scale labelled as such |
| `Tokenization` | `sentence`, `tokens: [str]`, `token_ids?: [int]`, `synthetic: true` | `show_text`, `split_tokens`, `show_ids`, `to_vectors` | Tokens concatenate back to the sentence; `synthetic` must be true and a "synthetic example" tag is drawn |
| `TransformerStack` | `total_layers`, `local_layers`, `global_layers`, `pattern?: [L or G]`, `window_tokens?` | `reveal_stack`, `highlight_local`, `highlight_global` | local + global = total; pattern counts match; up to 32 layers drawn individually, more drawn as grouped blocks |
| `TrainingLoop` | `tokens_trained?: @fact` | `predict`, `measure_loss`, `update_weights` | Loop diagram only; no loss curve without a measured fact |
| `Roadmap` | `items: [{text, status: done or next or planned}]` | `show_items`, `emphasise_next` | Planned items drawn in `warn` colour |

`token_ids` come from running your real tokenizer offline on a synthetic recruitment sentence and pasting the result, so the IDs on screen are genuine without exposing training data. Later templates from v2 (LossChart, GPUVisualization, ModelComparison, OutputWalkthrough) use the same contract and can be added without touching the pipeline.

## Avatar and lip-sync

The presenter is a layered 2D rig rendered frame by frame from a viseme timeline. A generated placeholder rig ships with the build, so the avatar path is tested long before your artwork exists.

### Rig format

```text
assets/avatar/presenter_v1/
    rig.yaml
    torso.png  head.png  hair_back.png  hair_front.png
    eyes_open.png  eyes_half.png  eyes_closed.png
    brows_neutral.png  brows_raised.png  brows_focused.png
    mouth_A.png ... mouth_H.png  mouth_X.png     # Rhubarb shape set
```

```yaml
canvas: [1024, 1024]          # all layers share this canvas, transparent PNG
layers:                       # back to front
  - {name: hair_back, file: hair_back.png}
  - {name: torso, file: torso.png, breathe: true}
  - {name: head, file: head.png, follows: head}
  - {name: eyes, set: eyes, follows: head}
  - {name: brows, set: brows, follows: head}
  - {name: mouth, set: mouth, follows: head}
  - {name: hair_front, file: hair_front.png, follows: head}
head_pivot: [512, 620]
expressions:
  neutral:    {brows: neutral}
  explaining: {brows: raised}
  focused:    {brows: focused}
placement:
  corner: {scale: 0.5, anchor: bottom_right, margin: [48, 0]}
  full:   {scale: 0.9, anchor: bottom_center, margin: [0, 0]}
```

All layers share one canvas, so artwork from any drawing tool works by exporting layers at the same size. `sutramotion avatar check <rig>` validates the files, sizes and alpha.

### Viseme providers

```python
class LipSyncProvider(Protocol):
    def visemes(self, wav: Path, transcript: str, total_frames: int) -> list[str]: ...
    # returns one mouth shape per frame: 'A'..'H' or 'X'
```

| Provider | Method | Quality |
| --- | --- | --- |
| `amplitude` (fallback) | RMS per frame from `scene.wav`, mapped to X (closed), B (slightly open), D (open) with hysteresis | Convincing for a stylised presenter at corner size |
| `rhubarb` | `rhubarb -f json --extendedShapes GHX -d transcript.txt scene.wav`, times converted to frames by rounding t x 30 | Better mouth shapes, still approximate |

Both outputs pass through the same smoothing: no shape held for less than 2 frames, and X forced during gaps between segments. `visemes_override/<scene>.yaml` lists `{frames: [start, end], shape}` corrections applied last, and its contents are part of the cache key.

### Procedural motion (deterministic)

- **Blinks** every 2.5 to 5.5 seconds, drawn from a random generator seeded by the scene id; a blink is 4 frames (half, closed, closed, half).
- **Breathing:** torso vertical scale 1 plus or minus 0.006 on a 4-second sine.
- **Head motion:** up to 3 px of vertical movement following the smoothed speech envelope, plus a slow 0.5-degree sway.
- **Expression** comes from the scene's `avatar.expression`.

### Rendering

Each unique combination of eyes, brows and mouth is composited once and memoised, since a rig has only a few dozen states. Per frame, the renderer applies the head transform and torso scale with NumPy, then streams raw BGRA frames into FFmpeg (`-f rawvideo -pix_fmt bgra` in, `-c:v ffv1 -pix_fmt bgra` out). FFV1 keeps alpha losslessly. The `composite` node overlays it on the Manim render at the placement position.

### Avatar modes

| Mode | Layout effect | Typical scenes |
| --- | --- | --- |
| `off` | Full frame for the diagram | Dense architecture diagrams |
| `corner` | Template gets a `content_box` that excludes the avatar zone | Explanations alongside a simple diagram |
| `full` | Presenter centred lower half; template draws only title text above | Introduction, conclusion |

## Composite, captions, thumbnail and final assembly

Video is encoded twice at most (Manim's render, then the per-scene composite) and stream-copied after that. Audio is encoded exactly once, at the very end.

### Per-scene composite

```bash
ffmpeg -i manim.mp4 -i avatar.mkv \
  -filter_complex "[0:v][1:v]overlay=x=W-w-48:y=H-h:format=auto[v]" \
  -map "[v]" -an -c:v libx264 -crf 14 -preset medium -pix_fmt yuv420p \
  -r 30 -g 30 -bf 2 -x264-params keyint=30:min-keyint=30:scenecut=0 scene.mp4
```

Every scene uses identical encoder settings (codec, profile, resolution, pixel format, frame rate, GOP), which is what makes stream-copy concatenation safe. With `--draft`, a `drawtext` filter adds the DRAFT watermark here. With avatar mode `off`, the Manim output is re-encoded with the same settings so every scene still matches.

### Final assembly

1. **Video concat** with the concat demuxer: `ffmpeg -f concat -safe 0 -i scenes.txt -c copy video.mp4`. No re-encode.
2. **Master audio:** concatenate the scene WAVs in NumPy (exact sample counts, no joins to smooth), then run FFmpeg `loudnorm` in two passes: measure, then apply the measured values with `linear=true`, targeting -14 LUFS integrated and -1.0 dBTP true peak.
3. **Mux:** `ffmpeg -i video.mp4 -i master.wav -map 0:v -map 1:a -c:v copy -c:a aac -b:a 192k -map_metadata -1 -metadata title="..." -movflags +faststart final.mp4`.
4. **Duration check:** video frames x 1,600 must equal the master's sample count, and the AAC stream must match within one AAC frame (1,024 samples).

Encoding AAC once avoids the encoder-delay gaps and clicks that appear when separately encoded clips are joined.

### Captions

`captions.srt` and `captions.vtt` are generated from cue maps and display text (rules in the timing section). They are uploaded as a sidecar; burned-in captions are available with `--burn-captions`; the format profile decides the default (off for YouTube, on for Reels).

### Thumbnail

A Pillow composition at 1280 x 720: a frame grabbed from the named scene at the named frame (or an image asset), darkened 40%, the title in Inter Bold with a 6 px outline, and the avatar head if `avatar: true`. Thumbnail text goes through the same fact, number and privacy lints as narration. Output is a PNG under 2 MB.

### Render manifest

`render_manifest.json` has a public section and a private section.

| Section | Contents |
| --- | --- |
| public | project id, title, fact snapshot id, duration, scene list, formats, build class, SutraMotion version |
| private | git commit, config hashes, tool versions (`ffmpeg -version`, Manim, Python packages), TTS model name and sha256, every node key, timings, warnings, QC results |

Only the public section is ever copied into `output/publish/`.

## Output formats: YouTube and Reels

One storyboard produces both a 16:9 YouTube video and a 9:16 Reel. Narration is voiced once and shared; visuals, captions and covers are rendered per format profile from `config/formats.yaml`.

### Format profiles

| Setting | `youtube` | `reel` |
| --- | --- | --- |
| Frame | 1920 x 1080, 16:9 | 1080 x 1920, 9:16 |
| Frame rate, codecs | 30 fps, H.264 High yuv420p, AAC 48 kHz | Same |
| Captions | SRT and VTT sidecar; burn-in optional | Word-level animated captions burned in, plus SRT |
| Avatar | Corner, bottom right | Small, bottom centre above the caption-free zone |
| Brand marks | Intro sting, lower third, end card, emblem watermark | Intro sting shortened to 1 s, emblem top left inside the safe area, end card |
| Cover | 1280 x 720 thumbnail | 1080 x 1920 cover; centre region previewed for the profile grid crop |
| Length guidance | Set by the script | Short; Instagram says Reels over three minutes are not recommended to new audiences |

### 9:16 layout

Instagram's interface covers the top and bottom of a Reel, so critical text stays inside roughly the central 1080 x 1420 px area, with about 250 px clear at top and bottom ([influencermarketinghub](https://influencermarketinghub.com/?p=83134), [lilachbullock](https://www.lilachbullock.com/ideal-dimensions-instagram-reels/)). SutraMotion's portrait `Layout` encodes that:

| Zone (y, px) | Holds |
| --- | --- |
| 0 to 250 | Background only; no text |
| 250 to 1150 | Diagram `content_box` (80 px side margins) |
| 1150 to 1450 | Caption band |
| 1450 to 1670 | Avatar and lower third |
| 1670 to 1920 | Background only; no text |

Templates re-flow for portrait rather than shrink: `TransformerStack` stacks layers vertically, `Tokenization` wraps tokens into rows, `ModelScale` turns bars horizontal. The label bounds check runs against the portrait `content_box` too.

### Reel cut

The storyboard's optional `reel` block picks a subset of scenes and their order, and can add reel-only hook scenes. `hook_variants` renders alternative openings on top of the cached body (an idea borrowed from MoneyPrinterTurbo's batch variants); the producer picks one in the web app before approval.

### Animated captions

1. Word timings come from the `align` node (`words.json`, frame-snapped).
2. Words are grouped into lines of up to 4 words and 2 lines, breaking at punctuation and never across segments.
3. An ASS subtitle file is generated per scene. Style `sutramotion_pop`: Montserrat ExtraBold, white text on a 70% deep-indigo box, the spoken word filled saffron with a 6-frame scale pop. Styles live in `config/brand.yaml`.
4. The `composite` node burns the scene's ASS file with FFmpeg's `ass` filter (libass) in the same encode as the avatar overlay. Captions are burned per scene, so scenes still join by stream copy.
5. Caption text goes through the privacy scan like any other surface.

### Brand elements in video

| Element | Built as | Where |
| --- | --- | --- |
| Intro sting | `BrandSting` Manim template: the S ribbon draws on, the network nodes light up, wordmark fades in | First 1.5 s (YouTube) or 1 s (Reel) |
| Lower third | `LowerThird` template using the triangle-band motif | Presenter introduction |
| End card | `EndCard` template: emblem, "Where Stories Come Alive", call to action | Last 4 s |
| Watermark | Emblem PNG at 60% opacity | Every frame, format-specific position |

## Script drafting with the local LLM

The LLM writes a storyboard draft, never the final storyboard, and its output passes through exactly the same compiler as a hand-written one. It is the only optional stage: the pipeline is complete without it.

### Command

`sutramotion draft <project> --topic "How the example model works" --scenes 6 --seconds 85`, or **Draft with AI** on an idea card in the web app, writes `storyboard.draft.yaml` beside the real storyboard and never overwrites it. The storyboard editor shows the draft side by side with lint errors inline; you accept scenes one at a time.

### What the model receives

| Input | Content |
| --- | --- |
| Facts | `facts_public.json`: id, display, kind and a one-line description of each approved public fact |
| Templates | Name, what it shows, params schema, required cues, supported avatar modes |
| Rules | Use `{{fact_id}}` for every number; tense must match fact kind; no comparisons with other models; no dataset names, sources or mixtures; synthetic examples only; one or two sentences per segment |
| Budget | Target seconds per scene and the matching word budget at 2.5 words per second (150 words per minute) |
| Schema | JSON Schema exported from the `Storyboard` Pydantic model |

### Request

`POST /v1/chat/completions` on the configured base URL, with `response_format: {type: json_schema, json_schema: {name: storyboard, strict: true, schema: <exported schema>}}`, temperature 0.4. If the model has a reasoning mode, disable it for this call or strip reasoning text before parsing.

### Repair loop

1. Parse JSON into `Storyboard`.
2. Run the compiler in lint-only mode.
3. On errors, send the error list back once or twice with "fix only these issues".
4. Still failing: write the draft anyway, with each error as a YAML comment above the offending segment, and exit with code 2.

### Configuration

```yaml
providers:
  llm:
    name: openai_compat
    base_url: http://localhost:1234/v1     # LM Studio default
    model: qwen3-8b                        # whatever is loaded
    gpu_role: drafter                      # checked by the GPU guard if local
```

The `drafter` role is assigned to the RX 9070 XT by default. When SutraMotion launches the model server itself (`llama-server` from llama.cpp), it pins it to that card by UUID. An LM Studio server you started yourself is outside the scheduler's control, so before each draft the scheduler checks which card holds that server's memory (`rocm-smi --showpids`) and refuses if it is on a card reserved for TTS or training. Pointing `base_url` at another machine on your network keeps both workstation cards free. Confirm the server supports `json_schema` response format; LM Studio does.

## Quality gates

Exact checks run at every stage and block; probabilistic checks (speech recognition) only flag for review. Nothing publishes until every gate passes and you have approved each scene and the final cut.

| Stage | Check | Method | On failure |
| --- | --- | --- | --- |
| Compile | Schema, unknown or unapproved fact, raw number, tense, comparison, template params, cue coverage | Compiler passes | Block (exit 2) |
| Compile | Privacy denylist on all text surfaces | Scanner | Block (exit 2) |
| Compile | Word budget vs target seconds | 2.5 words per second estimate | Warn |
| Audio | WAV exists, 0.3 to 15 s, not clipped, under 40% silence | soundfile + NumPy | Retry once, then fallback provider + warn |
| Audio | Speech rate 1.8 to 3.5 words per second | Words / seconds | Warn |
| Audio (optional) | Spoken words match spoken text; every fact's spoken form present | whisper.cpp transcript, normalised, word error rate | Flag for review if WER over 15% or a fact token missing |
| Timing | Scene WAV is exactly F x 1,600 samples; segments start on frame boundaries | Assertions | Block |
| Render | Frame count equals cue map total (plus or minus 1 frame is auto-fixed) | ffprobe | Block if larger |
| Render | Every label inside content box, at least 28 px tall | `CueScene` assertion | Block |
| Render | No unintended black frames | FFmpeg `blackdetect=d=0.5:pix_th=0.05`, ignoring fade frames | Warn |
| Avatar | One viseme per frame; no shape shorter than 2 frames | Assertions | Block |
| Final | One H.264 1920x1080 30 fps yuv420p stream; one AAC 48 kHz stream | ffprobe | Block (exit 4) |
| Final | Decodes cleanly end to end | `ffmpeg -v error -i final.mp4 -f null -` produces no output | Block |
| Final | A/V duration match | Frames x 1,600 vs samples, within 1,024 samples | Block |
| Final | Loudness -14 LUFS plus or minus 1, true peak at most -1 dBTP | FFmpeg `ebur128` | Block |
| Final | SRT parses, monotonic, within duration, no overlaps | Parser | Block |
| Final | Privacy re-scan of captions, metadata, thumbnail text, public manifest | Scanner | Block |

Final checks run once per format. Reels add three: every caption event sits inside the caption band, no template label enters the top or bottom 250 px, and the cover's centre crop contains the title. When the optional visual critic is on, a local vision model reviews one frame per cue after these checks pass and can only flag, never block or edit.

### Human approval

Approvals happen in the web app's Review screen (or `sutramotion approve`), and bind to content hashes as described in the next section. Scene approvals record a reviewer and their comments; the release approval covers one complete bundle per format and is only offered after final QC has passed and the reviewer has played the whole video.

## Release eligibility and recovery

Every build is either a draft or a release candidate, decided automatically from its inputs. Drafts keep production moving with placeholders; only release candidates can be approved and published, and approval covers the exact files that ship.

### Build classes

| Input | Allowed in a draft | Required for a release candidate |
| --- | --- | --- |
| Narration | Kokoro, espeak-ng, unaccepted takes | Accepted takes from the cloned voice (`qwen3tts`); `recorded` is allowed once the config permits it (off for the first release) |
| Avatar rig | Placeholder rig | A rig marked `approved: true`, whose files' hash is recorded at approval |
| Facts | `approved` or `draft` (DRAFT watermark) | `approved` only |
| Internal or private facts | **Blocked** | **Blocked** |
| B-roll and generated images | Any | Only assets that passed visual acceptance and have a licence record |
| Storyboard text | `storyboard.yaml`, or a draft file when previewing | `storyboard.yaml` only |
| QC | Warnings allowed | All blocking checks pass |

The build class is printed in the manifest, shown as a badge in the web app, and burned into draft frames as a watermark.

### Release bundles and approval

A release bundle is one format's deliverable set: `final.mp4`, `captions.srt`, cover or thumbnail, and the public manifest. Its id is the SHA-256 of those four files' hashes.

| Bundle state | Meaning | Moves to |
| --- | --- | --- |
| `candidate` | Built as a release candidate | `qc_passed` when final QC passes |
| `qc_passed` | Ready for review | `approved` after a reviewer plays it through and approves |
| `approved` | Locked | `published` on publish |
| `published` | Copied to `output/publish/<date>/<format>/` with `SHA256SUMS`; never modified again | none |
| `superseded` | Any file in it changed | none; the new bundle starts at `candidate` |

Editing a caption line or the thumbnail title produces a new bundle id, so the approval reopens automatically, and the Review screen shows exactly which file changed. Scene approvals work the same way, bound to the scene's composite hash per format.

### Recovery rules

1. **Resume from verified artifacts only.** On resume, every reused node re-checks its outputs against `meta.json`: size and modification time for intermediates, full SHA-256 plus an ffprobe frame or sample count for scene and final media. Anything that fails is rebuilt.
2. **Interrupted GPU jobs** lose only the item in progress. Each TTS segment is its own cached node, and the scheduler releases the card's lease when a worker dies.
3. **Retakes add candidates.** A retake creates take n+1 beside the accepted one; nothing changes until someone accepts the new take.
4. **Pinned set.** Accepted takes, every artifact in an approved or published bundle (with everything it was built from), and the last three builds per format are pinned. `sutramotion gc` and the web app's Storage panel remove only unpinned entries and show sizes first.
5. **Job state survives restarts.** The queue is in SQLite (WAL mode). If the worker daemon restarts, running jobs are marked `interrupted` and re-queued; their completed nodes are reused under rule 1.

## Dual-GPU scheduler and workstation policy

Each card is a separate GPU lane, reserved by UUID and driven by worker processes the scheduler starts and stops itself. Training still wins, but only on the cards it declares, so the other card keeps working.

### Card roles (proposed until benchmarked)

| Card | VRAM | Default roles | Reason |
| --- | --- | --- | --- |
| Radeon AI PRO R9700 | 32 GB | `tts` (Qwen3-TTS), `align` (WhisperX), `broll` (optional) | Most memory for voice models and optional diffusion |
| Radeon RX 9070 XT | 16 GB | `drafter` (LLM around 8B, 4-bit), `critic` (optional vision model) | Fits a quantised 8B model; keeps scripting off the voice card |

Roles are config, not code: any role can move to the other card. `tts` and `align` fall back to CPU when no card is available; `drafter`, `critic` and `broll` are skipped with a message.

### Reservations

1. **Identify cards by UUID.** `sutramotion gpu list` reads `rocm-smi`/`amd-smi` and prints UUID, PCI bus, model, VRAM, temperature and current processes. Config refers only to UUIDs, never to indices, because index order can change.
2. **Lease per card.** A lease is a lock file at `/run/user/<uid>/sutramotion/gpu/<UUID>.lease` holding job id, PID, role and start time. One SutraMotion job per card at a time.
3. **Training declares its cards.** The training launcher writes `/run/user/<uid>/sutramotion-training.json` with the UUIDs it uses (`sutramotion gpu claim --for training --uuid ...` does this). Those cards are off-limits until the file is removed. A bare lock file without UUIDs blocks both cards, as in v3.
4. **Pinned workers.** Workers start with `ROCR_VISIBLE_DEVICES=<UUID>`, which ROCm accepts as a UUID list ([AMD GPU isolation](https://rocm.docs.amd.com/understand/gpu_isolation.html)), plus the configured env such as `ROCBLAS_USE_HIPBLASLT=0`. AMD notes these variables are not a security boundary; here they only keep cooperative workers apart.
5. **The scheduler owns the process.** It polls every 10 seconds (VRAM, temperature, liveness) and stops the worker on cancel, training claim, thermal limit (`thermal_pause_c`, default 85) or lost lease. The lease is released when the worker exits; completed items stay cached.
6. **External processes are detected, not controlled.** If something SutraMotion did not start (for example an LM Studio server) holds memory on a card, that lane shows "occupied by external process" and receives no jobs, except a `drafter` job that targets that same server.

### Lanes in practice

Three queues run side by side: `cpu`, `gpu:<R9700 UUID>` and `gpu:<9070 XT UUID>`. For example, the R9700 can voice project A while the 9070 XT drafts a script from an idea and the CPU renders Manim scenes for project B. The web app's GPU panel shows each lane's role, lease holder, VRAM, temperature and queue.

### Verification before relying on the assignments

| Step | Condition | Measure | Pass when |
| --- | --- | --- | --- |
| 1 | Training idle, R9700 alone | Qwen3-TTS 0.6B and 1.7B: real-time factor, peak VRAM, 20 runs | Completes without errors; you approve the quality |
| 2 | Training idle, 9070 XT alone | LLM tokens per second, peak VRAM; Qwen3-TTS for comparison | Draft finishes; VRAM below 90% |
| 3 | Training idle, both cards together | TTS on R9700 and LLM on 9070 XT for 30 minutes | No crashes, no cross-card memory, temperatures under limit |
| 4 | Training on its declared card | SutraMotion on the other card; training step time before and during | No measurable slowdown in training; otherwise lower the CPU and IO caps |

Results are saved to `config/gpu_bench.json` and shown in the GPU panel. Until step 3 passes, the scheduler runs one GPU lane at a time.

### Environments

| Environment | Contents | Never contains |
| --- | --- | --- |
| `.venv` (core and web) | sutramotion package, Manim, FastAPI, Pydantic, NumPy, Pillow, soundfile, Typer, openai client | torch |
| `.venv-tts-kokoro` | PyTorch (CPU), `kokoro` | Manim |
| `.venv-tts-qwen` | ROCm PyTorch build, `qwen-tts` | Manim |
| `.venv-align` | ROCm PyTorch build, `whisperx` | Manim |
| `.venv-tts-chatterbox` | PyTorch, `chatterbox-tts` | Manim |
| `web/` | Node 22 front end, built to static files served by FastAPI | Python |
| System (apt) | ffmpeg with libass, espeak-ng; optional rhubarb and llama.cpp binaries |  |

The system ROCm install is never modified for SutraMotion. A provider that needs a different PyTorch or ROCm build gets its own environment, tested in isolation.

### Operating modes

| Condition | Behaviour |
| --- | --- |
| Training on one card | Other lane active; CPU parallelism capped at 2; renders under `nice -n 15`; FFmpeg `-threads 4` |
| Training on both cards | CPU-only work; TTS on CPU or queued |
| Training idle, step 3 passed | Both lanes active; CPU parallelism up to 4 |
| Card too hot or held by an external process | Lane paused; jobs wait or fall back to CPU |
| GPU worker crash | Completed items kept; remaining items retried once, then on CPU |

## Brand system

The SutraMotion logo pairs an indigo-and-saffron S ribbon that doubles as a film strip with Warli-style figures (drummer, dancer, camera operator), a triangle-band border and a gold node network: Indian storytelling tradition meeting AI. One token file, `config/brand.yaml`, drives both the web app and the videos.

### Palette

Sampled from the supplied banner and emblem; confirm against the designer's source file.

| Token | Hex | From the logo | In the app | In videos |
| --- | --- | --- | --- | --- |
| `indigo-900` | #120A2B | Darkest strip tone | Dark-mode background | Scene background |
| `indigo-800` | #1B1140 | "Sutra" wordmark, film strip | Dark-mode surfaces; light-mode text and navigation | Panels, layer blocks |
| `saffron-500` | #F58A07 | Outer ribbon | Primary buttons, active tab, focus ring, selected scene | Accent, global attention |
| `ember-600` | #DD5A0A | "Motion" wordmark, triangle band | Hover on saffron, secondary accent, "needs attention" | Warnings, planned items |
| `gold-500` | #D4950F | Network nodes, tagline rules | Progress, links between ideas, highlights | Information flow |
| `parchment-50` | #FBF1E6 | Banner background | Light-mode background | Thumbnail backgrounds (optional) |
| `white` | #FFFFFF | Warli figures | Text on indigo | Primary text |

Functional colours stay distinct from the brand oranges so status is never ambiguous: success #2E9E6B, error #C62828, info #4FA3FF. Saffron and gold are used as fills with indigo text, not as small text on light backgrounds, to keep WCAG AA contrast.

### Type

| Use | Font | Notes |
| --- | --- | --- |
| Headings, wordmark-adjacent text | Montserrat 600 and 700 | Closest open font to the wordmark's geometric sans |
| UI and body | Inter 400 to 600 |  |
| Section labels | Inter 500, letter-spacing 0.12em | Echoes the spaced tagline "Where Stories Come Alive" |
| YAML, tokens, logs | JetBrains Mono |  |

### Motifs, used sparingly

| Motif | Where |
| --- | --- |
| Triangle band | Header underline, section dividers, video lower thirds |
| Film-strip perforations | Render progress bars, where each frame cell is a scene; the build timeline |
| Gold node network | Ideas map connections; loading indicator with nodes lighting in turn |
| Warli figures | Pipeline stage icons (drummer for Voice, dancer for Animate, camera operator for Render), empty states, onboarding |
| S ribbon | Logo, splash screen, video intro sting |

### Modes and assets

- Two themes: **Parchment** (light) and **Indigo** (dark), following the OS setting by default. The video player always sits on a neutral grey surround (#18181B) whatever the theme, so colour judgments during review are not tinted by indigo or parchment.
- The logo arrives as raster PNGs. Before phase 9, trace or obtain SVG versions of the emblem and wordmark: the app needs crisp scaling, and the `BrandSting` animation needs vector paths.
- `brand.yaml` holds palette, fonts, motif asset paths, logo files and caption styles; the front end generates its Tailwind theme from it at build time.

## SutraMotion web app

The SutraMotion web app is where the team shares ideas, controls production and tracks progress. It is a client of the same service layer as the CLI: the browser talks to FastAPI, FastAPI enqueues jobs, and the `sutramotion worker` daemon (with the GPU scheduler inside it) does all media work.

### Deployment

- `sutramotion serve` runs FastAPI and serves the built front end; `sutramotion worker` runs the executor. Both are systemd user services.
- Binds to `127.0.0.1` by default. For teammates, bind to the LAN or put it behind Tailscale or a reverse proxy with HTTPS. It is never exposed directly to the internet.
- Project content stays in YAML and media files (git-friendly). SQLite holds users, ideas, comments, jobs, leases mirror, approvals index and activity.

### Roles

| Role | Can |
| --- | --- |
| Owner | Everything, including users, facts approval, GPU roles, publish |
| Producer | Ideas, storyboards, builds, takes, scene approval, publish if allowed by owner |
| Reviewer | Comment, vote, approve scenes and bundles |
| Viewer | Read, comment on ideas |

### Screens

| Screen | Purpose | Key controls |
| --- | --- | --- |
| **Home** | What needs attention now | Pipeline board of projects by stage (Idea, Script, Voice, Animate, Review, Published) with Warli stage icons; "Needs you" list (approvals, lint errors, takes to accept); render queue; both GPU lanes; activity feed |
| **Ideas board** | Share and shape ideas | Kanban columns Inbox, Shortlisted, Scripting, In production, Published, Parked; cards with hook, target formats, audience, notes, links, tags, votes, threaded comments with @mentions; **Draft with AI**; **Convert to project**; Ideas map view linking related ideas into series |
| **Project overview** | Progress of one video | Film-strip progress bar (one cell per scene, coloured by state); build class badge; formats; facts used; estimated render time and GPU lanes shown before **Build** |
| **Storyboard editor** | Write and structure | Drag-to-reorder scenes; segment editor with fact picker for `{{fact}}`; live lint panel; word-budget meter per scene; Reel cut tab with hook variants; YAML view; side-by-side AI draft |
| **Voice Lab** | Narration quality | Per-segment takes with A/B playback and waveform; accept or retake; lexicon editor with instant preview; blind bake-off |
| **Scene preview** | Check timing and layout | Quick low-res render; 16:9 and 9:16 toggle with safe-zone and caption-band overlay; cue timeline under the waveform |
| **Review** | Approve with precision | Frame-accurate player (J, K, L, arrow keys); comments pinned to a frame and an optional drawn region; resolve threads; compare with the previous bundle (side by side or wipe); edit caption lines; approve scene or bundle |
| **Queue and GPUs** | Control production | Jobs with per-node live progress, log tail, cancel, retry, priority; GPU lane cards (role, lease, VRAM, temperature, queue); training claim status; benchmark results |
| **Facts** | Truth source | Snapshot table with status, evidence and the scenes using each fact; owner approves facts |
| **Publish** | Deliver | Release bundles per format with checksums; downloads; caption and description text to copy |
| **Settings** | Configure | Brand token preview, providers, GPU roles, users, storage (pinned vs unpinned, cleanup) |

The Review and Ideas screens are responsive down to phone width, so a Reel can be reviewed in portrait on a phone.

### Progress tracking

Project stage is derived from artifacts, never set by hand, so the board cannot drift from reality:

| Stage | Complete when |
| --- | --- |
| Script | `sutramotion check` passes on `storyboard.yaml` |
| Voice | Every segment has an accepted take (draft voice counts only for drafts) |
| Animate | Every scene composite exists for every target format |
| Review | Every scene approved and a bundle at `qc_passed` per format |
| Published | Bundles published |

Each stage shows a percentage (for example, accepted takes over total segments). The activity feed records who did what: idea posted, take accepted, scene approved, bundle published.

### API (REST, JSON)

| Area | Endpoints |
| --- | --- |
| Auth | `POST /api/login`, `POST /api/logout`, `GET /api/me` |
| Ideas | `GET/POST /api/ideas`, `PATCH /api/ideas/{id}`, `POST /api/ideas/{id}/vote`, `POST /api/ideas/{id}/draft`, `POST /api/ideas/{id}/convert` |
| Projects | `GET/POST /api/projects`, `GET /api/projects/{id}` (stage, progress, badges) |
| Storyboard | `GET/PUT /api/projects/{id}/storyboard`, `POST /api/projects/{id}/check` |
| Builds | `POST /api/projects/{id}/builds` (formats, scope, class), `GET /api/jobs`, `POST /api/jobs/{id}/cancel`, `POST /api/jobs/{id}/retry` |
| Takes | `GET /api/projects/{id}/takes`, `POST .../segments/{seg}/retake`, `POST .../segments/{seg}/accept` |
| Review | `GET/POST /api/comments` (target idea, scene or bundle; frame; region), `POST /api/approvals` |
| Bundles | `GET /api/projects/{id}/bundles`, `POST /api/bundles/{id}/publish` |
| GPUs | `GET /api/gpus`, `PUT /api/gpus/roles` (owner) |
| Media | `GET /media/...` with HTTP range requests, for scrubbing |
| Events | `GET /api/events` (Server-Sent Events) |

Event types: `job.queued`, `node.started`, `node.progress`, `node.finished`, `node.failed`, `gpu.update`, `comment.created`, `approval.changed`, `bundle.state`, `idea.updated`.

### Data model (SQLite)

| Table | Key columns |
| --- | --- |
| `users` | id, name, email, role, password\_hash |
| `ideas` | id, title, hook, formats, audience, notes, tags, status, owner\_id, project\_id |
| `votes` | idea\_id, user\_id |
| `comments` | id, target\_type, target\_id, frame, region, body, author\_id, resolved\_at, parent\_id |
| `jobs` | id, project\_id, kind, formats, class, state, priority, created\_by, timestamps |
| `job_nodes` | job\_id, node, key, state, progress, lane, started\_at, finished\_at |
| `approvals` | id, kind (scene or bundle), target\_hash, format, reviewer\_id, played\_through, created\_at, revoked\_at |
| `activity` | id, actor\_id, verb, object, created\_at |

### Quality bar for the UI

- Every screen has loading, empty and error states; empty states use the Warli illustrations.
- Keyboard shortcuts for review and queue control; visible focus rings in saffron.
- Playwright tests cover the main flows in both themes, with screenshot comparisons.
- No action that changes files happens without a visible result: every button shows its job in the queue.

## Repository layout

One Python package, `sutramotion`, organised by pipeline stage, plus a `web/` front end. Only `engine/` knows about caching, only `gpu/` touches GPUs, and `api/` contains no media logic.

```text
sutramotion/
├── pyproject.toml              # package 'sutramotion', console script 'sutramotion'
├── uv.lock
├── SPEC.md  CLAUDE.md  THIRD_PARTY.md  DECISIONS.md  PROGRESS.md
├── config/
│   ├── brand.yaml  formats.yaml  lexicon.yaml  gpu.yaml  gpu_bench.json  bakeoff.txt
├── public_facts/example_model.yaml
├── private/                    # gitignored, never exported
│   ├── voices/presenter_v1/{ref.wav, ref.txt, consent.md}
│   └── denylist.txt
├── assets/
│   ├── brand/        logo-emblem.svg  wordmark.svg  warli/*.svg  motifs/*.svg
│   ├── avatar/placeholder_v1/  avatar/presenter_v1/
│   └── fonts/        Montserrat  Inter  JetBrainsMono
├── sutramotion/
│   ├── cli.py
│   ├── models/       project.py facts.py lexicon.py storyboard.py formats.py brand.py plan.py cuemap.py bundle.py
│   ├── compile/      loader.py resolve.py lint.py privacy.py planner.py report.py classify.py
│   ├── engine/       hashing.py cache.py verify.py pins.py dag.py executor.py journal.py explain.py
│   ├── nodes/        tts.py audio_norm.py scene_audio.py align.py visemes.py manim.py avatar.py
│   │                 captions.py ass.py composite.py master_audio.py final.py thumbnail.py qc.py manifest.py bundle.py
│   ├── providers/
│   │   ├── tts/      base.py kokoro_worker.py espeak.py recorded.py worker_client.py qwen_worker.py chatterbox_worker.py
│   │   ├── align/    base.py whisperx_worker.py proportional.py
│   │   ├── lipsync/  base.py amplitude.py rhubarb.py
│   │   ├── llm/      base.py none.py openai_compat.py
│   │   └── critic/   base.py none.py vision_llm.py
│   ├── render/       manim_entry.py cue_scene.py style.py layout.py
│   │   └── templates/  __init__.py title_card.py model_scale.py tokenization.py transformer_stack.py
│   │                   training_loop.py roadmap.py brand_sting.py lower_third.py end_card.py
│   ├── avatar/       rig.py states.py motion.py compositor.py placeholder.py
│   ├── media/        ffmpeg.py probe.py wav.py loudness.py
│   ├── gpu/          devices.py leases.py scheduler.py monitor.py training_claim.py
│   ├── jobs/         queue.py worker.py events.py
│   ├── services/     ideas.py projects.py builds.py takes.py review.py bundles.py users.py   # shared by CLI and API
│   ├── api/          app.py auth.py routes/*.py sse.py
│   ├── db/           schema.sql migrations/ session.py
│   └── util/         paths.py log.py
├── web/                        # React + Vite + TypeScript
│   ├── src/theme/    tokens.ts (generated from brand.yaml)
│   ├── src/screens/  Home Ideas Project Storyboard VoiceLab Preview Review Queue Facts Publish Settings
│   ├── src/components/ Player FilmStripProgress GpuLaneCard IdeaCard CommentPin WarliIcon
│   └── tests/        Playwright
├── projects/
│   ├── fixture_demo/           # 2 scenes, about 10 s, both formats; end-to-end test
│   └── sutramotion_intro/
│       ├── project.yaml  storyboard.yaml  takes.yaml
│       ├── recordings/  visemes_override/
│       └── build/                # gitignored
├── cache/                      # gitignored
└── tests/  unit/ property/ golden/ e2e/ providers/ api/
```

### Module responsibilities

| Module | Owns | Must not |
| --- | --- | --- |
| `models/` | Data shapes and validation | Do I/O beyond parsing |
| `compile/` | YAML to `plan.json`, lints, build class, claims report | Touch media or cache |
| `engine/` | Hashing, cache, verification, pins, scheduling of nodes, journal | Know what any node does |
| `nodes/` | One function per node: inputs to outputs in a temp dir | Read YAML or decide caching |
| `providers/` | External engines behind interfaces | Know about scenes or the DAG |
| `render/` | Manim entry, `CueScene`, layouts, templates | Read anything except its job file |
| `media/` | Every FFmpeg and ffprobe call | Be bypassed |
| `gpu/` | Device discovery, leases, training claims, worker launch and monitoring | Import torch |
| `jobs/` | Queue, worker daemon, event stream | Contain business rules |
| `services/` | Every user action, used by both CLI and API | Return HTTP types |
| `api/` | HTTP, auth, SSE | Run media work or touch files directly |
| `web/` | UI only | Hold business rules; it trusts the API |
| `util/paths.py` | Allowed roots, private-path gate |  |

## CLI reference

The CLI and the web app expose the same actions through `services/`; anything you can click, you can script.

| Command | What it does |
| --- | --- |
| `sutramotion init [--project NAME]` | Scaffolds a project, default config, placeholder avatar rig |
| `sutramotion doctor` | Checks FFmpeg and libass, fonts, Manim, provider envs, LLM endpoint, GPU UUIDs, training claim |
| `sutramotion serve` / `sutramotion worker` | Runs the web app / the job worker with the GPU scheduler |
| `sutramotion user add NAME --role ROLE` | Creates an account |
| `sutramotion check <project>` | Compile and lint; writes `plan.json`, `claims_report.md`, build class |
| `sutramotion build <project> [--format youtube,reel,all] [--scene ID] [--until NODE] [--foreground] [--preview]` | Enqueues (or runs) a build; class is decided by the inputs |
| `sutramotion audio <project> [--scene ID] [--retake SEG] [--accept SEG:TAKE]` | Narration only, takes management |
| `sutramotion voice bakeoff --providers A,B,...` | Blind TTS comparison |
| `sutramotion draft <project> --topic T [--scenes N] [--seconds S]` | LLM storyboard draft |
| `sutramotion idea add "title" [--hook ...]` / `sutramotion idea list` | Ideas board from the terminal |
| `sutramotion status <project>` | Stage, progress, nodes, warnings, approvals |
| `sutramotion explain <project> <node>` | Why a node is rebuilding |
| `sutramotion gpu list` / `sutramotion gpu claim --for training --uuid U` / `sutramotion gpu release` / `sutramotion gpu bench` | Card discovery, training claims, benchmarks |
| `sutramotion qc <project> [--format F]` | Re-runs final QC |
| `sutramotion approve <project> scene <ID> --format F` / `bundle <BUNDLE_ID>` | Approval bound to hashes |
| `sutramotion publish <project> --format F` | Publishes an approved bundle |
| `sutramotion avatar check <rig>` | Validates rig files |
| `sutramotion gc [--dry-run]` | Removes unpinned cache entries |

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Success (warnings allowed) |
| 2 | Compile or lint error |
| 3 | Media node failed with no fallback |
| 4 | Final QC failed |
| 5 | Approval missing or stale |
| 6 | Environment problem found by `doctor` |

## Single-pass build sequence and acceptance tests

The agent builds in eleven phases within one session and may not start a phase until the previous phase's test gate passes. Phases 1 to 10 need no GPU, no models and no network beyond package installs: GPU code is tested against a fake device backend. Phase 11 adds real providers and needs your go-ahead.

| Phase | Deliverables | Test gate |
| --- | --- | --- |
| 1. Skeleton | `pyproject.toml`, `sutramotion` CLI stub, all Pydantic models (project, facts, lexicon, storyboard, formats, brand, plan, cue map, bundle), canonical hashing, `doctor`, `init` | Valid files load; unknown keys and bad values fail with clear messages; hashes stable across runs and key orders |
| 2. Compiler | Placeholders, lexicon, all lints, privacy scan, build-class classifier, reel-cut validation, planner, claims report | One fixture per rule fails with the expected message; internal fact blocks even with `--draft`; placeholder voice forces class draft; a clean storyboard compiles |
| 3. Engine and jobs | Cache with atomic writes, verification, pins, DAG, executor, journal, `explain`, `gc`; SQLite queue and `sutramotion worker` | Second run executes nothing; one input change reruns only dependents; killed worker resumes only missing nodes; corrupted output is detected and rebuilt; `gc` never removes pinned entries |
| 4. Audio and timing | Kokoro worker, espeak and recorded providers, normalisation, scene audio, cue maps, `align` with proportional fallback, SRT | Property test: scene samples = frames x 1,600 and segments start on frame boundaries; word timings monotonic and inside their segment; SRT valid |
| 5. Visuals | `CueScene`, both layouts, six content templates and three brand templates, bounds check | Every template renders in 16:9 and 9:16 with exact frame counts; over-long label raises; no label in the Reel's top or bottom 250 px |
| 6. Avatar and composite | Placeholder rig, amplitude visemes, motion, compositor, ASS caption generator, composite with burn-in | Visemes one per frame, none shorter than 2 frames; alpha decodes; caption events stay in the band; composite frame count matches |
| 7. Assembly and release | Concat, master audio, mux, covers, QC per format, manifest, bundles, approvals, publish, recovery rules | End-to-end on `fixture_demo` for both formats: all QC passes; one-segment edit rebuilds exactly the golden node list; caption edit creates a new bundle and reopens approval; publish refuses drafts and stale approvals |
| 8. GPU scheduler | UUID discovery, leases, training claims, pinned worker launch, monitoring, external-process detection | With a fake device backend: claimed card never receives jobs; two lanes run concurrently; cancel kills the worker and releases the lease; thermal and external-process pauses work |
| 9. API | Services, auth and roles, REST routes, SSE events, media range requests | API tests per route and role; SSE delivers node progress for a running fixture build |
| 10. Web front end | Theme from `brand.yaml`, all screens, player with frame stepping, comments on frames, ideas board, GPU panel | Playwright: post idea, vote, convert to project, edit storyboard, build both formats, accept take, comment on a frame, approve bundle, publish; screenshots in both themes |
| 11. Real providers | Qwen3-TTS, Chatterbox, WhisperX, Rhubarb workers; OpenAI-compatible drafter; optional vision critic; `sutramotion gpu bench` | Contract tests shared with fallbacks, behind markers such as `pytest -m provider_qwen3tts`; each skips cleanly when absent |

### First production milestone (with you, after phase 11)

1. Run GPU verification steps 1 to 3 and record results.
2. Record the voice reference, run the bake-off, choose the provider.
3. Approve the presenter rig artwork.
4. Build one 30-second scene (presenter plus `TransformerStack`) as a release candidate in both formats.
5. Review in the web app, accept takes, approve both bundles, publish.

Only after this milestone does the full 85-second explainer become its own script and production milestone.

### Acceptance criteria

| Requirement | Proven by |
| --- | --- |
| Manual and LLM scripts share one pipeline | Phase 2 fixtures; phase 11 drafter test goes through `compile/` |
| Narration generated locally | No network calls in `providers/tts` (socket use asserted in tests) |
| Correct diagram counts and labels in both formats | Facts-only params, validators, phase 5 tests |
| Animated presenter and captions follow real audio | Phase 4 property tests; phase 6 tests |
| Only invalidated work rebuilds; approved work survives | Phase 3 and 7 golden tests; pins |
| Facts, privacy and draft/release separation enforced | Phase 2 and 7 tests |
| Valid MP4, SRT, cover and manifest per format | Phase 7 QC |
| Both GPUs used safely alongside training | Phase 8 tests; GPU verification table |
| Team can share ideas, control builds and track progress | Phase 9 and 10 tests |
| Explicit approval of the exact shipped files | Bundle tests in phase 7; Playwright approval flow |

The last automated step of the session is `sutramotion build projects/sutramotion_intro --format all` with fallback providers, which produces DRAFT-watermarked YouTube and Reels versions visible in the web app.

## First video storyboard

Six scenes, about 85 seconds, at 2.5 words per second. The narration below is a starting draft in storyboard syntax; every number is a fact reference, so nothing renders until those facts are approved against your chosen checkpoint.

| # | Scene | Template | Avatar | Target | Words | Draft narration | Cues |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Introduction | `TitleCard` | full | 10 s | 25 | "I'm building {{model.name}}, a small language model trained from scratch for recruitment tasks. Here's how it works." | `title_in`, `hold` |
| 2 | Why small? | `ModelScale` | corner | 15 s | 37 | "Frontier models are enormous and costly to run. {{model.name}} has {{model.parameter\_count}}. That's small enough to train, test and change quickly on my own hardware." | `show_items`, `highlight_ours` |
| 3 | Text to tokens | `Tokenization` | off | 15 s | 37 | "Before the model reads anything, text is split into tokens. Each token gets an ID. Each ID becomes a vector the model can compute with." | `show_text`, `split_tokens`, `show_ids`, `to_vectors` |
| 4 | Inside the architecture | `TransformerStack` | off | 20 s | 50 | "Those vectors flow through {{architecture.layer\_count}} transformer layers. {{architecture.local\_layers}} use local attention over nearby tokens. {{architecture.global\_layers}} look across the whole sequence, so information can travel far." | `reveal_stack`, `highlight_local`, `highlight_global` |
| 5 | How training works | `TrainingLoop` | corner | 15 s | 37 | "Training is next-token prediction. The model guesses the next token, measures how wrong it was, and nudges its weights. That loop ran over {{training.tokens\_total}}." | `predict`, `measure_loss`, `update_weights` |
| 6 | What's next | `Roadmap` | full | 10 s | 25 | "Next, I'm extending context toward {{context.target}} and testing real recruitment tasks. Follow along." (`tense: planned`) | `show_items`, `emphasise_next` |

The tokenization scene uses a synthetic sentence such as "Senior Python developer, Bengaluru, five years" (written without digits), tokenised offline with your real tokenizer, and is labelled as a synthetic example on screen. Scene 2's ModelScale compares against reference sizes that need their own public facts (for example a widely known open model's published parameter count), or it shows only your model with a log-scale bar.

### Facts this storyboard needs

| Fact id | Kind | Status needed | Where it comes from |
| --- | --- | --- | --- |
| `model.name` | concept | approved | Fixed |
| `model.parameter_count` | implemented | approved | Count from the chosen checkpoint's weights, not the README |
| `architecture.layer_count` | implemented | approved | Checkpoint config |
| `architecture.local_layers` | implemented | approved | Checkpoint config |
| `architecture.global_layers` | implemented | approved | Checkpoint config |
| `training.tokens_total` | measured | approved | Training logs for that checkpoint |
| `context.target` | target | approved | Your roadmap; narrated as planned only |

Thumbnail: "A Small Language Model, Built From Scratch", background from scene 4, presenter head bottom right.

**Reel cut (about 30 seconds):** a reel-only hook scene ("I trained my own language model. Here's what's inside."), then scene 4 (architecture), then a 4-second end card. Two hook variants are rendered for the team to choose between in Review. Captions are word-level `sutramotion_pop`, and the cover uses the architecture frame with the title inside the centre crop.

## Out of scope for v4

These are deliberately excluded so the build fits one pass. Each already has a hook in the v4 design, so adding it later does not mean restructuring.

| Excluded | Why not now | Hook already in v4 |
| --- | --- | --- |
| Direct upload to YouTube and Instagram | Needs OAuth app review and platform API approval | Publish screen produces upload-ready files and text |
| Required AI B-roll (SDXL, Wan, LTX) | AMD's ROCm notes report abnormal colours for Wan2.2 TI2V 5B on some Radeon cards including the R9700; generated footage must never block export | Optional `broll` worker on the R9700 lane; assets pass a visual acceptance test (colour histogram against reference, no frozen or black frames, human approval) and need a licence record before release |
| Background music | Licensing and ducking work | `master_audio` node is where it mixes in |
| Word-level animation cues inside templates | Segment cues plus splitting are enough for now | `words.json` already exists per scene |
| 3D or photoreal avatar | Large effort, small gain at corner size | Avatar node consumes visemes; a renderer can be swapped |
| Multilingual narration | English first | Lexicon, TTS provider and captions are per project |
| Cross-scene transitions | Would break stream-copy concatenation | Templates fade in and out |
| Internet-facing hosting | Security surface | LAN, Tailscale or HTTPS reverse proxy only |

## Kickoff prompt for the coding agent

Save this file as `SPEC.md` (together with `architecture.md`, `dual_gpu_connection.md`, `plan.md` and `checklist.md`) in an empty repository named `sutramotion`, copy the logo PNGs into `assets/brand/`, put the rules block below in `CLAUDE.md`, then start the agent with the prompt.

### CLAUDE.md rules

```markdown
# Rules for this repository (SutraMotion)
- SPEC.md is the source of truth. If code and SPEC disagree, follow SPEC and record the conflict in DECISIONS.md.
- Read architecture.md and dual_gpu_connection.md for reference code; follow plan.md task by task.
- Tick an item in checklist.md only after its verification command passes; log evidence in PROGRESS.md.
- Build phases 1 to 10 in order. Do not start a phase until `pytest -m "not provider"` (and Playwright from phase 10) passes for all earlier phases.
- Never install torch, ROCm packages or model weights into the core .venv.
- Never read, write or list anything under private/ except through sutramotion/util/paths.py.
- Every FFmpeg or ffprobe call goes through sutramotion/media/ffmpeg.py.
- GPU code goes through sutramotion/gpu/; refer to cards by UUID only; test with the fake device backend.
- The API and web front end never run media work; they call services/ and enqueue jobs.
- Colours, fonts and motifs come from config/brand.yaml only; no hard-coded hex values in web/ or templates.
- No network calls outside providers/llm and package installs.
- Copy code from other projects only if MIT, BSD or Apache licensed, and add it to THIRD_PARTY.md. Never copy AGPL code (for example OpenMontage).
- Do not modify system ROCm, drivers or global Python.
- When SPEC does not cover a decision, choose the simplest option, record it in DECISIONS.md, and continue.
```

### Prompt

```text
Read SPEC.md and CLAUDE.md fully before writing code.

Implement SutraMotion exactly as specified, in a single session, following phases 1 to 10 in
"Single-pass build sequence and acceptance tests". For each phase:
  1. implement the deliverables,
  2. write the listed tests,
  3. run them and fix failures until green,
  4. append a short entry to PROGRESS.md (what was built, test results, open issues).

Use uv with Python 3.11 and Node 22. Install system packages if missing: ffmpeg (with libass),
espeak-ng. Vendor the Montserrat, Inter and JetBrains Mono fonts into assets/fonts.
Trace the logo PNGs in assets/brand/ into simple placeholder SVGs and note in DECISIONS.md that
the final SVGs should come from the designer.

Create projects/fixture_demo (2 scenes, about 10 s, both formats) and projects/sutramotion_intro
(storyboard and Reel cut from SPEC "First video storyboard"; use clearly fake placeholder fact
values marked status: draft).

When phase 10 is green, run:
  sutramotion doctor
  sutramotion build projects/fixture_demo --format all --foreground
  sutramotion build projects/sutramotion_intro --format all --foreground
  sutramotion serve   (and check the build appears in the web app)
and report output paths, durations, QC results, screenshots of Home, Ideas, Review and Queue,
and any warnings.

Phase 11: implement the provider workers and their contract tests, but do not download model
weights, create provider environments or run GPU benchmarks until I confirm. Leave setup
commands in docs/providers.md and docs/gpu.md.

Do not stop to ask questions unless a step would change something outside this repository.
```

### What you do after the agent finishes

1. Verify facts against your checkpoint and set them to `approved` in `public_facts/example_model.yaml`.
2. Fill `private/denylist.txt` with dataset names, sources and internal identifiers.
3. Find both cards' UUIDs with `sutramotion gpu list`, set roles in `config/gpu.yaml`, and make your training launcher call `sutramotion gpu claim --for training`.
4. Run GPU verification steps 1 to 3 with training idle.
5. Record `ref.wav`, `ref.txt` and `consent.md`, approve the provider environments, and run the voice bake-off in Voice Lab.
6. Replace the placeholder rig and logo SVGs with final artwork; run `sutramotion avatar check`.
7. Create accounts for your team and post the first ideas.
8. Run the first production milestone: one 30-second scene, both formats, approved and published.

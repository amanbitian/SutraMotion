# SutraMotion — Verification Checklist (checklist.md)

Verification for the separate AI Video Editor is tracked in [its implementation ledger](../docs/ai-editor/implementation-ledger.md) and [test and media evidence](../docs/ai-editor/verification.md).

> Use this file to prove, feature by feature, that SutraMotion has been built as specified. Every item has an ID, the
> requirement, where it is specified, and **how to verify it**. An item may be ticked only when its verification has
> actually been run and passed in the current code.
>
> **How to tick:** change `[ ]` to `[x]` and add a line to `PROGRESS.md` under the task that satisfied it:
> `CK-XXX-NN: <command> → <result summary>`. If a later change breaks an item, untick it.
>
> **Alignment check for agents:** before saying a phase is complete, run `python scripts/checklist_status.py` (§0) and
> make sure every item mapped to that phase is ticked. Items marked **(M)** need a human; leave them for the owner.

References: `spec.md` = S, `architecture.md` = A, `dual_gpu_connection.md` = D, `plan.md` = P.

---

## 0. Checklist tooling

`scripts/checklist_status.py` (Reference) prints counts per section and lists unticked items for a phase:

```python
import re, sys, pathlib
rows = re.findall(r"^\| \[( |x)\] \| (CK-[A-Z0-9]+-\d+) \| (.*?) \| (.*?) \| (.*?) \| ((?:P[\d.]+|M\d)(?: / (?:P[\d.]+|M\d))?) \|$",
                  pathlib.Path("checklist.md").read_text(), re.M)
phase = sys.argv[1] if len(sys.argv) > 1 else None
by_sec: dict[str, list[int]] = {}
for done, cid, *_rest, ph in rows:
    sec = cid.split("-")[1]
    by_sec.setdefault(sec, [0, 0]); by_sec[sec][1] += 1; by_sec[sec][0] += done == "x"
    if phase and phase in [p.split(".")[0] for p in ph.split(" / ")] and done != "x":
        print("OPEN", cid, ph)
for sec, (d, t) in sorted(by_sec.items()):
    print(f"{sec:6} {d:3}/{t:<3}")
```

Usage: `python scripts/checklist_status.py P4` lists open items for phase 4.

---

## 1. Core and bootstrap (CK-CORE)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-CORE-01 | Package installs in core `.venv` with Python 3.11; `sutramotion` command exists | S Technology stack; P §2 | `uv pip install -e ".[dev]" && sutramotion --help` | P0 |
| [ ] | CK-CORE-02 | Import contracts hold (no torch in core; API isolated) | S Build contract 9, 11, 12 | `lint-imports` exits 0 | P0 |
| [ ] | CK-CORE-03 | Every file model rejects unknown keys | S Pydantic models; A §7.1 | `pytest tests/unit/test_models.py -k unknown` | P1.1 |
| [x] | CK-CORE-04 | Facts: spoken forms without digits; measured facts need evidence for the snapshot checkpoint | S facts.yaml rules; A §7.2 | `pytest tests/unit/test_models.py -k "spoken or measured"` | P1.1 |
| [x] | CK-CORE-05 | `project.yaml` enforces fps 30 and 48 kHz | S project.yaml; A §7.5 | test sets fps 25 → ValidationError | P1.1 |
| [ ] | CK-CORE-06 | Loader round-trips YAML preserving comments | A §5, P1.2 | `pytest tests/unit/test_loader.py` | P1.2 |
| [ ] | CK-CORE-07 | Every CLI command in the spec exists (`--help` lists all) | S CLI reference | `pytest tests/unit/test_cli_help.py` | P1.5 |
| [ ] | CK-CORE-08 | `sutramotion doctor` reports required/optional items; exit 6 when a required item fails | S CLI reference; P1.6 | `pytest tests/unit/test_doctor.py`; run `sutramotion doctor` | P1.6 |
| [x] | CK-CORE-09 | `sutramotion check` writes `plan.json` and `claims_report.md` | S Fact binding; A §8.8 | `sutramotion check projects/fixture_demo && ls projects/fixture_demo/build/compiled` | P2.7 |

## 2. Security and paths (CK-SEC)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-SEC-01 | Path helpers reject `..`, absolute paths and symlinks leaving their root | A §22 | `pytest tests/unit/test_paths.py -k traversal` | P1.4 |
| [ ] | CK-SEC-02 | Only allow-listed modules can resolve paths under `private/` | S Isolation boundaries; A §22 | test calling `private_path` from `sutramotion.api.*` raises PermissionError | P1.4 |
| [ ] | CK-SEC-03 | Passwords hashed with argon2id; sessions expire; mutating requests need `X-SutraMotion: 1` | A §19.1, §22 | `pytest tests/api/test_auth.py` | P9.2 |
| [x] | CK-SEC-04 | Media route cannot serve files outside project build/cache or under `private/` | A §19.4 | `pytest tests/api/test_media_range.py -k traversal` | P9.5 |

## 3. Facts, lints and compile (CK-FACT)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [x] | CK-FACT-01 | `{{fact}}` resolves to `display` in text and `spoken` in TTS text | S Compiler passes 3 | `pytest tests/compile/test_resolve.py -k resolve` | P2.1 |
| [ ] | CK-FACT-02 | Unknown fact → `E_UNKNOWN_FACT` | S passes 3 | fixture `unknown_fact.yaml` | P2.1 |
| [ ] | CK-FACT-03 | Draft fact → error, or warning + DRAFT watermark with `--draft` | S passes 4 | fixture `draft_fact.yaml` both modes | P2.1 |
| [ ] | CK-FACT-04 | Internal fact blocks every render, even with `--draft` | S passes 4; Release eligibility | fixture `internal_fact.yaml` with draft=True | P2.1 |
| [ ] | CK-FACT-05 | Digits, `%`, `10x`, number words rejected unless from facts or `literal_tokens` | S passes 5 | fixtures `raw_number.yaml`, `number_word.yaml`; `GPT-2` allowed via lexicon | P2.1 |
| [ ] | CK-FACT-06 | Tense lint: target facts only in `planned`; measured only in `measured` | S passes 6 | fixture `tense.yaml` | P2.1 |
| [ ] | CK-FACT-07 | Comparison phrases require `claim_fact` → approved measured fact | S passes 7 | fixture `comparison.yaml` | P2.3 |
| [ ] | CK-FACT-08 | Template params validated incl. cross-field rules; `@fact` refs resolved; cue coverage/order enforced | S passes 8–10 | fixtures `bad_params.yaml`, `cue_missing.yaml`, `cue_unknown.yaml` | P2.3 |
| [ ] | CK-FACT-09 | Lexicon applied whole-word to spoken text only; spoken text has no digits after lexicon | S passes 11; A §8.5 | `pytest tests/compile/test_lexicon.py` | P2.4 |
| [ ] | CK-FACT-10 | All issues reported at once (passes never stop early) | A §8.1 | fixture with 3 different errors → 3 issues | P2.7 |

## 4. Privacy (CK-PRIV)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-PRIV-01 | Denylist terms and `re:` patterns detected | S Privacy scan | `pytest tests/compile/test_privacy.py -k denylist` | P2.5 |
| [ ] | CK-PRIV-02 | Built-ins detect URLs, emails, absolute paths, percentage mixes | S Privacy scan; A §8.6 | `pytest ... -k builtin` | P2.5 |
| [ ] | CK-PRIV-03 | Scan covers narration, titles, labels, thumbnail text at compile; captions, MP4 tags, public manifest after render | S surfaces table | compile fixture + `test_qc.py -k privacy` | P2.5 / P7.4 |
| [ ] | CK-PRIV-04 | Hit messages never print the denylisted term itself | S Privacy scan | assert term not in error text or logs | P2.5 |

## 5. Engine, cache and recovery (CK-ENG)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [x] | CK-ENG-01 | Canonical hashing stable across key order, float noise, Path/str | A §9.1 | `pytest tests/unit/test_hashing.py` | P1.3 |
| [ ] | CK-ENG-02 | Cache commit is atomic; `meta.json` written last | S Cache layout; A §9.2 | `pytest tests/engine/test_cache.py -k atomic` | P3.1 |
| [ ] | CK-ENG-03 | Directory without `meta.json` counts as missing | S Cache layout | `pytest ... -k missing_meta` | P3.1 |
| [ ] | CK-ENG-04 | Resume reuses only verified artifacts; corrupted ones are quarantined and rebuilt | S Recovery rule 1; A §9.3 | `pytest tests/engine/test_verify.py` | P3.2 |
| [ ] | CK-ENG-05 | GC removes only unpinned entries; `--dry-run` reports sizes | S Recovery rule 4; A §9.4 | `pytest tests/engine/test_pins.py` | P3.3 |
| [x] | CK-ENG-06 | Node keys include upstream keys; template source hash invalidates only its scenes | S Hashing | `pytest tests/engine/test_dag.py` | P3.4 |
| [x] | CK-ENG-07 | Second run executes nothing | S Single-pass phase 3 | `pytest tests/engine/test_executor.py -k second_run` | P3.5 |
| [ ] | CK-ENG-08 | One input change reruns only its dependents | S Invalidation examples | `pytest ... -k invalidation` | P3.5 |
| [ ] | CK-ENG-09 | Failure skips dependents, siblings complete; rerun finishes only missing nodes | S Executor | `pytest ... -k failure_resume` | P3.5 |
| [ ] | CK-ENG-10 | `sutramotion explain <node>` names the changed input | S CLI reference | `pytest ... -k explain` | P3.5 |

## 6. Jobs and worker (CK-JOB)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-JOB-01 | SQLite schema created in WAL mode | A §17.1 | `sqlite3 data/sutramotion.db "PRAGMA journal_mode"` → wal | P3.6 |
| [x] | CK-JOB-02 | Concurrent claimers never take the same job | A §17.2 | `pytest tests/jobs/test_queue.py -k concurrent` | P3.6 |
| [x] | CK-JOB-03 | Running jobs become `interrupted` and re-queue after worker restart | S Recovery rule 5 | `pytest ... -k interrupted` | P3.6 |
| [ ] | CK-JOB-04 | Cancel stops scheduling within 1 s and terminates subprocesses within 10 s | A §10.3 | `pytest ... -k cancel` | P3.6 |

## 7. Media (CK-MED)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-MED-01 | Resample to 48 kHz mono float with soxr; errors include stderr tail | S Normalisation; A §13 | `pytest tests/media/test_audio_media.py` | P4.1 |
| [ ] | CK-MED-02 | Composite uses identical encoder settings for every scene (stream-copy safe) | S Per-scene composite | `pytest tests/media/test_composite.py -k concat_copy` | P6.5 |
| [ ] | CK-MED-03 | Master audio: exact-sample concat, 2-pass loudnorm, padded/trimmed to frames × 1,600 | S Final assembly 2 | `pytest tests/media/test_master.py` | P7.1 |
| [ ] | CK-MED-04 | Final: concat by stream copy, AAC encoded once, metadata stripped except title, faststart | S Final assembly 1, 3 | `pytest tests/media/test_final.py` | P7.2 |

## 8. Audio and takes (CK-AUD)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-AUD-01 | espeak provider synthesises a WAV; marked draft-only | S Providers | `pytest tests/audio/test_tts_fallbacks.py -k espeak` | P4.2 |
| [ ] | CK-AUD-02 | recorded provider errors with the expected path when a file is missing | S Providers | `pytest ... -k recorded` | P4.2 |
| [ ] | CK-AUD-03 | Kokoro worker runs on CPU via JSON-lines protocol; missing env falls back to espeak with warning | S Providers | `pytest tests/audio -m "provider or not provider" -k kokoro` | P4.3 |
| [ ] | CK-AUD-04 | Normalisation trims silence (−45 dBFS, 40 ms margin) and warns on clipping/silence | S Normalisation | `pytest tests/audio/test_norm.py` | P4.4 |
| [ ] | CK-AUD-05 | Retake creates take n+1; accepted take unchanged until a new accept | S Recovery rule 3 | `pytest tests/audio/test_takes.py -k retake` | P4.8 |
| [ ] | CK-AUD-06 | Acceptance void when spoken text changes (`spoken_sha` mismatch) | A §5.2 | `pytest ... -k spoken_sha` | P4.8 |

## 9. Timing (CK-TIME)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-TIME-01 | Scene WAV length = total_frames × 1,600 exactly | S Scene audio assembly | `pytest tests/property/test_timing.py` | P4.5 |
| [ ] | CK-TIME-02 | Every segment starts on a frame boundary; audio never stretched | S Frame math | same property test | P4.5 |
| [ ] | CK-TIME-03 | Cue map spans match segments; gaps and pads as configured | S Cue map | `pytest tests/audio -k cuemap` | P4.5 |
| [ ] | CK-TIME-04 | Word timings monotonic, frame-snapped, inside their segment; proportional fallback works | S Word alignment; A §11.3 | `pytest tests/audio/test_align_proportional.py` | P4.6 |

## 10. Captions (CK-CAP)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-CAP-01 | SRT: ≤ 42 chars/line, ≤ 2 lines, ≥ 1 s per block, no overlaps | S Captions from the same map | `pytest tests/captions/test_srt.py` | P4.7 |
| [x] | CK-CAP-02 | VTT generated alongside SRT | S Captions | `pytest ... -k vtt` | P4.7 |
| [ ] | CK-CAP-03 | ASS colour/time conversion correct | A §12.2 | `pytest tests/captions/test_ass.py -k convert` | P6.4 |
| [ ] | CK-CAP-04 | Lines ≤ 4 words, ≤ 2 lines, break at punctuation, never across segments | S Animated captions 2 | `pytest ... -k grouping` | P6.4 |
| [ ] | CK-CAP-05 | Active word in saffron with 6-frame pop (style `sutramotion_pop`) | S Animated captions 3 | `pytest ... -k style` | P6.4 |
| [ ] | CK-CAP-06 | Captions burned per scene in the composite encode; libass renders the file | S Animated captions 4 | `pytest tests/media/test_composite.py -k ass` | P6.5 |

## 11. Visuals (CK-VIS)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-VIS-01 | Six content templates registered with Params, cues, labels | S Template catalogue | `pytest tests/compile/test_templates_static.py` | P2.2 |
| [ ] | CK-VIS-02 | `CueScene` advances in whole frames; `during`/`at`/`hold_to_end` behave as specified | S Using cues inside Manim | `pytest tests/render/test_cue_scene.py` | P5.2 |
| [ ] | CK-VIS-03 | Labels outside the content box or smaller than 28 px fail the render | S How a scene renders 4 | `pytest tests/render -k bounds` | P5.2 |
| [ ] | CK-VIS-04 | Every template renders exact frame counts in 16:9 and 9:16 | S Single-pass phase 5 | `pytest tests/render/test_templates_render.py -m slow` | P5.3 |
| [ ] | CK-VIS-05 | `TransformerStack` asserts local + global = total; > 32 layers drawn as groups | S Template catalogue | `pytest ... -k transformer` | P5.3 |
| [ ] | CK-VIS-06 | `Tokenization` requires `synthetic: true` and draws a "synthetic example" tag | S Template catalogue | `pytest ... -k tokenization` | P5.3 |
| [ ] | CK-VIS-07 | Manim node fixes ±1 frame, errors on larger mismatch | A §14.3 | `pytest tests/render/test_manim_node.py` | P5.5 |

## 12. Avatar (CK-AV)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-AV-01 | `sutramotion init` generates a placeholder rig with `approved: false` | S Avatar; A §15.3 | `pytest tests/unit/test_init.py -k rig` | P1.6 |
| [x] | CK-AV-02 | `sutramotion avatar check` validates files, same canvas, RGBA | S Rig format | `pytest tests/avatar/test_rig.py` | P6.1 |
| [ ] | CK-AV-03 | Amplitude visemes: one per frame, X outside speech, min hold 2 frames | S Viseme providers | `pytest tests/avatar/test_visemes.py` | P6.2 |
| [ ] | CK-AV-04 | Viseme overrides applied last and included in the cache key | S Viseme providers | `pytest ... -k override` | P6.2 |
| [ ] | CK-AV-05 | Blinks deterministic per scene; breathing and head motion within spec | S Procedural motion | `pytest tests/avatar/test_compositor.py -k motion` | P6.3 |
| [ ] | CK-AV-06 | Avatar FFV1 BGRA output decodes with alpha and matches frame count | S Rendering | `pytest ... -k ffv1` | P6.3 |

## 13. Output formats (CK-FMT)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-FMT-01 | Format profiles load from `config/formats.yaml` (youtube 1920×1080, reel 1080×1920) | S Format profiles | `pytest tests/render/test_layout.py -k profiles` | P5.1 |
| [ ] | CK-FMT-02 | Reel layout zones: 0–250 and 1670–1920 text-free; content 250–1150; captions 1150–1450; avatar 1450–1670 | S 9:16 layout | `pytest ... -k reel_zones` | P5.1 |
| [ ] | CK-FMT-03 | Narration voiced once and shared across formats (audio nodes have no format in key) | S Output formats; A §10.2 | `pytest tests/engine/test_plan_graph.py -k shared_audio` | P7.6 |
| [ ] | CK-FMT-04 | Reel cut subset/order and hook variants render on the cached body | S Reel cut | `pytest ... -k hook_variants` | P7.6 |
| [ ] | CK-FMT-05 | Covers: 1280×720 (YouTube), 1080×1920 with title in grid-crop centre (Reel) | S Format profiles | `pytest tests/media/test_thumbnail.py` | P7.3 |

## 14. Brand (CK-BRAND)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-BRAND-01 | `BrandSting` (1.5 s YouTube / 1 s Reel) inserted at the start of each format | S Brand elements in video | `pytest tests/render/test_brand_templates.py -k sting` | P5.4 |
| [ ] | CK-BRAND-02 | `EndCard` with emblem + tagline in the last 4 s; `LowerThird` available | S Brand elements | `pytest ... -k endcard` | P5.4 |
| [ ] | CK-BRAND-03 | Emblem watermark at the format's position and 60% opacity | S Brand elements | `pytest tests/media/test_composite.py -k watermark` | P5.4 |
| [ ] | CK-BRAND-04 | Web theme generated from `config/brand.yaml`; Parchment and Indigo themes | S Brand system; A §20.2 | `node scripts/gen_tokens.mjs && grep -c -- "--sm-" web/src/theme/tokens.css` | P10.1 |
| [ ] | CK-BRAND-05 | No hex colours in `web/src` outside generated tokens | S Build contract (brand) | `npm run lint:colors` exits 0 | P10.1 |
| [ ] | CK-BRAND-06 | Montserrat/Inter/JetBrains Mono loaded from `assets/fonts`; player surround is neutral grey in both themes | S Type; Modes and assets | Playwright `visual.spec.ts` computed styles | P10.1 |

## 15. Quality gates (CK-QC)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [x] | CK-QC-01 | Stream check (codec, size, fps, pix_fmt, audio rate) per format | S Quality gates | `pytest tests/qc/test_qc.py -k streams` | P7.4 |
| [x] | CK-QC-02 | Full decode with no errors | S Quality gates | `pytest ... -k decode` | P7.4 |
| [x] | CK-QC-03 | A/V duration match within 1,024 samples | S Quality gates | `pytest ... -k av_match` | P7.4 |
| [x] | CK-QC-04 | Loudness −14 ± 1 LUFS, true peak ≤ −1 dBTP | S Quality gates | `pytest ... -k loudness` | P7.4 |
| [x] | CK-QC-05 | SRT valid, monotonic, within duration | S Quality gates | `pytest ... -k srt` | P7.4 |
| [ ] | CK-QC-06 | Black-frame detection (warning only, fades ignored) | S Quality gates | `pytest ... -k black` | P7.4 |
| [ ] | CK-QC-07 | Privacy re-scan of captions, tags, cover text, public manifest | S Quality gates | `pytest ... -k privacy` | P7.4 |
| [ ] | CK-QC-08 | Reel extras: captions in band, no labels in top/bottom 250 px, title in cover crop | S Quality gates (Reels) | `pytest ... -k reel` | P7.4 |
| [ ] | CK-QC-09 | Draft frames carry the DRAFT watermark | S Build classes | `pytest ... -k watermark` | P7.4 |
| [ ] | CK-QC-10 | Optional vision critic only flags; never blocks or edits | S Quality gates | `pytest tests/qc -k critic_flags_only` | P7.4 / P11.7 |

## 16. Release, bundles and approval (CK-REL)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-REL-01 | Placeholder voice (Kokoro/espeak) ⇒ draft class | S Build classes | `pytest tests/compile/test_classify.py -k voice` | P2.6 |
| [ ] | CK-REL-02 | Unapproved rig ⇒ draft class | S Build classes | `pytest ... -k rig` | P2.6 |
| [ ] | CK-REL-03 | Missing accepted takes for current text ⇒ draft class | S Build classes | `pytest ... -k takes` | P2.6 |
| [ ] | CK-REL-04 | `recorded` allowed in releases only when `release.allowed_voices` includes it | S Build classes | `pytest ... -k recorded_policy` | P2.6 |
| [ ] | CK-REL-05 | Manifest records class, config hash, fact snapshot, commit, tool versions, model hashes, GPU UUIDs, node keys | S Render manifest; Build contract 14 | `pytest tests/qc/test_manifest.py` | P7.5 |
| [ ] | CK-REL-06 | Bundle id = hash of video, captions, cover, public manifest | S Release bundles | `pytest tests/release/test_bundles.py -k id` | P7.7 |
| [ ] | CK-REL-07 | State machine candidate → qc_passed → approved → published; changes ⇒ superseded | S Release bundles; A §16.2 | `pytest ... -k states` | P7.7 |
| [ ] | CK-REL-08 | Approved/published bundles and accepted takes are pinned | S Recovery rule 4 | `pytest tests/engine/test_pins.py -k bundles` | P3.3 / P7.7 |
| [ ] | CK-REL-09 | Draft bundles can never be approved or published | S Build contract 3 | `pytest ... -k draft_blocked` | P7.7 |
| [ ] | CK-REL-10 | Editing a caption line or cover title reopens approval | S Release bundles | `pytest ... -k reopen` | P7.7 |
| [ ] | CK-REL-11 | Approval requires played-through (≥ 98% at 1× speed) | A §16.3 | `pytest tests/api -k played_through`; Playwright review spec | P7.7 / P10.7 |
| [ ] | CK-REL-12 | Publish copies files with `SHA256SUMS`; published files never change | S Release bundles | `pytest ... -k publish && sha256sum -c` | P7.7 |

## 17. End-to-end (CK-E2E)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-E2E-01 | `fixture_demo` builds both formats with fallbacks; all blocking QC passes | S Single-pass definition of done | `pytest tests/e2e -m slow` | P7.8 |
| [ ] | CK-E2E-02 | One-segment edit rebuilds exactly the golden node list | S Invalidation examples | same test, golden compare | P7.8 |
| [x] | CK-E2E-03 | `sutramotion_intro` builds both formats as DRAFT | S Kickoff prompt | `sutramotion build projects/sutramotion_intro --format all --foreground` | P7.8 |
| [ ] | CK-E2E-04 | Killing the worker mid-build then restarting completes the build reusing verified nodes | S Recovery rules | `pytest tests/e2e -k kill_resume` | P7.8 |

## 18. Dual-GPU service (CK-GPU)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-GPU-01 | Discovery lists UUID, bus, name, VRAM, temp, processes | D GPU-FR-01 | `pytest tests/gpu/test_devices_parse.py` (real fixtures) | P8.2 |
| [ ] | CK-GPU-02 | Config, leases, logs, manifests use UUIDs only | D GPU-FR-02 | `grep -RIn "HIP_VISIBLE_DEVICES=[0-9]" sutramotion` empty; test manifests | P8.2 |
| [x] | CK-GPU-03 | Calibration probe proves each UUID selects the intended card; mismatch ⇒ offline | D GPU-FR-03 | `pytest tests/gpu/test_calibration.py`; **(M)** `sutramotion gpu calibrate` on the workstation | P8.3 |
| [ ] | CK-GPU-04 | Roles map to cards by config; device env vars forbidden in `env` | D §4 | `pytest tests/gpu/test_config.py` | P8.1 |
| [x] | CK-GPU-05 | At most one SutraMotion lease per card | D GPU-FR-05 | `pytest tests/gpu/test_leases.py -k exclusive` | P8.5 |
| [ ] | CK-GPU-06 | Lease released automatically when the holder process dies | D GPU-NFR-04 | `pytest ... -k crash_release` | P8.5 |
| [x] | CK-GPU-07 | Claimed card never receives SutraMotion work | D GPU-FR-06 | `pytest tests/gpu -k claimed_card_never_granted` | P8.4 |
| [ ] | CK-GPU-08 | Legacy lock blocks both cards; unreadable claim blocks both | D §6.1 | `pytest ... -k "legacy or unreadable"` | P8.4 |
| [ ] | CK-GPU-09 | `gpu claim` waits for SutraMotion workers to leave the card; stale claims honoured until forced release | D §6.1–6.2 | `pytest ... -k "claim_waits or stale"` | P8.4 |
| [ ] | CK-GPU-10 | Workers pinned with `ROCR_VISIBLE_DEVICES=<UUID>`; `HIP_VISIBLE_DEVICES` removed; own process group | D GPU-FR-08 | `pytest tests/gpu/test_workers.py` | P8.6 |
| [ ] | CK-GPU-11 | Fallbacks: tts/align → CPU; drafter/critic/broll → skipped (node `skipped`, export continues) | D GPU-FR-09 | `pytest ... -k fallback` | P8.7 |
| [ ] | CK-GPU-12 | Single-lane mode when `concurrent_lanes_allowed: false` | D GPU-FR-10 | `pytest ... -k single_lane_mode` | P8.7 |
| [x] | CK-GPU-13 | Two lanes run concurrently when allowed | D GPU-FR-10 | `pytest ... -k two_lanes_concurrent` | P8.7 |
| [ ] | CK-GPU-14 | External process ⇒ `occupied_external`; thermal pause/resume with 5 °C hysteresis | D GPU-FR-11; §9.1 | `pytest ... -k "external or thermal"` | P8.7 |
| [ ] | CK-GPU-15 | Drafter: managed `llama-server` pinned by UUID, or external server card verified before use | D GPU-FR-12 | `pytest -m provider_llm`; **(M)** check process list | P11.6 |
| [ ] | CK-GPU-16 | Lane state written to `gpu_status` and `gpu.update` events every poll | D GPU-FR-13 | `pytest ... -k status_events` | P8.7 |
| [ ] | CK-GPU-17 | Every GPU node records its UUID in cache meta and manifest | D GPU-FR-14 | `pytest tests/engine/test_executor_gpu.py` | P8.8 |
| [ ] | CK-GPU-18 | `sutramotion gpu bench` steps 1–4 produce `config/gpu_bench.json` | D GPU-FR-15 | **(M)** owner runs steps | P11.9 |
| [ ] | CK-GPU-19 | Stale leases cleared and interrupted GPU nodes rerun after daemon restart | D GPU-FR-16 | `pytest ... -k restart` | P8.7 |
| [ ] | CK-GPU-20 | No GPU state/env access outside `sutramotion/gpu/`; no torch in core | D GPU-NFR-01, 02 | `lint-imports`; `scripts/check_gpu_boundary.sh` (greps for `rocm-smi` and `ROCR_VISIBLE` outside `sutramotion/gpu/`) prints nothing | P8.9 |

## 19. Services (CK-SVC)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-SVC-01 | Every CLI command and API route calls a service function (no business logic in `cli.py`/`api/`) | S Build contract 12; A §18 | code review + `lint-imports` | P9.1 |
| [ ] | CK-SVC-02 | Ideas: create, update, move, vote, link, draft, convert | S Screens (Ideas) | `pytest tests/services/test_ideas.py` | P9.1 |
| [ ] | CK-SVC-03 | Project stage derived from artifacts with per-stage percentages | S Progress tracking; A §18.1 | `pytest tests/services/test_projects.py -k stage` | P9.1 |
| [ ] | CK-SVC-04 | Render-time estimate from cache history | A §17.5 | `pytest ... -k estimate` | P9.1 |
| [ ] | CK-SVC-05 | Facts approval (owner) rewrites YAML preserving comments | A §18 | `pytest tests/services/test_facts.py` | P9.1 |

## 20. API (CK-API)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-API-01 | Login/logout/me with HttpOnly SameSite=Lax cookie | A §19.1 | `pytest tests/api/test_auth.py` | P9.2 |
| [ ] | CK-API-02 | Role ranks enforced on every route | S Roles; A §19.2 | `pytest tests/api -k permissions` | P9.2 |
| [ ] | CK-API-03 | Binds 127.0.0.1 by default; LAN only with flag and an owner account | S Deployment; A §22 | `pytest tests/api -k bind` | P9.2 |
| [ ] | CK-API-04 | Ideas routes | A §19.2 | `pytest tests/api/test_routes_ideas.py` | P9.3 |
| [ ] | CK-API-05 | Projects + estimate routes | A §19.2 | `pytest tests/api/test_routes_projects.py` | P9.3 |
| [ ] | CK-API-06 | Storyboard GET/PUT/check returns issues; saves even with errors | A §19.2 | `pytest tests/api/test_routes_storyboard.py` | P9.3 |
| [ ] | CK-API-07 | Builds enqueue/cancel/retry; jobs list/detail with nodes | A §19.2 | `pytest tests/api/test_routes_builds.py` | P9.3 |
| [ ] | CK-API-08 | Takes list/retake/accept | A §19.2 | `pytest tests/api/test_routes_takes.py` | P9.3 |
| [ ] | CK-API-09 | Comments with frame + region; threaded; resolve | S Review screen | `pytest tests/api/test_routes_review.py` | P9.3 |
| [ ] | CK-API-10 | Approvals bound to hashes | S Release bundles | `pytest ... -k approvals` | P9.3 |
| [ ] | CK-API-11 | Bundles list/publish | A §19.2 | `pytest tests/api/test_routes_bundles.py` | P9.3 |
| [ ] | CK-API-12 | GPU status and role update (owner only) | D GPU-FR-13 | `pytest tests/api/test_routes_gpus.py` | P9.3 |
| [ ] | CK-API-13 | SSE delivers events with ids; resumes from `Last-Event-ID` | A §19.3 | `pytest tests/api/test_sse.py` | P9.4 |
| [ ] | CK-API-14 | Media Range requests return 206 with correct headers; 416 when invalid | A §19.4 | `pytest tests/api/test_media_range.py` | P9.5 |

## 21. Web app (CK-UI)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-UI-01 | API client sends credentials and `X-SutraMotion: 1`; errors surfaced with issue lists | A §20.1 | unit tests (MSW) | P10.2 |
| [ ] | CK-UI-02 | Login; header with logo, triangle-band divider, theme toggle | S Brand system | `home.spec.ts` | P10.3 |
| [ ] | CK-UI-03 | Home: pipeline board with Warli stage icons, "Needs you", queue, both GPU lanes, activity | S Screens (Home) | `home.spec.ts` | P10.3 |
| [ ] | CK-UI-04 | Ideas board columns with drag and drop | S Screens (Ideas) | `ideas.spec.ts -g drag` | P10.4 |
| [ ] | CK-UI-05 | Votes, threaded comments with @mentions on ideas | S Screens (Ideas) | `ideas.spec.ts -g comments` | P10.4 |
| [ ] | CK-UI-06 | Draft with AI and Convert to project from an idea | S Screens (Ideas) | `ideas.spec.ts -g convert` | P10.4 |
| [ ] | CK-UI-07 | Ideas map links related ideas into series | S Screens (Ideas) | `ideas.spec.ts -g map` | P10.4 |
| [ ] | CK-UI-08 | Project page: film-strip progress per scene, build class badge, formats, estimate before Build | S Screens (Project) | `storyboard.spec.ts -g project` | P10.5 |
| [ ] | CK-UI-09 | Storyboard editor: reorder scenes, segment editor, fact picker | S Screens (Storyboard) | `storyboard.spec.ts -g editor` | P10.5 |
| [ ] | CK-UI-10 | Live lint panel and word-budget meter | S Screens (Storyboard) | `storyboard.spec.ts -g lint` | P10.5 |
| [ ] | CK-UI-11 | Reel cut tab with hook variants; YAML view; side-by-side AI draft | S Screens (Storyboard) | `storyboard.spec.ts -g reel` | P10.5 |
| [ ] | CK-UI-12 | Voice Lab: takes with A/B, accept/retake, lexicon preview, blind bake-off | S Screens (Voice Lab) | `voice.spec.ts` | P10.6 |
| [ ] | CK-UI-13 | Preview: 16:9/9:16 toggle, safe-zone + caption-band overlay, cue timeline | S Screens (Preview) | `voice.spec.ts -g preview` | P10.6 |
| [ ] | CK-UI-14 | Review player: frame stepping (←/→, J/K/L), frame counter | S Screens (Review) | `review.spec.ts -g stepping` | P10.7 |
| [ ] | CK-UI-15 | Comments pinned to frame and drawn region; resolve | S Screens (Review) | `review.spec.ts -g comments` | P10.7 |
| [ ] | CK-UI-16 | Compare with previous bundle (side by side / wipe); edit caption line ⇒ new bundle | S Screens (Review) | `review.spec.ts -g compare` | P10.7 |
| [ ] | CK-UI-17 | Approve buttons disabled for drafts and until played through | S Release bundles | `flow.spec.ts` | P10.7 |
| [ ] | CK-UI-18 | Queue: per-node live progress, log tail, cancel, retry, priority | S Screens (Queue) | `queue.spec.ts` | P10.8 |
| [ ] | CK-UI-19 | GPU panel: role, lease holder, VRAM, temperature, queue, training claim, bench results | S Screens (Queue); D GPU-FR-13 | `queue.spec.ts -g gpu` | P10.8 |
| [ ] | CK-UI-20 | Facts screen with owner approval | S Screens (Facts) | `settings.spec.ts -g facts` | P10.8 |
| [ ] | CK-UI-21 | Publish screen: bundles, checksums, downloads, copy description | S Screens (Publish) | `publish.spec.ts` | P10.8 |
| [ ] | CK-UI-22 | Settings: brand preview, providers, GPU roles (owner), users, storage cleanup with dry run | S Screens (Settings) | `settings.spec.ts` | P10.8 |
| [ ] | CK-UI-23 | Ideas and Review usable at phone width (portrait Reel review) | S Screens note | `visual.spec.ts -g mobile` | P10.9 |
| [ ] | CK-UI-24 | Loading, empty (Warli illustrations) and error states on every screen; saffron focus rings | S Quality bar | `visual.spec.ts -g states` | P10.9 |
| [ ] | CK-UI-25 | Screenshot tests pass in Parchment and Indigo themes | S Quality bar | `npx playwright test visual.spec.ts` | P10.9 |

## 22. Real providers (CK-PRV) — phase 11, owner go-ahead required

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-PRV-01 | Provider environments created as documented in `docs/providers.md`/`docs/gpu.md`; `doctor` shows them | S Environments | `sutramotion doctor` | P11.1 |
| [x] | CK-PRV-02 | Qwen3-TTS worker clones the reference voice; refuses without `consent.md` | S Voice reference | `pytest -m provider_qwen3tts` | P11.2 |
| [x] | CK-PRV-03 | Chatterbox worker for bake-off only (draft-only class) | S Providers | `pytest -m provider_chatterbox` | P11.3 |
| [x] | CK-PRV-04 | WhisperX aligns against the known script | S Word alignment | `pytest -m provider_whisperx` | P11.4 |
| [ ] | CK-PRV-05 | Rhubarb visemes smoothed and frame-snapped | S Viseme providers | `pytest -m provider_rhubarb` | P11.5 |
| [x] | CK-PRV-06 | LLM drafter: `json_schema` output, repair loop, never overwrites `storyboard.yaml` | S Script drafting | `pytest -m provider_llm` | P11.6 |
| [ ] | CK-PRV-07 | Vision critic reviews one frame per cue and only flags | S Quality gates | `pytest -m provider_critic` | P11.7 |
| [ ] | CK-PRV-08 | Blind bake-off with scores and real-time factors per provider and card | S Voice bake-off | **(M)** owner runs Voice Lab bake-off | P11.8 |

## 23. Milestone M1 — first production test (owner)

| Done | ID | Requirement | Spec | Verify by | Phase |
| --- | --- | --- | --- | --- | --- |
| [ ] | CK-M1-01 | Facts approved against the chosen checkpoint | S What you do after the agent finishes 1 | **(M)** `sutramotion check` shows no draft facts | M1 |
| [ ] | CK-M1-02 | Denylist filled | S same 2 | **(M)** privacy tests pass with the real denylist | M1 |
| [ ] | CK-M1-03 | GPU UUIDs configured; training launcher claims its cards | S same 3; D §6.2 | **(M)** `sutramotion gpu list` + claim during a training run | M1 |
| [ ] | CK-M1-04 | GPU verification steps 1–3 passed | D §14 | **(M)** `config/gpu_bench.json` | M1 |
| [ ] | CK-M1-05 | Voice chosen by bake-off; takes accepted | S Voice bake-off | **(M)** `takes.yaml` | M1 |
| [ ] | CK-M1-06 | Presenter rig and logo SVGs replaced and approved | S Modes and assets | **(M)** `sutramotion avatar check` | M1 |
| [ ] | CK-M1-07 | 30-second scene built as release in both formats, reviewed, approved and published | S First production milestone | **(M)** `output/publish/<date>/{youtube,reel}/SHA256SUMS` | M1 |

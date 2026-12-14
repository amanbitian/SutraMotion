# Remaining implementation and verification

This checklist continues from `d054e65`, the supplied independent review and the [real Mangalore footage run](fpv-workflow.md). The pinned [feature matrix](upstream-feature-matrix.json) has 252 primary records. It classifies 44 as native, 10 as adapted, 189 as missing, three as environment-blocked and six as not applicable. Native includes workflows that predate the AI Video Editor. The [implementation ledger](implementation-ledger.md) carries the checkpoint forward.

## Product work still open

| Area | Remaining engineering work |
| --- | --- |
| Director and final review | Live independent critic verification, model-directed edit correction, richer speech and sequence evidence, and model selection per job. The current critic uses a separately configured model. One bounded repair of verified dark gaps can return a new draft. |
| Timeline and render | General transition library and retimed transitions, animated crop/keyframe curves, continuous speed ramps, automatic reframing, LUT and grading presets, HDR tone mapping, waveform display, and individually cached scene and intermediate renders. Linear fades, piecewise constant speed, per-clip brightness, contrast and saturation, and optional editing proxies are available. |
| Silent footage and FPV | Reliable maneuver recognition on labeled flight footage, more robust visual repeat suppression, continuity-aware sequencing, motion-centered reframing, and advanced beat and phrase synchronization. Across-source checks, keep and reject ranges, and real DJI edit and export are available. |
| Flight telemetry and stabilization | Embedded DJI gyro decoding, binary Blackbox input, verification with real paired logs, automatic drift, isolated Gyroflow execution, lens and rolling-shutter handling, and animated flight paths. Optional optical stabilization and recorded-value overlays are available. |
| Speech and Shorts | Speaker and cursor tracking, sentence- and filler-aware cuts, supported language and confidence evidence, representative ASR tests, face-safe animated captions, hook graphics, screen recording layouts and batch variants. |
| Motion authoring | Safe local HTML and Remotion render adapters, edit-to-existing-scene handoff, original motion and Ghost-inspired presets, reusable 3D compositions, stable seekable motion, transparent intermediates, and reviewed generated-code execution. |
| Network intake | Authorized yt-dlp job with metadata/provenance, bounded playlist selection, resume and quotas, validated source URLs, and enforced egress rules for redirects and secondary requests. |
| Registry | Reviewed import/refresh, version comparison, quarantine, local install/uninstall controls, deeper permission and license audit, and a reproducible renderer bake-off. The registry currently searches reviewed metadata. |
| Delivery quality | Policy-aware acceptance for unintended bars, black ranges, silence and caption/face placement, a reviewed editorial rubric, and safe repairs beyond verified internal empty dark gaps. Output review now reports sampled evidence and can produce one verified gap repair draft. |
| Platform and hardening | End-to-end Ubuntu deployment tests, resource and OS sandboxing for optional third-party tools, scope-safe media bridges to generated outputs, detailed worker progress and large-footage performance measurement. |

## Upstream integrations still incomplete

- **HyperFrames** has a trusted local export path, a source-backed monitor and scoped object editing. Intra-layer property keyframes, editable Three.js scene graphs and broader effects remain open. **Remotion** still needs an installed, isolated renderer and runtime verification. [HyperFrames Phase 1](hyperframes.md) · [Phase 2 live preview](live-preview.md) · [Phase 3 object editing](object-editing.md)
- **FFmpeg Skill** needs complete typed CLI/MCP and tool parity. The native compiler includes validated edits, fades, piecewise retiming and basic SDR adjustments. Optical stabilization is a separate local job.
- **Whisper** needs live inference evidence in the editor and stronger downstream language, confidence, timing and caption workflows.
- **yt-dlp** needs the authorized network adapter and egress enforcement.
- **Claude Shorts** and **Ghost Editor** need their remaining speech-aware, tracking, preset and reference workflows.
- **Motion Skills**, **Awesome Claude Video Skills**, and **Three.js Skills** need reviewed component coverage, lifecycle workflow, and renderer compatibility evidence beyond the current catalog and the existing studio capabilities.
- **MotionClone** needs a reviewed code and weights license, provisioned runtime, a compatible backend, and an authorized smoke test.

## Implementation present, live verification open

| Capability | Evidence required |
| --- | --- |
| Qwen director and vision | [Phase 6](phase6-verification.md) compared rules and live Qwen on approved FPV footage and verified a scoped object correction and exported-frame review. Broader prompts, footage types, and checkpoints remain to be sampled. |
| AMD export | An authorized Linux host with calibrated AMD assignments. Exercise each lane, lease denial and CPU recovery. Windows AMF requires separate implementation and proof. |
| ASR | Compatible local faster-whisper and whisper.cpp checkpoints, approved speech footage, and reviewed timestamp and language output. |
| MLT and OTIO interoperability | The independent review reports success with its installed parser and MLT. The local Windows environment still needs those tools and a real Kdenlive exchange check. |
| FPV/long-form production | The supplied 4K DJI Mangalore originals passed ingest, edit, render, gap repair and optical stabilization. DJI O4/DVR recordings, original paired logs, and human labels remain necessary for camera-specific support and maneuver/sync measurements. |
| Browser | Repeat the second-pass controls in a browser attached to the editor test host. The in-app browser could not reach the isolated loopback server. JS functions and API/worker behavior are covered independently. |

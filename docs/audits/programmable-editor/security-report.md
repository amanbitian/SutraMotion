# Security report

## Tested in this audit

- Static review of HyperFrames runner, skill route/lifecycle, object contracts and project-owned asset references.
- HyperFrames runtime advertises non-root container, read-only staging, no egress/device access, CPU/RAM/PID/temp/output bounds and subprocess timeout; `runner.mjs` checks producer version and network interfaces. Effective Docker policy and malicious-input execution could not be tested because Docker engine access was denied.
- Skill import is described and implemented as validated manifest data with quarantine/review; this reduces arbitrary code execution risk.
- No destructive tests or production database/project writes were performed.

## Findings

| Severity | Finding | Evidence / impact | Recommendation |
|---|---|---|---|
| P1 | Effective renderer sandbox unverified | Docker API unavailable; cannot confirm effective network, mount, resource, cancellation or syscall policy | Add CI with real Linux Docker; attack fixtures for traversal, egress, process exhaustion and cancel cleanup |
| P1 | Cross-project/API auth assurance incomplete | Source uses shared auth/CSRF dependencies, but current independent adversarial endpoint probes were not run | Add authorization matrix for projects/assets/jobs/skills and CSRF tests in browser/API |
| P2 | Browser/media content boundary | Browser serves local uploaded media; hostile SVG/script and path references need end-to-end CSP/isolation tests | Restrict media MIME/types, disallow scriptable SVG or rasterize, enforce CSP and same-project asset checks |
| P2 | Memory scope and imported packages | Lifecycle and preference scopes exist; cross-owner/version confusion not live-probed here | Fuzz malformed manifests, digest mismatch, owner/project/channel preference retrieval and rollback |
| P2 | Subprocess/resource attack surface | FFmpeg/renderer accepts generated commands and media metadata; source review alone is insufficient | Bound input duration/streams/dimensions and test cancellation/timeout under adversarial media |

No confirmed exploitable vulnerability is asserted. No SSRF, CSRF, secret leak, or traversal attack claim is marked passed without a reproducible attack run. Full severity matrix remains open.

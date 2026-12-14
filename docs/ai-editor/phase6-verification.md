# Phase 6 real-footage verification

This pass uses the two previously approved private Mangalore DJI originals carried forward from the [FPV workflow](fpv-workflow.md). The test verifies both originals against the earlier SHA-256 records, makes two bounded SDR review excerpts, and uploads them to a fresh editor project. It keeps the footage and export in the workspace's ignored local cache.

## Presenter handover

The worker captures the running model, context window and original deployment selector from the gateway status before unloading the lane. After returning the lease it redeploys that selector in coding-agent mode. An older status response can use its running model name. The handover no longer needs a dashboard bootstrap lookup during cleanup. The tests cover the original call sequence, release after a failed job, and a catalog selector that differs from the running model's display name. [Dual GPU Studio status and deploy contract](https://github.com/amanbitian/AMD-RCOM-configuration-for-dual-GPU-for-LLM/blob/main/API_CONTRACT.md)

## Reproduce the private workflow

Use the [pinned HyperFrames image](hyperframes.md) and a local Dual GPU Studio endpoint serving the selected Qwen and an image-capable JSON-schema reviewer. For the verification deployment, a unique Qwen alias selected the installed checkpoint and its matching `--mmproj` file from an isolated gateway config. Disabling `no_mmproj` on its own did not load a projector for the local GGUF. The two editor roles used the same local model deployment and separate requests. Only run this with approved workspace media. The earlier evidence directory contains the IDs, SHA-256 values and private media for the source validation.

```powershell
$env:SUTRAMOTION_PHASE6_LIVE = '1'
$env:SUTRAMOTION_PHASE6_GATEWAY = 'http://127.0.0.1:18098/v1'
$env:SUTRAMOTION_PHASE6_QWEN = 'phase6-Qwen3.5-9B-vision'
$env:SUTRAMOTION_PHASE6_REVIEWER = 'phase6-Qwen3.5-9B-vision'
$env:SUTRAMOTION_PHASE6_APPROVED_EVIDENCE = 'F:/SutraMotion/cache/editor-fpv-evidence/mangalore-1080/evidence.json'
$env:SUTRAMOTION_PHASE6_EVIDENCE = 'F:/SutraMotion/cache/phase6-real-editing'
python -m pytest -q tests/test_phase6_live_editing.py
```

The test compares a rules draft to the local Qwen draft, accepts the model's source ordering into revision 1, and checks that the model's title correction previews without queuing a render or touching the footage layers. It commits that patch into revision 2, renders and fully decodes the final MP4, and sends decoded output frames to the standard local visual reviewer. The planned input IDs, model usage, live projections, export manifest, visual findings and media checksums are written to the private evidence directory. A review failure fails the opt-in test.

## Observed results

The approved-footage test passed in 51.5 seconds. Qwen honored the explicit source order and proposed one scoped `set_color` operation for the title. Preview kept the saved revision at 1 and left both footage layers unchanged. Revision 2 exported and fully decoded as a 6.200-second, 1920×1080, 30 fps MP4. Both sources were silent. The original SHA-256 values still matched after the workflow.

| Real local request | Prompt tokens | Output tokens | Gateway time |
| --- | ---: | ---: | ---: |
| Executable-skill plan | 304 | 166 | 3.47 s |
| Scoped title edit | 1,339 | 94 | 1.62 s |
| Exported-frame review | 420 | 113 | 3.39 s |

The visual reviewer analyzed decoded output frames at 0.533, 3.100 and 5.700 seconds. It flagged title contrast at 0.533 seconds and a possible vertical artifact at 5.700 seconds. The strongest right-side edge was also present at the equivalent timestamp in the original shot. The measured right-side column-edge correlation was 0.978. The reviewer did not return image coordinates, so the suspected artifact remains unconfirmed. Technical verification passed, and the review report retains both editorial observations.

The full regression suite passed in 279 seconds with 268 passed, 3 skipped and no failures. The skips were optional OTIO and MLT checks and the live-footage test, which ran separately with the isolated gateway. The full run enabled the installed HyperFrames, Three.js and Chromium providers and all 12 skill proof exports. The separate JavaScript suite passed all 13 browser and evaluator checks. The live-to-export comparison verified 13 frames and six audio edges.

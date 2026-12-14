# Phase 8 DJI title entrance

The [Phase 7 reviewer](phase7-dji-edit.md) flagged an abrupt title appearance. Phase 8 checked nineteen consecutive decoded opening frames, from 0 to 600 ms at 30 fps. The baseline title and its navy backing were already fully visible in frame zero. The baseline horizontal slide continued through 540 ms.

The revised edit groups the amber lettering and navy backing under one eased opacity track. Both become visible together and reach full opacity at 300 ms. The existing slide, title interval, type, colors, cuts and footage treatment are carried forward into revision 4 of the private project. An initial staged fade left the backing visible alone, a condition the local opening reviewer flagged in that candidate.

The [verification script](../../scripts/verify_dji_entrance.py) compares each revised opening frame with the preceding approved export and a title-free control from the same renderer. It estimates lettering and backing opacity from decoded pixels and measures the settled contrast at the original 533 ms review point. It also runs the existing local visual reviewer on the full export and on three ordered samples from the opening. All media and review receipts are kept in the private workspace cache.

## Results

| Time | Estimated backing opacity | Estimated lettering opacity |
| --- | ---: | ---: |
| 0 ms | 0% | 0% |
| 67 ms | 11% | 10% |
| 133 ms | 41% | 40% |
| 200 ms | 77% | 76% |
| 300 ms | 100% | 99% |
| 533 ms | 100% | 100% |

The revision 3 first frame already contained 1,390 amber core pixels within the title region. Revision 4 starts with both layers transparent and increases their estimated opacity together across the 19 decoded frames. The at-rest contrast at 533 ms measured **11.00:1**, compared with **11.02:1** in revision 3. The original 6.200-second, 1920×1080, 30 fps profile and both approved source checksums were verified. Sampled frames at the second cut and the previously flagged edge matched the revision 3 export pixel for pixel at the analysis resolution.

Local Qwen called the title faint at 67 ms and clear at 333 and 600 ms. Its opening report classified the faint frame as a possible fault. The per-frame measurements account for that frame as the 10% stage of the intentional fade. The full-clip report raised a general readability concern about overlay placement and described the placement as intentional. It returned no abrupt-entrance or right-edge finding.

The full suite finished with 268 passed, 3 skipped and no failures. The skips were optional OTIO and MLT checks and the earlier opt-in Phase 6 gateway harness. The Phase 8 private re-export and both live local reviews ran separately. All 13 Chromium and evaluator checks passed. The live-to-export parity check matched 13 frames and six audio edges.

# Phase 7 DJI title and edge verification

The Phase 7 edit advances a private copy of the approved [Phase 6 DJI project](phase6-verification.md) from revision 2 to revision 3. The title keeps its wording, serif font, amber color, timing and motion. A solid navy backing follows the same keyframes and sits between the footage and the title. The two cuts, shot order, footage adjustments, source files and timing stay unchanged.

The [verification script](../../scripts/verify_dji_title.py) requires the isolated Phase 6 SQLite database and its private asset directory. It makes a SQLite backup, verifies both source hashes and both ingested excerpts, and saves the revision using the existing editor store. Output is written to a new local cache directory. The script uses the normal HyperFrames export and editor review worker against an already available local Qwen vision deployment.

Run `python -m scripts.verify_dji_title --help` for the input paths and reviewer options. Use a new `--output` directory for each run.

## Edge attribution

The check aligns output 5.700 s to the active clip, then traces its timestamp through the ingested excerpt to the original DJI file. It compares the same column across the original, the excerpt, the Phase 6 export and the Phase 7 export. It also runs a uniform video input through the same HyperFrames composition, media path and footage adjustments for the flagged frame. The uniform control tests whether the renderer produces a right-side edge on its own.

The contrast comparison samples the title ink from both decoded exports. For the original background sample it uses a title-free renderer control at the same frame. For the corrected export it samples the actual navy backing. The numbers apply to the sampled footage frame and the specific title treatment.

## Results

| Check | Observed result |
| --- | --- |
| Title at 0.533 s | Median contrast rose from **2.96:1** against the picture to **11.02:1** against the navy backing. |
| Right-side edge at 5.700 s | The edge aligns at x = 925 in the 960-pixel analysis frames, including original DJI time **4.133 s**. The original and corrected edge profiles at that column had a row correlation of **0.970**. The same renderer produced zero measurable edge strength across the right-side region with a uniform input. The observed edge comes from the source. |
| Export | Revision 3 decoded fully at **1920×1080, 30 fps, 6.200 s**. Both approved original SHA-256 values matched before and after the workflow. |
| Local visual review | The installed Qwen vision model reviewed frames at 0.533, 3.100 and 5.700 s. It returned no title-legibility or right-edge finding. It flagged an apparent abrupt title appearance. The saved title and backing both start at frame zero and share the existing 0–540 ms motion, so the sampled finding does not establish a transition fault. |

The two export frames matched pixel for pixel at the second cut and at the flagged right-edge timestamp after decoding at the analysis resolution. Two sampled first-shot frames after the title ended differed by a mean of at most 1.12 on the 0–255 RGB scale.

The full regression suite finished with **268 passed, 3 skipped, and no failures**. The skips cover the optional OTIO and MLT checks and the opt-in Phase 6 gateway harness. Phase 7's real export and local review ran separately. All 13 browser and evaluator checks passed, and the live-to-export comparison matched 13 frames and six audio edges.

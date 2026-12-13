# DJI and FPV workflow

1. Import onboard videos and any DVR copies as separate local assets. The media inspector identifies recognized DJI data-track labels. Camera model and decoded gyro availability require separate evidence.
2. In Workflow, choose FPV freestyle, one to four sources, and an output duration budget. Enter one keep or reject range in source seconds per line, such as `2.4–5.8`, for the primary source. The API and CLI accept ranges for additional sources. The planner keeps explicit selections and looks for repeated sample signatures across sources. Motion and scenery labels are estimates.
3. Choose **Stabilize flight footage** when you want translation correction. The job creates a separate asset and preserves roll. Use the light setting for deliberate FPV motion. See [stabilization notes](fpv-stabilization.md) for supported formats and crop behavior.
4. Choose **Align flight telemetry** for paired GPX, explicit-unit CSV or Blackbox Viewer exports. Set an offset or two anchors, then choose recorded fields for the selected timeline clip. Save the overlay after checking its timing. Coordinates stay out of captions.
5. Render an export, choose **Review export**, and optionally request a gap repair draft. The rule requires decoded dark frames and an empty internal timeline gap. It protects authored media, markers and locked tracks. Watch the verified draft before applying it as a new revision.

For optical log alignment, choose a two-second to two-minute video window with distinct motion. The CLI can compare decoded optical motion with recorded gyro magnitude. An ambiguous result preserves the manual offset. Use two anchors for clock drift.

```text
sutramotion editor align-flight-log PROJECT ASSET flight.csv --optical-start-ms 0 --optical-end-ms 8000
sutramotion editor queue PROJECT stabilize REVISION --asset ASSET --strength light --crop-percent 4
sutramotion editor queue PROJECT review REVISION --source-job COMPLETED_RENDER --repair-gaps
sutramotion editor apply-review PROJECT REVIEW_JOB REVISION
```

Set `SUTRAMOTION_EDITOR_REVIEW_MODEL` to a configured local gateway model known to accept images and JSON schemas, then request `--vision` for independent output frame review. Findings are tied to decoded output timestamps. Tests used actual decoded images and simulated model replies. The deterministic policy governs automatic gap repair.

For DJI O4 gyro stabilization, DJI specifies turning off EIS and selecting Wide camera FOV. Gyro availability and supported profiles depend on the recording. [DJI O4 documentation](https://www.dji.com/o4-air-unit) · [Gyroflow DJI compatibility](https://github.com/gyroflow/docs.gyroflow.xyz/blob/main/getting-started/supported-cameras/dji.md)

## Real footage checkpoint

Two supplied Mangalore originals were ingested into an isolated database. FFprobe observed H.264 at 3840×2160 and 30000/1001 fps, video only, with DJI `meta` and `dbgi` data tracks. The clips ran for 5.572 and 51.852 seconds. The first pass assembled a 12-second CPU edit. A separate verification revision deliberately inserted an 800 ms gap. Review detected the gap in decoded output and verified a repaired draft that shortened the video from 12.8 to 12.0 seconds. Original hashes matched before and after. The review left the edited project revision unchanged.

The 1920×1080 follow-up selected two shots and discarded the short automatic fragment seen in the first run. Its deliberate-gap export measured 12.333 seconds and the repaired draft measured 11.533 seconds at 30 fps. During the concurrent Windows check, planning took 56.514 seconds, the baseline render took 39.297 seconds, and review plus repair took 27.644 seconds. These timings apply to the two selected clips and the observed test setup.

The 5.572-second source also produced a distinct 3840×2160 H.264 optical derivative using light correction and 4% crop. It passed full decode. The reported jitter improvement in the stabilization notes comes from a controlled synthetic fixture. Paired real flight-log alignment, embedded DJI gyro decoding and an O4-specific sample remain open.

Local media and manifests are under `cache/editor-fpv-evidence/`. The local script `scripts/verify_fpv_editor.py` repeats the isolated upload, plan, render and gap-repair comparison with authorized media. The Mangalore footage remains private to the workspace.

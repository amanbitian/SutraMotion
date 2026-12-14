# Editing and exporting

1. Open **AI Video Editor** from the studio and create a project. Import local sources and enter a source rights note if you have one. The shared worker inspects the files before they appear in the media bin.
2. Select media and add it to a track. Edit the in and out points, timeline start, gain, fit, crop and playback speed in the inspector. Add more video, audio or caption tracks as needed. Use the playhead, split action, track controls and markers to organize the edit. Saving creates a revision. History restores a copy of an earlier revision.
3. For silent or FPV footage, choose a project video and run a visual analysis or rules highlight plan. Apply a highlight proposal to a blank timeline, then edit it manually. Select an editable clip and request a model plan when you want the local gateway to propose trims for that scope.
4. If your recording has speech, use the transcript job with a configured local backend, then review actual cue timing before placing captions. Manual caption entry works without models. For a short, choose portrait or square in Settings and use Crop or Cover where needed.
5. Render a preview near the playhead, compare it to the source, and inspect the result. Queue the final MP4 or an editable interchange package. Download completed artifacts from **Jobs & exports**. Changing the timeline after queuing a job creates a new revision. Earlier job results remain associated with their original revision.

Use [Live composition](live-preview.md) for source-backed review, optional editing proxies, and revision-aware composition edits.

Use [Object-level editing](object-editing.md) to select and manipulate live layers or review a scoped natural-language draft before applying it.

Use [Motion](advanced-motion.md) to author keyframes, reviewed components, transitions, cue synchronization and optional audio automation.

### Ripple edits and multi-source highlights

Select a clip and choose **Ripple trim** or **Ripple delete** to close the removed time across the timeline. Clips crossing the removed range preserve the source media on either side. Later audio, overlays, captions and markers follow the cut. Locked tracks block edits that would change their contents. The regular trim still leaves other timeline timings in place.

The clip inspector also edits linear fade-in and fade-out lengths in output time. For piecewise speed changes, the typed `speed_segments` operation applies different constant speeds to adjoining source ranges. Its last boundary must match the clip’s original source out point. Inspect the resulting cut with a rendered preview.

Open **Color adjustments** on a video clip to set brightness, contrast and saturation. Save the clip and render a preview to inspect the grade. Use `0`, `1`, and `1` to reset the three controls. FFmpeg applies these SDR controls during rendering. Portable timelines preserve the values as SutraMotion metadata and report that external editors may require manual recreation.

In **Workflow**, select a primary video and up to three additional videos for a rules draft. Choose source order or score order. An optional imported audio asset makes a soundtrack bed and snaps eligible internal cut points to nearby measured onsets. The result reports the applied onsets, each selected asset ID and its source and output times. Enable **Use configured local vision** to rank the draft with decoded samples. The vision result reports which candidates were checked and whether any cuts changed.

For a model plan, choose the whole timeline or a single clip. A blank timeline can start from the selected video assets and measured highlights. The director can perform bounded edits on its draft, then present the result for review before you apply it as a new revision.

```text
sutramotion editor queue PROJECT plan REVISION --mode rules --asset FLIGHT_A --source FLIGHT_B --music SOUNDTRACK --vision
sutramotion editor queue PROJECT render REVISION --encoder vaapi --gpu-lane reel
```

The VAAPI option uses the assigned calibrated Linux lane. The completed export reports the actual encoder and any CPU fallback reason. See [setup](setup.md) for prerequisites.

Open a final job’s review ranges to see sampled dark or quiet intervals and timeline sections with no active video clip. The same timestamps and inspected windows are in the export manifest.

For keeps and rejects, optical stabilization, paired logs and the verified repair draft, see the [DJI and FPV workflow](fpv-workflow.md).

Use `sutramotion editor --help` for the same store and queue from the CLI. The following uses a local file and a project ID printed by `create`.

```text
sutramotion editor create "FPV selects"
sutramotion editor import PROJECT ./local-flight.mp4 --license-note "Own recording"
sutramotion editor show PROJECT
sutramotion editor queue PROJECT plan 0 --asset ASSET --style freestyle --target-ms 15000
sutramotion editor status PROJECT JOB
sutramotion editor edit PROJECT timeline.json 0 --label "Reviewed highlights"
sutramotion editor queue PROJECT preview 1 --start-ms 0 --end-ms 2000
sutramotion editor queue PROJECT render 1
sutramotion editor queue PROJECT interchange 1
```

Use `result.timeline` from the plan job as the `timeline.json` file, or start from the [example timeline](examples/timeline.json) and replace its source ID. An interrupted CLI upload can resume using `--resume UPLOAD_ID` with the same original. `status`, `cancel`, `retry` and `restore` accept the IDs displayed by the editor.

For OTIO, extract the package to a fresh directory, keep `media/` beside `timeline.otio`, and import through Kdenlive’s OTIO timeline command when available. Review the media inventory and effect portability notes in `sutramotion-manifest.json`. Use `sutramotion editor import-otio PROJECT timeline.otio media-map.json REVISION` to import back. The mapping JSON uses each relative OTIO media URL as a key and the corresponding existing local project asset ID as its value. Live Kdenlive import still needs verification on a host with Kdenlive installed.
## Executable editing skills

The [editing skill workflow](executable-skills.md) covers choosing and comparing skill versions, running or reviewing an editable draft, building an original reference-based skill, and approving scoped editorial preferences.

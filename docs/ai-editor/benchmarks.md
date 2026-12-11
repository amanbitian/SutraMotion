# CPU analysis benchmarks

Use the same source, trim budget and style for comparisons. Supply hand-marked interesting windows as JSON pairs of milliseconds, for example `[[800,2200],[5100,7000]]`. The CLI reports probe time, analysis time, sample density, selected windows and retained time against the union of human intervals. Overlap precision and recall are based on time and are meaningful only when labels are available.

```text
sutramotion editor benchmark local-flight.mp4 --style freestyle --target-ms 15000 --labels labels.json
```

For a reproducible synthetic source, use the media created by `test_cpu_silent_and_captioned_video_through_api` with a chosen pytest `--basetemp`. Run versions of the same comparison with NumPy and OpenCV, and use the job manifests to compare range-preview cache misses and hits. Compare model and telemetry results manually against the same source labels if a verified local model and logged data are available. The benchmark does not measure vision latency, user ratings or live AMD performance. It has no human-labeled flight footage or production runtime measurement on the target machine.

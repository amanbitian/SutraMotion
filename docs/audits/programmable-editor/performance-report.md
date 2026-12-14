# Performance report

No independent baseline-versus-current benchmark was completed in this audit, so no performance improvement or regression number is claimed.

Previously recorded, short fixture measurements in phase docs include preview open 570 ms, a background property change/paint 57 ms, 540-pixel proxy seek 19 ms, 29 decoded/0 dropped frames over about one second, and 12 short skill examples with median proof stage 10.1 s and worker time 13.1 s. These are authored in prior reports and not reproduced in this audit. They are not representative p50/p95 workload benchmarks.

The requested workloads (30-second explainer, 60-second motion-heavy, five-minute talking head, ten-minute FPV, multiple 4K) and CPU/GPU/VRAM/memory/disk telemetry were not measured. Docker inaccessibility prevents HyperFrames runtime measurement. No physical GPU or training process was queried.

Required benchmark plan: isolate fixed input fixtures and host; repeat each open/seek/edit/proxy/export workload at least 20 times after warm/cold cache separation; collect p50/p95, frame drops, CPU, GPU, VRAM, RSS, disk I/O, cache hit rate, queue wait and cancellation cleanup; compare against `3638d30` using identical settings.

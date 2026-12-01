# GPU operation

This workstation uses the Radeon AI PRO R9700 for the YouTube export encoder and the Radeon RX 9070 XT for the Reel export encoder. Each is selected by the ROCm UUID and PCI address recorded by calibration. The final H.264 encode uses AMD VA-API. The scene renderer, avatar and captions, audio, and the installed speech provider environments use the CPU.

For this workstation the two GPUs passed a pinned ROCm memory check, a short paired VA-API encode, and the SutraMotion export checks. The manifest includes `video_encoder` and `gpu_uuids`. Check `config/gpu.yaml` for roles and `data/gpu_calibration.json` for calibration. After a reboot, run `sutramotion gpu calibrate` to verify both cards again. Without valid calibration or an available GPU lease, exports use the CPU fallback.

Production formats are scheduled in sequence until the full steady-state benchmark is complete. Follow `Reference_doc/dual_gpu_connection.md` for benchmark conditions before turning on `concurrent_lanes_allowed`. That setting allows independent format jobs to overlap when they map to different calibrated cards.

Before starting training again, the external launcher should register a claim with `sutramotion gpu claim --for training --uuid GPU-… --pid <launcher-pid>`. It waits for the relevant leases to clear before returning. A launcher can release its claim with `sutramotion gpu release --for training --pid <launcher-pid>`. Existing training claim files from external launchers in the same private runtime directory continue to protect devices.

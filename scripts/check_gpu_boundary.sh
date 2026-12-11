#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

# Device discovery and device visibility settings belong to the GPU service.
if rg -n --glob '*.py' --glob '!sutramotion/gpu/**' \
  'rocm-smi|amd-smi|rocminfo|nvidia-smi|ROCR_VISIBLE|HIP_VISIBLE|CUDA_VISIBLE' sutramotion; then
  exit 1
fi
# Heavy frameworks may only be imported by isolated provider worker entry points.
# The presenter launchers execute these two legacy entry scripts in provider environments.
if rg -n --glob '*.py' --glob '!sutramotion/gpu/**' --glob '!sutramotion/providers/**/*_worker.py' \
  --glob '!sutramotion/providers/presenter/muse_entry.py' --glob '!sutramotion/providers/presenter/train_entry.py' \
  '(^|[[:space:]])(import[[:space:]]+torch|from[[:space:]]+torch)' sutramotion; then
  exit 1
fi

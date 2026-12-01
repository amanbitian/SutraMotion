#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

# Device discovery and device visibility settings belong to the GPU service.
if rg -n --glob '*.py' --glob '!sutramotion/gpu/**' \
  'rocm-smi|amd-smi|rocminfo|nvidia-smi|ROCR_VISIBLE|HIP_VISIBLE|CUDA_VISIBLE' sutramotion; then
  exit 1
fi
# Heavy frameworks may only be imported by isolated provider worker entry points.
if rg -n --glob '*.py' --glob '!sutramotion/gpu/**' --glob '!sutramotion/providers/**/*_worker.py' \
  '(^|[[:space:]])(import[[:space:]]+torch|from[[:space:]]+torch)' sutramotion; then
  exit 1
fi

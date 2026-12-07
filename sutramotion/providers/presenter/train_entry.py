"""Run the upstream trainer in single-device mode."""
import os
import runpy
import sys
from types import SimpleNamespace


if __name__ == "__main__":
    import torch
    import torch.distributed as distributed

    if os.environ.get("WORLD_SIZE") != "1" or torch.cuda.device_count() != 1:
        raise RuntimeError("Voice training requires exactly one visible AMD GPU")
    if not distributed.is_available():
        distributed.ReduceOp = SimpleNamespace(AVG=object())
        distributed.is_initialized = lambda: False
    script = sys.argv[1]
    sys.argv = sys.argv[1:]
    runpy.run_path(script, run_name="__main__")

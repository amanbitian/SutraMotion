"""VoxCPM2 worker, executed in the separately configured model environment."""
import json
import sys
from pathlib import Path


def main():
    import numpy as np
    import soundfile as sf
    import torch
    from voxcpm import VoxCPM

    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if torch.cuda.device_count() != 1:
        raise RuntimeError("VoxCPM2 requires exactly one visible AMD GPU")
    settings = spec["settings"]
    torch.manual_seed(int(settings.get("seed", 42)))
    args = {"load_denoiser": False, "optimize": False, "device": "cuda:0", "local_files_only": True}
    if spec.get("checkpoint"):
        from voxcpm.model.voxcpm2 import LoRAConfig
        adapter = Path(spec["checkpoint"])
        config = json.loads((adapter / "lora_config.json").read_text(encoding="utf-8"))
        args.update(lora_weights_path=str(adapter), lora_config=LoRAConfig(**config["lora_config"]))
    model = VoxCPM.from_pretrained(spec["model"], **args)
    generate = {"reference_wav_path": spec["reference"], "inference_timesteps": settings.get("steps", 10),
                "cfg_value": settings.get("guidance", 2.0)}
    direction = ""
    if settings.get("mode") == "continuation":
        generate.update(prompt_wav_path=spec["reference"], prompt_text=settings.get("transcript", ""))
    elif settings.get("delivery"):
        direction = "(" + settings["delivery"].replace("(", "").replace(")", "") + ")"
    audio = np.asarray(model.generate(text=direction + spec["text"], **generate))
    if not audio.size or not np.all(np.isfinite(audio)) or np.max(np.abs(audio)) < 0.0001:
        raise RuntimeError("VoxCPM2 returned invalid or silent audio")
    sf.write(spec["output"], np.clip(audio, -1, 1), model.tts_model.sample_rate, subtype="PCM_16")


if __name__ == "__main__":
    main()

# Cinematic Studio setup

Start SutraMotion’s web process and worker as usual. The built-in 3D playblast uses the same software renderer on Windows and Ubuntu. It needs FFmpeg and FFprobe with H.264 encoding. Each shot exports a 24 fps MP4 guide and an animated glTF scene with the actors, set geometry, and camera for further editing. [Blender glTF import and export](https://docs.blender.org/manual/en/latest/addons/import_export/scene_gltf2.html)

Choose **Edit shots** for a deterministic render. **Direct with Dual GPU Studio** sends a brief to the shared gateway and validates the returned shot plan before rendering. Set `SUTRAMOTION_CINEMATIC_DIRECTOR_MODEL` for a dedicated catalog model or use `SUTRAMOTION_LLM_MODEL`. You can set `SUTRAMOTION_DUAL_GPU_LANE` to a gateway lane key such as `9070xt` to reserve the R9700 for ComfyUI. The same environment variable names apply on Windows and Ubuntu. SutraMotion checks the gateway’s identity before sending prompts. It uses gateway health and attribution fields to avoid direct model-server requests. [Dual GPU Studio API contract](https://github.com/amanbitian/AMD-RCOM-configuration-for-dual-GPU-for-LLM/blob/main/API_CONTRACT.md)

## H3 refinement

Use the reference-to-video (Ref2VA) variant to condition on a playblast. For a 32 GB R9700, the pruned INT8 ConvRot diffusion weights and the matching INT8 text encoder are the starting point. The model, encoder, and VAEs load in stages, so actual peak VRAM depends on ComfyUI, offloading, frame count, and resolution. Start with the 4-second guide preset and standard ROCm PyTorch attention. Native Ubuntu is the baseline for AMD model validation. Check the Windows HIP runtime and PyTorch support independently before running the same model there. [ComfyUI’s H3 guide](https://docs.comfy.org/tutorials/video/minimax/minimax-h3) · [AMD ROCm attention guidance](https://rocm.blogs.amd.com/software-tools-optimization/comfyui-fa-backends/README.html)

Place the model files in the corresponding directories of your configured ComfyUI library.

| Directory | File |
| --- | --- |
| `diffusion_models` | `minimax_h3_ref2va_pruned_int8_convrot.safetensors` |
| `text_encoders` | `qwen3vl_32b_minimax_h3_int8_convrot.safetensors` |
| `vae` | `minimax_h3_video_vae_fp16.safetensors` |
| `vae` | `minimax_h3_audio_vae_fp32.safetensors` |

If the ComfyUI instance uses a separate model root, add the shared library with `--extra-model-paths-config`. This Windows example points to the shared folder on drive G.

```yaml
sutramotion:
  base_path: "G:/Comfyui models"
  diffusion_models: diffusion_models
  text_encoders: text_encoders
  vae: vae
```

Use the mounted path to the same library in the Ubuntu configuration. Run the ROCm ComfyUI environment with its standard PyTorch attention path before benchmarking optional kernels.

On the Windows R9700, PyTorch `2.12.0+rocm7.14.0` crashed in hipBLASLt during H3 reference conditioning. The `gfx1201` wheels for PyTorch `2.13.0+rocm10.2.0` completed the guided render in a separate ComfyUI 0.34.2 environment. The six-step test produced a validated four-second export at 768 × 432 with 24 fps video and AAC audio. ComfyUI ran in about 3 minutes 13 seconds with `--use-pytorch-cross-attention --disable-dynamic-vram --disable-async-offload --disable-pinned-memory --reserve-vram 1.0`. [AMD PyTorch installation](https://rocm.docs.amd.com/projects/ai-ecosystem/en/latest/frameworks/pytorch/install.html?rocm-ver=10.2.0)

Set `SUTRAMOTION_COMFYUI_URL` in both the web process and the worker to the ComfyUI loopback origin, such as `http://127.0.0.1:8188`. SutraMotion builds a native reference-to-video graph using the listed files, the shot orientation, and a frame count snapped to H3’s requirements. `SUTRAMOTION_H3_STEPS` controls the sampler budget, with 20 steps by default. Use 6 steps for a quick test.

To override the built-in graph, use a ComfyUI workflow in API format with a **Load Video** node connected to the reference input and a **Save Video** node connected to the output. Set `SUTRAMOTION_H3_WORKFLOW` to a local JSON file wrapping the exported graph. Replace the example IDs with the actual guide, text, and output node IDs, and replace the empty `prompt` object with the exported graph. Use `text_field` when your prompt node uses `prompt` or `value` instead of `text`.

```json
{
  "guide_node": "10",
  "text_node": "21",
  "output_node": "42",
  "prompt": {}
}
```

The studio uploads each generated guide, fills the selected text node, waits for the matching ComfyUI output, and assembles validated clips. A failed H3 job retains its valid guides so you can download or reuse them. Choose **H3 guided render** when these provider settings are present.

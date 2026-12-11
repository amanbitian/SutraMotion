# Programmable Motion

Open **Explainers → New explainer → Programmable Motion**. Choose a style from the gallery or let the renderer select one from the scene content. Paste a script or enter an idea and select the desired format. Classic and Three.js remain available in the same creation form.

From the CLI, run `sutramotion motion-styles` to list the style IDs. Use `sutramotion explainer "My title" --script narration.txt --motion-style paper_physics` to create a motion explainer.

Open a saved explainer and expand **Programmable Motion settings** to enable the engine, set the project style, override an individual scene, or queue a scene preview. Adjust the camera, transition, pace, complexity, intensity and physics there. Use **Draft motion plan** to ask the configured local model for a component and cue assignments. The compiler limits those plans to the storyboard's existing labels, chart data and cue IDs.

Set `SUTRAMOTION_MOTION_DIRECTOR_MODEL` to use a specific structured-output model for the motion director. The director uses the workspace model selection by default.

If a model returns a valid visual plan with an incomplete list of known cues, SutraMotion uses automatic narration timing for that plan. Unapproved labels, cue IDs and chart data still fail validation.

| Style | Visual treatment |
| --- | --- |
| CRT Terminal | Monospace text, terminal panels and scanlines |
| Pixel Science | Pixel textures, tiled components and optional sprite sheets |
| Paper Cut Physics | Layered card shapes with procedural motion or Rapier physics |
| Crayon Sketch | Hand-drawn contours and a paper-textured background |
| Isometric Simulation | Isometric grid, raised diagram panels and optional sprites |
| Micro World | Particles and orbital layouts for microscopic subjects |

## Runtime

Use the Node.js and Chromium installation already configured for the Three.js renderer. Set `SUTRAMOTION_CHROMIUM` to a specific browser binary if needed. For the optional Rapier solver, run `npm ci --ignore-scripts` in `sutramotion/motion_engine`. The solver steps at 60 Hz and saves transforms to the verified cache for reuse. Use `SUTRAMOTION_FFMPEG` and `SUTRAMOTION_FFPROBE` when the media tools are outside `PATH`.

CPU mode is the default. Browser automatic mode leaves graphics device choice to Chromium and can retry on CPU. The existing final encoder uses the studio GPU scheduler on configured hosts. Scene frame capture streams in small batches through an offline browser context with resource limits. Every scene records its style version, component version, seed and quality checks in the export manifest.

To require an independent visual review, configure `SUTRAMOTION_MOTION_VISION_MODEL` with a vision model served by the Dual GPU Studio gateway, then select **Require local vision review**. The reviewer checks opening, middle and closing images for readability, relevance, style and artifacts. A score below 85 or a failed criterion triggers one repair that simplifies effects and camera movement. A second failed review quarantines the build. The existing compiler, privacy and final-media checks still apply.

## Sprite sheets

Export a local PNG and Aseprite-compatible JSON without rotated or trimmed frames. Put the files in `projects/<id>/motion/assets/` with matching names such as `pulse.png`, `pulse.json`, and `pulse.license.txt`. Include the source license or a project-owned declaration in the notice. With a compatible scene style, enter `pulse` as the sprite asset ID and optionally select a narration cue. The renderer verifies the atlas bounds and frame timings, and records the asset hash in the scene report.

## Scheduled drafts

In **Explainers → Scheduled motion drafts**, save a channel profile with an audience, editorial direction, duration, format, style and up to eight reviewed topics. Start a schedule using a specific profile version. The worker processes one active job per schedule and stops after the backlog finishes or a job fails. It queues drafts for review. Stop a schedule from the same panel to prevent additional drafts.

Use **Ready ideas** to add candidates from the workspace Ideas board. Suggestions come from ready or shortlisted ideas. Saving the channel profile approves your selected backlog. Required and forbidden phrases apply to the generated narration. A draft that breaks a phrase rule is quarantined before rendering.

## Anime Creation

Set **Animation** in an Anime Creation channel profile. **Existing Anime** keeps the original pipeline. **Procedural Stories** animates the channel's local illustrated cast with dialogue-timed poses. **Pixel Stories** gives those scenes a low-resolution, stepped look. **Hybrid Anime** adds a deterministic camera and particles to the existing keyframe artwork and supports both illustrated and ComfyUI backgrounds. Builds keep Story Studio's versioned profiles, dialogue review and media validation. Cinematic Anime remains available through its existing workflow.

Motion settings are saved in `projects/<id>/motion/manifest.yaml`. Disable **Programmable Motion** to use the project's other renderer. Queue a fresh build after changing inputs. A queued motion build checks its pinned revision before rendering and before registering results. Scene caching is separate from Classic and Three.js. New project and runtime data are covered by `.gitignore`.

## Current scope

Topic suggestions use the local Ideas board. Public-source discovery and evidence gathering still require an editorial workflow. Browser auto mode uses Chromium's device selection. SutraMotion's AMD scheduler controls final encoding where configured. Procedural Stories animate portrait layers and speaker timing. Articulated character rigs and custom animation authoring are future additions.

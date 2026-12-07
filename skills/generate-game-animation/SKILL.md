---
name: generate-game-animation
description: Generate reviewable 2D character animations. Use Phosphene H3 full-frame sprites for illustrated character acting; use CPU cutout rigs for suitable mechanical or explicitly modular motion. Use for game character motion, loops and transitions.
metadata:
  short-description: Generate game character animations
---

# Generate game character animation

## Choose the backend before generating

For The Third Interface's approved flat-shaded cinematic illustration direction, use Phosphene H3 full-frame sprites as the primary backend, including locomotion and expressive idle/acting. Use CPU cutout rigs only where appropriate for mechanical or explicitly modular movements; do not route illustrated characters to rigid rigs merely because the art is simple. Read `~/AIStudio/tools/sprite-processor/ANIMATION_TRANSITIONS.md` for native registered keyframes, state graphs, cycle extraction and phase-aware transitions. Preserve previous pixel artwork and all immutable revisions. Use High when doing final-quality review, subject to live capability and memory; no generation is production-approved without playback review. For other projects choose the backend based on artwork and motion requirements. The CPU renderer remains available at `~/AIStudio/tools/rig-animation/render_rig_animation.py`.

## Video backend (complex acting and appropriate artwork)

Use the repository orchestrator at `tools/game-animation/generate_game_animation.py`. It prepares a reviewed starting image, builds a character-focused prompt, submits image-to-video only through the shared scheduler, then runs the existing sprite processor and QA framework. It never publishes into a game repository.

## Required inputs

Use a JSON animation specification validated by [`tools/game-animation/animation.schema.json`](../../tools/game-animation/animation.schema.json). The sample [`tools/game-animation/examples/smoke-test.json`](../../tools/game-animation/examples/smoke-test.json) is synthetic test art, not an approved character design.

The spec records the exact starting image or previous approved endpoint, character references, pose, orientation, action, fixed camera/view, palette, duration, loop intent, prop ownership, intended endpoint, preparation and output requirements. Paths are relative to the spec unless absolute. When chaining a state, `starting_image` and `previous_endpoint` must resolve to the same file. Do not redraw or approximate the previous endpoint.

When a new starting image is needed, create it with [`generate-game-art`](../generate-game-art/SKILL.md), which uses Phosphene FLUX 3 Klein through the local image API. Review and approve that image before animation generation. For a chained animation, use the exact previous approved endpoint as the start image; never send it through image generation or reference editing.

Accepted actions include idle, walking, running, seated typing, talking/gesturing, turning, sitting down, standing up, object interaction, one-time transition, and composite character/prop motion. Walking and running default to in-place. Camera movement is rejected; the source view, scale, and registration remain the sprite reference.

## Run

Inspect the prompt, image preparation, live tier, proposed scheduler command, and processing stages without rendering:

```sh
tools/sprite-processor/.venv/bin/python tools/game-animation/generate_game_animation.py \
  tools/game-animation/examples/smoke-test.json --dry-run
```

For a real job, remove `--dry-run` only when the start image and spec are ready for GPU generation:

```sh
tools/sprite-processor/.venv/bin/python tools/game-animation/generate_game_animation.py \
  path/to/approved-animation.json --output-root outputs/animations
```

The tool checks live Phosphene status and engine/mode/tier availability before staging, then checks again immediately before submission. It uses the installed Phosphene CLI through `gpu_job_scheduler.py`; the Phosphene client handles supported frame counts, job polling, timeout cancellation, and terminal-state confirmation. H3 keyframe mode uses `generation.engine: "h3"`, `generation.mode: "keyframe"`, an `end_image`, and live-advertised `h3_quality`/`h3_length`. The H3 availability and keyframe flags are independent of LTX tier flags. Do not infer a capability from the UI or a different engine's tier: require live status. Do not launch another GPU job if Phosphene is busy or cancellation is uncertain.

For LTX I2V, the prepared starting image preserves foreground pixels, applies only integer nearest-neighbor upscaling, and adds configured pure-green padding. H3 distinct start/end poses must be registered same-size RGBA sprite cells; the union is copied at native scale onto one shared live-preset green canvas without resizing either silhouette; the byte-identical original start and end files are retained. H3 cell dimensions and frame count come from live status rather than the LTX 32-pixel / `8n+1` rules. Extra character references are retained and their notes inform the prompt, but are not extra model image inputs.

Each run reserves a new `<character>/<animation>/<revision>` folder and refuses collisions. It keeps the original image, prepared image, references, source spec, generated video and Phosphene sidecar, processor exports, QA report, diagnostics, checksums, prompt, and generation manifest. QA status `FAIL` or `REVIEW_REQUIRED` exits nonzero and requires review. Never label deterministic metric output as proof of likeness or anatomical correctness. Preserve clipped limbs and props as reported blockers; do not synthesize missing content.

For autonomous bounded iteration, run `tools/game-animation/autonomous_animation_pipeline.py`. It adds Terra semantic review of timestamped video samples and processed sprite contact sheets, then creates a new immutable revision only when semantic `FAIL` checks include actionable corrections. Retry count is capped at three. `WARN`, `REVIEW_REQUIRED`, missing providers, deterministic blockers, and exhausted retries remain explicit outcomes. Use `--seed-report` to continue from a prior failed visual report. Technical QA and semantic review stay separate; neither is rewritten as production approval.

## Prompt and review constraints

Prompts state fixed camera and perspective, preserved anatomy, clothing, identity and scale, exact green background, prop ownership, start pose, intended motion and endpoint. Loop intent is a prompt request, not a guarantee; inspect loop diagnostics and playback. Transitions stay one-shot. Composite chair or prop motion is preserved when intentional rather than stabilized away.

Use the generated output as a review pack only. Supplying an H3 end frame conditions the render but does not guarantee exact output pixels; validate the actual last decoded frame and inspect the transition. Do not copy or publish assets into the game repository unless the user separately requests that action. For licensing, follow the existing [`generate-game-cinematic`](../generate-game-cinematic/SKILL.md) guidance for installed Phosphene and model terms.

## Chained endpoint continuity (pipeline 1.2)

For a chained animation, the game-animation orchestrator defaults to `output_requirements.continuity: {"auto_register": true, "lock_endpoint": true, "blend_frames": 6}`. The sprite processor accepts the same object at the top level of its config. It uses the actual decoded first frame after letterbox removal and chroma matte, fits one uniform scale/translation to the previous exact RGBA cell, and applies that transform to every frame. No per-frame resizing. With auto-registration, configured source scale/anchor are estimates rather than authoritative transforms.

The exact prior endpoint is exported as frame zero only if the registered raw start has silhouette IoU >= 0.90, overlapping RGB mean absolute error <= 25, and the endpoint already obeys the approved palette, binary alpha, and transparent RGB rules. Raw clipping prevents endpoint locking. The next six sampled frames receive a fading palette-quantized RGB residual on common foreground; their original motion alpha is unchanged. Compatible loop tails receive a mirrored ramp without inserting a duplicate endpoint. Incompatible tail motion is not corrected. This is an explicit deterministic post-process, not an anatomy repair or proof of seamless motion.

Retain the raw video, raw registered opening/closing PNGs, raw and exported per-frame hashes and `continuity_report.json`. QA continues to check exact handoff, clipping, loop seam, palette, timing and references, and requires visual review of the modified frames. Never mislabel a frontal portrait as a turnaround or relax the zero-pixel handoff requirement to pass a candidate. Direct standalone processing opts in through `continuity`; future chained orchestrator runs opt in by default and may explicitly disable either switch for diagnostics. Non-chained animation defaults remain unchanged.


## Mandatory Terra review for The Third Interface

For this project use the versioned art profile at `~/AIStudio/outputs/animation-inputs/flat-style-20261206/terra-art-profile-v001/profile.json`. It pins approved character turnaround images, the illustrated scene reference, reference-derived palette RGB values, motion direction and registered-pose rules. It is immutable: create a new version if the owner changes the art direction or palette. Do not silently revert to pixel-art criteria.

For a completed generation revision or corrected sprite revision, use the post-render review runner (no regeneration):

```sh
tools/sprite-processor/.venv/bin/python tools/vision-validator/review_animation_revision.py \
  path/to/completed/revision \
  --profile ~/AIStudio/outputs/animation-inputs/flat-style-20261206/terra-art-profile-v001/profile.json \
  --output path/to/new/semantic-review
```

Use `--pose` for seated pose candidate folders; a successful semantic report does not grant owner approval. Use `--prepare-only` to assemble the full request without any cloud inference. For the autonomous generator set `AISTUDIO_ART_PROFILE` to the profile path. Terra runs remotely through authenticated Codex CLI, separately from local technical QA. Send only explicitly scoped visual references and candidate evidence. Review each generated candidate and final corrected/extracted export; retain reports and hashes. If Terra fails or is unavailable, record REVIEW_REQUIRED; do not silently skip review or publish. No automatic regeneration for the current production batch. Continuous playback and Godot handoffs require human/in-engine review.

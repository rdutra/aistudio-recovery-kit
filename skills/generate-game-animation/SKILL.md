---
name: generate-game-animation
description: Generate deterministic, reviewable 2D character animation packs from structured specs using the existing Phosphene I2V client, GPU scheduler, sprite processor, and technical QA. Use for game-character motion, loops, transitions, and character/prop composites; not for cinematic scene generation.
metadata:
  short-description: Generate game character animations
---

# Generate game character animation

Use the repository orchestrator at `tools/game-animation/generate_game_animation.py`. It prepares a reviewed starting image, builds a character-focused prompt, submits image-to-video only through the shared scheduler, then runs the existing sprite processor and QA framework. It never publishes into a game repository.

## Required inputs

Use a JSON animation specification validated by [`tools/game-animation/animation.schema.json`](../../tools/game-animation/animation.schema.json). The sample [`tools/game-animation/examples/smoke-test.json`](../../tools/game-animation/examples/smoke-test.json) is synthetic test art, not an approved character design.

The spec records the exact starting image or previous approved endpoint, character references, pose, orientation, action, fixed camera/view, palette, duration, loop intent, prop ownership, intended endpoint, preparation and output requirements. Paths are relative to the spec unless absolute. When chaining a state, `starting_image` and `previous_endpoint` must resolve to the same file. Do not redraw or approximate the previous endpoint.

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

The tool checks live Phosphene status and I2V tier limits before staging, then checks again immediately before submission. It uses the installed Phosphene CLI through `gpu_job_scheduler.py`; the Phosphene client handles supported frame counts, job polling, timeout cancellation, and terminal-state confirmation. Do not launch another GPU job if Phosphene is busy or cancellation is uncertain.

The prepared I2V image preserves foreground pixels, applies only integer nearest-neighbor upscaling, and adds the configured pure-green padding. Dimensions must meet the live tier and the client's 32-pixel and `8n+1` rules. The installed Phosphene client accepts one I2V image; other character references are recorded and their textual notes inform the prompt, but are not extra model image inputs.

Each run reserves a new `<character>/<animation>/<revision>` folder and refuses collisions. It keeps the original image, prepared image, references, source spec, generated video and Phosphene sidecar, processor exports, QA report, diagnostics, checksums, prompt, and generation manifest. QA status `FAIL` or `REVIEW_REQUIRED` exits nonzero and requires review. Never label deterministic metric output as proof of likeness or anatomical correctness. Preserve clipped limbs and props as reported blockers; do not synthesize missing content.

## Prompt and review constraints

Prompts state fixed camera and perspective, preserved anatomy, clothing, identity and scale, exact green background, prop ownership, start pose, intended motion and endpoint. Loop intent is a prompt request, not a guarantee; inspect loop diagnostics and playback. Transitions stay one-shot. Composite chair or prop motion is preserved when intentional rather than stabilized away.

Use the generated output as a review pack only. Do not copy or publish assets into the game repository unless the user separately requests that action. For licensing, follow the existing [`generate-game-cinematic`](../generate-game-cinematic/SKILL.md) guidance for the installed Phosphene/LTX package and model terms.

---
name: generate-game-animation
description: Generate reviewable 2D character animations using authored continuous weighted CPU rigs or Phosphene H3/LTX video-to-sprite motion, according to project policy. Use for character loops, actions and transitions.
metadata:
  short-description: Generate game character animations
---

# Generate game character animation

Read `~/AIStudio/docs/character-animation-workflow.md` for the end-to-end procedure and the target project animation guide before authoring.

Run the studio tool commands from the primary checkout at `~/AIStudio` (not the current game repository or a dmux worktree). Use absolute paths for game inputs when switching directories.

## Coordinated studio workflow

For production work coordinated by AIStudio, prefer the supported submission
through Studio queue / Tools or the local API documented in
`~/AIStudio/web/API.md` (port 8420). Submit kind `animation` with the validated JSON `spec_path`, or use the
Animation editor to author, preflight and enqueue the spec. For registered
characters, prefer verified current library poses and exact pinned palette/
style revision. Inspect the library API before assuming a pose is canonical.
Do not silently activate a different revision or promote provisional art. Agents can use
the editor validate/submit API for its supported subset. Offline validation
is not a live capability check or a finalized motion family. The managed adapter runs registered sprite export and technical QC; a project adapter may impose additional gates. Authored CPU rigs are a separate direct queue submission type (`kind: rig`, `clip_path`) or can be submitted by **Animations → Create & edit → Render for review**; use the unified v1.1 weighted rig standard for articulated characters. The standalone autonomous semantic-correction pipeline is not a direct queue submission type.
Record the returned attempt ID, respect the existing queue order and pause
state, and inspect the final candidate in Review & Validation. A submission
is not a completed asset or an approval. Do not resume a paused queue or
approve/publish an asset without authorization.

The CLI workflow below is for deliberate standalone execution, including
features not exposed by the queue. It does not automatically create a managed
job. Before direct GPU generation, coordinate with the operator to pause the
queue, drain active attempts and verify provider/scheduler idle state. Do not
launch competing work or bypass locks. Read-only diagnostics remain available.

## Choose the backend before generating

For registered production projects, read the current Pipeline settings (GET /api/projects/{id}/pipeline-settings). When rigged_animation_enabled is true, author character motion using approved layered rigs and authored clips (the current Linda r005 project-specific rig workflow or the CPU rig renderer as appropriate). Do not submit LTX/H3 character motion or automatic video corrections as a workaround. Keep missing rigs/poses in the Rig authoring backlog until a reviewed candidate exists. Do not reuse historical rigs for a newer design revision. Static pose art, cinematics, CPU validation and existing approvals are separate.

For flat-shaded articulated characters, prefer continuous weighted rigs for repeatable locomotion, idle, dialogue and simple interaction. Consider Phosphene H3 keyframes or LTX for full-frame expressive acting or difficult perspective changes when project policy and live capabilities permit. Rigid cutouts are legacy for articulated limbs; rigid props and non-articulating parts are permitted. Select the backend based on the project's art direction and motion requirements. Read `~/AIStudio/tools/sprite-processor/ANIMATION_TRANSITIONS.md` for registered keyframes, state graphs, cycle extraction and phase-aware transitions. Preserve immutable revisions. Use High for final-quality review subject to live capability and memory; no generation is production-approved without playback review.

## Video backend (complex acting and appropriate artwork)

Use the repository orchestrator at `tools/game-animation/generate_game_animation.py`. It prepares a reviewed starting image, builds a character-focused prompt, submits image-to-video only through the shared scheduler, then runs the existing sprite processor and QA framework. The generator never publishes into a game repository. The separate Godot
publishing workflow requires explicit authorization and exact approved evidence.

## Required inputs

Use a JSON animation specification validated by [`tools/game-animation/animation.schema.json`](../../../tools/game-animation/animation.schema.json). The sample [`tools/game-animation/examples/smoke-test.json`](../../../tools/game-animation/examples/smoke-test.json) is synthetic test art, not an approved character design.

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


## Project-profile semantic review

Use the game's versioned art profile, supplied explicitly by the project. It pins approved character references, style, palette, motion and registered-pose requirements. Do not infer a project profile or silently substitute one.

For a completed generation revision or corrected sprite revision, run the post-render review (no regeneration):

```sh
tools/sprite-processor/.venv/bin/python tools/vision-validator/review_animation_revision.py \
  path/to/completed/revision \
  --profile /absolute/path/to/project/profile.json \
  --output path/to/new/semantic-review
```

Use `--pose` for pose candidate folders and `--prepare-only` to assemble the request without cloud inference. Set `AISTUDIO_ART_PROFILE` for autonomous generation when the project supplies a profile. Terra runs remotely through authenticated Codex CLI, separately from local technical QA. Send only scoped reference and candidate evidence. Retain reports and hashes. Unavailable or inconclusive review remains REVIEW_REQUIRED; never silently skip a required project review. Continuous playback and in-engine handoffs require human review. See the project's own production instructions for its approval policy.

## Mandatory articulated-character mesh standard

Use Linda as the visual benchmark. Author continuous weighted meshes across elbows, knees, wrists and ankles for articulated characters. Rigid cutout limb chains are legacy and must not be submitted as new animation work. Preserve historical revisions. Validate normalized weights, mesh folding, detached silhouette pixels, palette, contacts and playback before owner review. Rigid props and non-articulating layers remain permitted. Technical PASS is not visual approval.

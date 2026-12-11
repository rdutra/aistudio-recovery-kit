# Game character animation generator

For coordinated production, prefer **Animation editor** to build and validate a
new specification visually, or **Studio queue → Registered animation** with
an existing validated JSON specification. The independent worker uses this generator for direct submissions; project adapters can retain their own semantic and owner-review gates. See [Control Center](../../web/README.md) and [HTML instruction manual](../../docs/instruction-manual.html). CLI examples below are standalone and do not automatically enter the queue.

**Backend selection:** Prefer registered H3 keyframes for full-frame illustrated motion and the CPU-only [cutout rig renderer](../rig-animation/README.md) for suitable modular or mechanical animations. Choose based on the project art direction and motion requirements. Both produce review packs, not production approval.

This is a narrow orchestrator for 2D game-character image-to-video work. It reuses the existing Phosphene client, shared GPU scheduler, sprite processor and technical QA. It does not implement a video API, queue, scheduler, image generator, or game-publishing step.

## Install

Run `./scripts/setup-macos.sh` from the repository root. The generator runs with the sprite processor's virtual environment, which includes Pillow, NumPy and OpenCV. It uses the repository's installed FFmpeg/FFprobe and Phosphene client. No paid API or network service is used by this tool.

## Specification

Validate examples against [`animation.schema.json`](animation.schema.json). `examples/smoke-test.json` uses the clearly synthetic test image in `tests/fixtures/designated-smoke-character.png`; it is not character art or an approved production reference.

Required data includes a starting image, pose, orientation, one action, locked camera, fixed palette, duration, loop behavior, prop ownership, intended endpoint, preparation settings, and sprite output requirements. Relative input paths resolve from the specification file. A chained animation must point `starting_image` and `previous_endpoint` at the exact same approved endpoint.

For a new start image, use `.agents/skills/generate-game-art/SKILL.md`, which uses Phosphene's local FLUX 3 Klein image engine. Review the candidate and approve it before animation generation. Chained transitions reuse the exact previous endpoint and must never pass it through image generation or editing.

Input images must decode and have binary alpha. Transparent pixels are converted to exact green for the prepared I2V input; visible RGB values remain unchanged. Opaque images must already have exact green at all four corners. The only scaling operation is an explicitly configured integer nearest-neighbor upscale. Padding adds exact `#00FF00` and does not shrink or recenter the character. The prepared image itself must fit the live I2V tier and have dimensions divisible by 32; the tool will not silently resize it to satisfy model limits.

LTX I2V accepts a single starting image. Hailuo H3 keyframe mode accepts both `start_image` and `end_image`; select it with `generation.engine: "h3"`, `generation.mode: "keyframe"`, `end_image`, `h3_quality` and `h3_length`. The orchestrator checks live `/status.h3` capabilities and the selected preset's current `available` flag, then uses its exact dimensions and frame count. It refuses to submit when H3 keyframes or that tier are unavailable. The supplied first and last images are preserved byte-for-byte; H3 conditioning copies are prepared onto a shared green canvas with a documented foreground matte and anchor registration. This preparation is not an exact pixel-preserving endpoint guarantee: generated in-between and final video frames still require review. Other reference files are retained and checksummed; their notes may inform the prompt but are not sent as model images. The animation prompt fixes camera, perspective, scale, anatomy, clothing, background, motion and endpoint. Walking/running are in place unless `movement_mode` is explicitly `travel`.

## Use

Dry-run queries read-only live Phosphene status and prints the proposed prompt, tier summary, exact scheduled command and post-render stages. It creates no output directory and submits no job:

```sh
tools/sprite-processor/.venv/bin/python tools/game-animation/generate_game_animation.py \
  tools/game-animation/examples/smoke-test.json --dry-run
```

Real generation first verifies that Phosphene is reachable, idle and advertises the selected engine/mode/preset. It checks again before submission, then invokes the existing client through `gpu_job_scheduler.py`. The existing client enforces live H3 preset availability or LTX dimension/frame rules, timeout/cancellation behavior and confirmed terminal state. Scheduler command timeout is intentionally omitted so it cannot kill the client's cancellation-confirmation loop.

```sh
tools/sprite-processor/.venv/bin/python tools/game-animation/generate_game_animation.py \
  path/to/approved-animation.json --output-root outputs/animations
```

For a requested duration `d`, the existing client policy is reproduced as `max(9, round(d*24/8)*8+1)` frames at 24 fps. The actual duration is reported. Live tier capabilities, not upstream feature assumptions, gate each render. Unsupported dimensions, busy GPU state, invalid image geometry, or missing inputs fail before submission.

Each revision is immutable:

```text
outputs/animations/<character>/<animation>/<revision>/
  source/                  # original/prepared image, spec, references, client metadata
  sprites/<character>/<animation>/<revision>/  # PNG sheets, GIF, contact sheet, manifest
  generation-manifest.json # prompt, command, hashes, output paths, QA status
```

The sprite processor and QA run automatically after a valid video is returned. For paired uniform near-black letterbox bars, set `output_requirements.detect_letterbox` to `true`; the detected rectangle and the original MP4 are both preserved, and cropping is applied identically before matte processing and source-boundary QA. Set `anchor.source_image_px` plus `anchor.source_image_size_px` to map an anchor from the prepared start-image coordinates. Use `output_requirements.source_crop` for a manually reviewed active-picture rectangle instead. The tool preserves output even when QA fails, reports blockers and returns a nonzero exit status for `FAIL` or `REVIEW_REQUIRED`. It never automatically publishes into a game repository.

## Autonomous bounded iteration

Use `autonomous_animation_pipeline.py` to run generation, deterministic technical QA, Terra semantic evaluation, and bounded corrective generations. It reuses the existing generator, Phosphene client, shared scheduler, processor, and vision validator; every candidate gets a new immutable revision. The default provider is Terra through the installed Codex CLI. A prior failed report can seed the next attempt:

```sh
tools/sprite-processor/.venv/bin/python tools/game-animation/autonomous_animation_pipeline.py \
  path/to/animation.json --max-retries 2 \
  --seed-report outputs/vision-validation/previous/visual-validation-report.json
```

Only explicit semantic `FAIL` checks with corrective instructions trigger another generation. `WARN`, uncertainty, unavailable validation, or exhausted retries stop with candidate reports retained. A spec may set `generation.sprite_fallback` with a prepared sprite sheet, its passing deterministic QA report, frame-grid metadata, and owner status. When the generated candidates end in `review_required`, the pipeline validates the configured PNG dimensions and QA metadata, then stages the fallback as a separate immutable revision and returns `fallback_available`. It preserves failed generated candidates, does not rerun semantic review for an already owner-approved fallback, does not change its production-approval state, and never publishes into a game repository. Positive semantic results do not override deterministic blockers or establish production approval. Video evaluation uses timestamped still samples, not continuous playback. The retry count is capped at three. `auto_fit_scale` constrains one recorded global scale to the union crop and registered anchor when the requested scale would clip output cells; it never fits frames independently.

## Important limits

The model may change pose, face, clothing details, props, or timing despite prompt constraints. The sprite pipeline can report some technical defects but does not repair missing limbs, clipped objects, identity drift, or invalid handoffs. A loop prompt cannot guarantee a valid cycle. Inspect source and diagnostics manually before approving assets.

Exact handoffs use the previous approved PNG as the I2V start image; no generative redraw or approximation is made. The deterministic preparation stage preserves opaque source pixels, changes only transparent pixels to green, applies integer nearest-neighbor upscale, and adds configured green padding.

H3's live status may advertise capabilities that the LTX tier does not: each engine is gated independently. This implementation supports H3's start/end keyframe mode and LTX I2V; it does not assume that other H3 modes are usable. H3 Draft is a 24 fps model cell whose preset frame count may make the exact duration slightly longer than the nominal value. Review the installed Phosphene/model license before commercial use, as described in the cinematic skill.

## Tests

```sh
tools/sprite-processor/.venv/bin/python -m unittest discover -s tools/game-animation/tests -v
```

Tests mock both live status and the scheduled render process. They verify that the command uses the shared scheduler and that sprite processing/QA run after the mocked client returns. No test submits a GPU job.

## Chained endpoint continuity (pipeline 1.2)

For a chained animation, the game-animation orchestrator defaults to `output_requirements.continuity: {"auto_register": true, "lock_endpoint": true, "blend_frames": 6}`. The sprite processor accepts the same object at the top level of its config. It uses the actual decoded first frame after letterbox removal and chroma matte, fits one uniform scale/translation to the previous exact RGBA cell, and applies that transform to every frame. No per-frame resizing. With auto-registration, configured source scale/anchor are estimates rather than authoritative transforms.

The exact prior endpoint is exported as frame zero only if the registered raw start has silhouette IoU >= 0.90, overlapping RGB mean absolute error <= 25, and the endpoint already obeys the approved palette, binary alpha, and transparent RGB rules. Raw clipping prevents endpoint locking. The next six sampled frames receive a fading palette-quantized RGB residual on common foreground; their original motion alpha is unchanged. Compatible loop tails receive a mirrored ramp without inserting a duplicate endpoint. Incompatible tail motion is not corrected. This is an explicit deterministic post-process, not an anatomy repair or proof of seamless motion.

Retain the raw video, raw registered opening/closing PNGs, raw and exported per-frame hashes and `continuity_report.json`. QA continues to check exact handoff, clipping, loop seam, palette, timing and references, and requires visual review of the modified frames. Never mislabel a frontal portrait as a turnaround or relax the zero-pixel handoff requirement to pass a candidate. Direct standalone processing opts in through `continuity`; future chained orchestrator runs opt in by default and may explicitly disable either switch for diagnostics. Non-chained animation defaults remain unchanged.

### Silent animation exports
Every game-animation request explicitly asks for silence (no speech audio, music, sound effects, or ambience; visual speaking motion remains allowed) and passes `--video-only` to the shared Phosphene client. The client losslessly remuxes downloaded MP4s to the video stream only, validates with FFprobe, and records the audio policy in provenance. The current installed H3 video runner uses joint video/audio denoising; it does not expose a supported audio-compute disable switch. Silent export does not imply faster denoising or lower GPU memory use. Existing source revisions are preserved. Other Phosphene client uses, such as cinematic work, retain their default audio behavior unless explicitly opting in.

## Recover an existing video without generating again

LTX can deliver a letterboxed 9:16 raster when a 2:3 image is supplied.
The sprite processor now detects fixed paired black padding, verifies the
crop against every decoded frame, then resolves the prepared-canvas anchor.
It rejects ambiguous or changing geometry rather than stretching the character.

From the repository root, inspect a failed revision (read-only):
```sh
tools/sprite-processor/.venv/bin/python tools/game-animation/recover_animation.py /absolute/path/to/failed/revision
```

Add `--apply` to create a new sibling revision, preserving the original
video, hashes, references, failure record and specification. This runs only
sprite processing and technical QA. Repeating recovery of an already recovered
source returns its existing candidate instead of creating duplicates.

For a server render that completed after a client timeout, the
`recover_server_render.stage` API verifies the receipt, prompt, seed and
conditioning images before staging its video for ordinary CPU recovery.
The project queue adapter, if installed locally, also supports
`recover_animation.py --queue /path/to/run --apply`. Standalone recovery does
not depend on a project queue.

### Registered motion finalization (CPU only)

The controller routes registered source clips by action and playback intent:
idle and seated typing use a canonical-return loop (virtual terminal omitted);
walking/running use conservative gait-cycle start/loop/stop extraction;
speech gestures and object interactions use discrete canonical-to-canonical
one-shots, including actions originally requested as loops. Explicit one-shots
remain one-shots. No intermediate silhouette is invented. Raw endpoint
compatibility and adjacent-frame jump checks must pass before exact canonical
palette-mapped endpoints are locked. Derived atlases and playback previews are
stored separately, keyed by immutable source and canonical pose hashes.
Source approval does not transfer to edited playback; the review page requests
a fresh revision-bound decision. Rejected deterministic playback is held for
technical review, not automatically regenerated. Incompatible gait or pose
boundaries remain held. Prop tracks and in-game staging are separate gates.

The portable finalizer runs on an individual exported revision:

```sh
PY=tools/sprite-processor/.venv/bin/python
REV=/absolute/path/to/exported/revision
"$PY" tools/game-animation/finalize_registered_motion.py "$REV"
"$PY" tools/game-animation/finalize_registered_motion.py "$REV" --apply
"$PY" tools/game-animation/finalize_registered_motion.py /absolute/path/to/playback_candidate --verify
```

The default invocation plans without writing. Use `--spec` with the original
specification if preserved canonical pose copies are unavailable. Walking
recovery may produce only start and loop; a `gait_partial` manifest explicitly
requires a stop transition before integration. All outputs require playback
review. No GPU generation or publication occurs.

## Local project controllers

Game-specific orchestration, character imports, review pages and local
production runbooks are intentionally excluded from the recovery kit.
Existing working copies remain in place; a fresh clone contains only the
portable tools. Keep project controllers backed up with their project.
On a machine with a local controller installed, consult
`LOCAL_PROJECT_RUNBOOK.md` for its queue, review and CPU-only backlog commands.


### Visual authoring

AIStudio's Animation editor creates schema-compatible specifications with
scoped file selection, anchor diagram, palette inspection and offline
preflight. It stages and snapshots inputs via the unified queue. The editor
preflight helper does not contact Phosphene or render. The existing
generate_game_animation.py still performs live capability checks and technical
QC at dispatch. Advanced standalone specifications remain supported.

### Canonical character references

For registered projects the Character & Style Library can supply verified
current pose and palette snapshots to the visual editor. Its optional
character_library provenance is checked on queue admission and retained in
the immutable spec. Additional character references remain evidence/prompt
guidance, not extra model image inputs. Do not treat a provisional endpoint,
reference-derived palette or a selected style as independent animation
approval. Existing standalone JSON specs remain supported.

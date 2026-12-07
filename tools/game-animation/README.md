# Game character animation generator

**Backend selection:** This is the video backend. For simplified flat-shaded characters, use the CPU-only [cutout rig renderer](../rig-animation/README.md) for locomotion, idle, typing and simple gestures; use this backend for complex acting when appropriate. Do not use prompt-only video generation as the default for simplified walking. Both produce review packs, not production approval.

This is a narrow orchestrator for 2D game-character image-to-video work. It reuses the existing Phosphene client, shared GPU scheduler, sprite processor and technical QA. It does not implement a video API, queue, scheduler, image generator, or game-publishing step.

## Install

Run `./scripts/setup-macos.sh` from the repository root. The generator runs with the sprite processor's virtual environment, which includes Pillow, NumPy and OpenCV. It uses the repository's installed FFmpeg/FFprobe and Phosphene client. No paid API or network service is used by this tool.

## Specification

Validate examples against [`animation.schema.json`](animation.schema.json). `examples/smoke-test.json` uses the clearly synthetic test image in `tests/fixtures/designated-smoke-character.png`; it is not character art or an approved production reference.

Required data includes a starting image, pose, orientation, one action, locked camera, fixed palette, duration, loop behavior, prop ownership, intended endpoint, preparation settings, and sprite output requirements. Relative input paths resolve from the specification file. A chained animation must point `starting_image` and `previous_endpoint` at the exact same approved endpoint.

For a new start image, use `skills/generate-game-art/SKILL.md`, which uses Phosphene's local FLUX 3 Klein image engine. Review the candidate and approve it before animation generation. Chained transitions reuse the exact previous endpoint and must never pass it through image generation or editing.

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

Exact handoffs use the previous approved PNG as the I2V start image; no MFLUX redraw or approximation is made. The deterministic preparation stage preserves opaque source pixels, changes only transparent pixels to green, applies integer nearest-neighbor upscale, and adds configured green padding.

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

### P-001 unattended queue controls
Run from any directory:
- `~/AIStudio/tools/game-animation/pipeline status` — controller state, pending resume and active job.
- `~/AIStudio/tools/game-animation/pipeline pause` — finish active render/QA and stop at a safe boundary; no new generation. Does not freeze midway through denoising.
- `~/AIStudio/tools/game-animation/pipeline resume` — start from preserved manifest/status/revisions; if pausing, schedule a safe resume after exit.
- `~/AIStudio/tools/game-animation/pipeline reload` — finish active work, restart with current manifest and controller code. No duplicate controller. Pause cancels a scheduled resume.
A crash with stale RUNNING state is not automatically restarted; investigate the controller and GPU logs first. Candidate review statuses remain preserved; resume does not promote failed clips. This command controls the P-001 queue, not all independent AIStudio tools.

### Animated HTML review
`~/AIStudio/tools/game-animation/pipeline review` builds and opens the current P-001 animation review in the browser. The original walking-family CSS is reused verbatim. Each completed candidate has its actual exported GIF, frame count, atlas and contact sheet links; available QA and loop reports are linked. Validated split families use their original start/loop/stop GIFs and continuous sequence; unsplit exports are explicitly marked as such. Latest completed revision remains visible while a corrective render is running. Review-required and rejected clips are deliberately visible, labeled with controller status. Controller updates automatically rebuild the page atomically on render/export and QA boundaries; refresh the browser to see changes. HTML errors are logged and do not interrupt the GPU queue. No production approval is implied. Output: outputs/animation-inputs/flat-style-20261206/anthropos-production-20261206/animation-review.html.

### Local network animation review
The read-only server is available at http://192.168.86.31:8765/ on the current home LAN (192.168.86.0/24). It reads the latest atomic HTML export and serves only GIF, PNG, and JSON assets explicitly linked by that page. No directory browsing, write endpoints, or arbitrary file access. No authentication: use on trusted LAN only; do not forward the port to the internet. The server is independent of the generation controller and is not configured to launch at reboot. If the Mac LAN IP changes, restart with the new bind address and subnet. Launch from AIStudio:
```bash
tools/sprite-processor/.venv/bin/python tools/game-animation/serve_animation_review.py --bind 192.168.86.31 --network 192.168.86.0/24 --port 8765
```
The detached instance records PID and log under the unattended-v001 directory (review-server.pid and review-server.log).

### Owner-driven review and correction queue
The LAN review page now supports owner login with a locally generated 8-digit PIN (unattended-v001/review-pin.txt, mode 0600). After login, approve a candidate or reject with a concrete note; the server validates the exact artifact manifest hash, requires same-origin authenticated POST and CSRF protection, and writes a revision-bound feedback ledger atomically. Unauthenticated viewers can only inspect assets. Use on trusted LAN only (HTTP is not encrypted); do not forward the port. Session resets on server restart.
At every safe job boundary the unattended controller consumes new decisions once. Approvals bypass uncertain semantic gates for the reviewed clip but preserve technical failures, run loop/family or endpoint validation, and retain artifacts for integration review. Newly split families are separately reviewable. Rejections produce a new immutable candidate with the owner's note plus available Terra corrections, keeping canonical endpoints, camera and quality. At most two owner-directed retries per asset, one per distinct decision, within the existing global H3 budget. A later automatically generated revision already rejected by Terra can use older owner feedback as guidance without falsely labeling that revision owner-reviewed. Existing approved/rejected records are retained; stale reviews, unresolved family source specs, exhausted budget, and failed/incomplete correction exports are held for inspection rather than blindly retried. An idle completed controller resumes automatically upon feedback unless explicitly paused. Final Godot integration and publication are not automatic. 

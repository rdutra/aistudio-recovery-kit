# Game character animation generator

This is a narrow orchestrator for 2D game-character image-to-video work. It reuses the existing Phosphene client, shared GPU scheduler, sprite processor and technical QA. It does not implement a video API, queue, scheduler, image generator, or game-publishing step.

## Install

Run `./scripts/setup-macos.sh` from the repository root. The generator runs with the sprite processor's virtual environment, which includes Pillow, NumPy and OpenCV. It uses the repository's installed FFmpeg/FFprobe and Phosphene client. No paid API or network service is used by this tool.

## Specification

Validate examples against [`animation.schema.json`](animation.schema.json). `examples/smoke-test.json` uses the clearly synthetic test image in `tests/fixtures/designated-smoke-character.png`; it is not character art or an approved production reference.

Required data includes a starting image, pose, orientation, one action, locked camera, fixed palette, duration, loop behavior, prop ownership, intended endpoint, preparation settings, and sprite output requirements. Relative input paths resolve from the specification file. A chained animation must point `starting_image` and `previous_endpoint` at the exact same approved endpoint.

Input images must decode and have binary alpha. Transparent pixels are converted to exact green for the prepared I2V input; visible RGB values remain unchanged. Opaque images must already have exact green at all four corners. The only scaling operation is an explicitly configured integer nearest-neighbor upscale. Padding adds exact `#00FF00` and does not shrink or recenter the character. The prepared image itself must fit the live I2V tier and have dimensions divisible by 32; the tool will not silently resize it to satisfy model limits.

The Phosphene client accepts a single I2V image. Additional reference files are retained and checksummed; their notes may be added to the prompt, but the other images are not passed as model inputs. The animation prompt explicitly fixes camera, perspective, scale, anatomy, clothing, background, motion and endpoint. Walking/running are in place unless `movement_mode` is explicitly `travel`.

## Use

Dry-run queries read-only live Phosphene status and prints the proposed prompt, tier summary, exact scheduled command and post-render stages. It creates no output directory and submits no job:

```sh
tools/sprite-processor/.venv/bin/python tools/game-animation/generate_game_animation.py \
  tools/game-animation/examples/smoke-test.json --dry-run
```

Real generation first verifies that Phosphene is reachable, idle and advertises compatible I2V dimensions. It checks again before submission, then invokes the existing client through `gpu_job_scheduler.py`. The existing client enforces frame count, dimension rules, timeout/cancellation behavior and confirmed terminal state. Scheduler command timeout is intentionally omitted so it cannot kill the client's cancellation-confirmation loop.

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

The sprite processor and QA run automatically after a valid video is returned. The tool preserves output even when QA fails, reports blockers and returns a nonzero exit status for `FAIL` or `REVIEW_REQUIRED`. It never automatically publishes into a game repository.

## Important limits

The model may change pose, face, clothing details, props, or timing despite prompt constraints. The sprite pipeline can report some technical defects but does not repair missing limbs, clipped objects, identity drift, or invalid handoffs. A loop prompt cannot guarantee a valid cycle. Inspect source and diagnostics manually before approving assets.

Exact handoffs use the previous approved PNG as the I2V start image; no MFLUX redraw or approximation is made. The deterministic preparation stage preserves opaque source pixels, changes only transparent pixels to green, applies integer nearest-neighbor upscale, and adds configured green padding.

Only Phosphene I2V is used; the current client handles LTX rendering. No H3, keyframe, extend, audio, or other upstream options are guessed. Review installed Phosphene and LTX licensing before commercial use, as described in the cinematic skill.

## Tests

```sh
tools/sprite-processor/.venv/bin/python -m unittest discover -s tools/game-animation/tests -v
```

Tests mock both live status and the scheduled render process. They verify that the command uses the shared scheduler and that sprite processing/QA run after the mocked client returns. No test submits a GPU job.

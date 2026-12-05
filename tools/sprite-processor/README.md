# AI Studio Sprite Processor

Deterministic video-to-sprite processing for existing Phosphene or other video clips. The processor does not call generative services, change source footage, infer missing anatomy, or claim artistic approval. It creates immutable revision directories and stops on collisions.

The working production requirements are in [`../../docs/phosphene-sprite-pipeline-v0.1.md`](../../docs/phosphene-sprite-pipeline-v0.1.md). The old requested name `PHOSPHENE_SPRITE_PIPELINE.md` was not present; the versioned working specification was used.

## Install

Run `./scripts/setup-macos.sh` from the repository root, or install the local dependencies into a virtual environment:

```sh
python3 -m venv tools/sprite-processor/.venv
tools/sprite-processor/.venv/bin/pip install -r tools/sprite-processor/requirements.txt
```

FFmpeg and FFprobe must be on `PATH` (the repository macOS setup installs them with Homebrew). This CPU image-processing step does not acquire the GPU scheduler lock. Use the shared scheduler for Phosphene generation, which creates the source clip.

## CLI

```sh
tools/sprite-processor/.venv/bin/python tools/sprite-processor/sprite_processor.py \
  tools/sprite-processor/examples/typing-loop.json --output-root outputs/sprites
```

Config paths for `source_video`, palette and reference files are resolved relative to the JSON file. The output root defaults to `outputs/sprites`; a build is written to `<root>/<character>/<id>/<revision>/`. A pre-existing revision is an error. Copying a source video and config into the revision preserves provenance; SHA-256 hashes are recorded.

Validate configuration fields and check whether the source is present without writing an output:

```sh
python tools/sprite-processor/sprite_processor.py path/to/animation.json --dry-run
```

The full schema is [`config.schema.json`](config.schema.json); see [`examples/typing-loop.json`](examples/typing-loop.json) and `examples/shared_palette_128.json`. The palette example is a placeholder only. Supply the approved project palette and version for production. Anchor coordinates are `[x,y]` in output-cell pixels; `anchor.source_px` optionally identifies the corresponding source-video landmark. Without it the source union-crop ground baseline is used. A pelvis, seat or prop output anchor must specify `px`.

## Outputs

The processor probes timestamps with FFprobe, losslessly decodes PNG frames, chooses nearest PTS samples at target FPS while retaining source endpoints, derives a global union crop, applies one scale and translation for every sampled frame, removes connected green background, suppresses strong green spill, maps foreground to the literal fixed palette, and packs row-major cells. It produces RGBA and exact-green RGB sheets, first/last frames, a GIF, a labeled contact sheet, manifest, and QC JSON. Fully transparent RGBA pixels are zero RGB; transparent/unused chroma pixels are exact `(0,255,0)`.

The GIF is a review preview only. Its delay is rounded to GIF centiseconds. Runtime timing lives in the manifest and is not inferred from GIF timing.

## QC and limitations

`qc_report.json` distinguishes `PASS`, `WARN`, `FAIL`, and `REVIEW_REQUIRED` status. Missing configured references, source-boundary contact, and output clipping are blockers to production approval. A source object touching the video boundary may be clipped; padding cannot restore it. Human review remains required for anatomy, identity, face stability, clothing, motion, loop seams, pose handoffs, prop ownership and in-engine appearance. The processor does not currently detect camera zoom/drift, facial changes, anatomical deformities, intended loop phase, or exact continuity with a prior endpoint. The reported shared transform is fixed; it does not stabilize unwanted camera movement.

The matte uses green dominance and boundary-connected components. Green costume elements connected to a green screen can be removed; use a non-colliding background or an explicitly prepared mask when that occurs. Spill suppression is a conservative channel clamp, not color reconstruction. RGB Euclidean nearest-palette matching is deterministic but less perceptually faithful than a validated perceptual transform. It can flatten gradients or shift approved colors. The example palette is not the project's actual 128-swatch file; no such palette or prototype video was checked into this repository. Verify the palette path and review outputs on neutral and magenta backgrounds before integration.

Errors after a revision directory is reserved leave that directory in place for diagnosis; choose a new revision for a retry. Never delete or reuse a revision containing outputs you need to preserve.

## Tests

```sh
python3 -m unittest discover -s tools/sprite-processor/tests -v
```

Unit tests use synthetic green-screen images; the integration test encodes and processes a synthetic FFV1 video. No prototype videos were found in the repository, so no prototype integration test is included. Tests do not establish visual approval.

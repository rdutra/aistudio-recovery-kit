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

Run non-destructive technical QA on a completed revision:

```sh
tools/sprite-processor/.venv/bin/python tools/sprite-processor/sprite_processor.py \
  --qa outputs/sprites/example_character/typing_loop/r001
```

QA creates a new `qa-<UTC timestamp>/` folder inside the revision. `--qa-output PATH` selects a specific new directory; an existing directory is never overwritten. It includes `qa_report.json`, a contact sheet, anchor overlay, source contact samples, silhouette comparison, reference comparison, drift plot and loop seam image. Machine-readable overall and individual checks use `PASS`, `WARN`, `FAIL` and `REVIEW_REQUIRED`.

### QA configuration

QA reads the animation's `qa` object from the stored versioned config. Threshold overrides merge in this order: defaults, `qa.thresholds`, `qa.animation_types[animation_type].thresholds`, then `qa.characters[character].thresholds` (character-specific values win). Rectangles use `[x,y,width,height]`. `camera_roi` uses original video coordinates and must show stationary scene features. `character_scale_roi`, `anchor_roi`, and `stationary_prop_roi` use output cell coordinates and should isolate stable, meaningful regions. A camera or prop ROI that contains the acting character will measure intended movement as drift; QA reports measurements and never applies corrective transforms.

Starting thresholds follow the working spec and are deliberately provisional: anchor and stationary prop drift 2 px, camera translation 2 px, camera zoom 2%, source scale variation 2%, anatomy ratio comparison 5% (visual review only; no automatic anatomy recognizer), green spill over 20 channel levels on more than 0.2% of foreground pixels, palette histogram total variation 0.35, small component area 3 px, duplicate run 2 transitions, near-stationary hold 4 frames at 0.1% changed pixels, loop seam change 2.5× median adjacent change, loop endpoint silhouette IoU 0.6 as a weak diagnostic, and GIF timing tolerance 20 ms. Tune these against approved clips for each character and animation type. Pose changes, occlusion, palette shifts caused by motion and intended prop movement can all affect the measurements.

For state handoff comparison, configure `qa.handoff` with `previous_endpoint`, integer `offset_xy`, and optional `exclude_regions` rectangles for explicitly separated props. Comparison is exact RGBA over visible pixels after integer translation. No scale, interpolation, or inferred prop mask is allowed. The previous endpoint path can be absolute or relative to the asset revision. Set `allowed_different_pixels` only for a documented approved exception; production continuity normally requires zero.

## Outputs

The processor probes timestamps with FFprobe, losslessly decodes PNG frames, chooses nearest PTS samples at target FPS while retaining source endpoints, derives a global union crop, applies one scale and translation for every sampled frame, removes connected green background, suppresses strong green spill, maps foreground to the literal fixed palette, and packs row-major cells. It produces RGBA and exact-green RGB sheets, first/last frames, a GIF, a labeled contact sheet, manifest, and QC JSON. Fully transparent RGBA pixels are zero RGB; transparent/unused chroma pixels are exact `(0,255,0)`.

The GIF is a review preview only. Its delay is rounded to GIF centiseconds. Runtime timing lives in the manifest and is not inferred from GIF timing.

## QC and limitations

`qc_report.json` from processing provides its original export checks; the separate QA report adds deeper deterministic measurements. Source-boundary contact and output clipping require review because feet or props may be absent; padding cannot restore them. Human review remains required for anatomy, identity, face stability, clothing, motion, loop phase, pose handoffs, prop ownership and in-engine appearance. The validator cannot establish likeness, detect every missing limb, infer movement intent, or prove that a loop is artistically complete. Camera translation/zoom is measured only when a stationary `camera_roi` is supplied. Stationary anchor/prop measurements likewise require isolated ROIs. Metrics never stabilize or repair the animation.

The matte uses green dominance and boundary-connected components. Green costume elements connected to a green screen can be removed; use a non-colliding background or an explicitly prepared mask when that occurs. Spill suppression is a conservative channel clamp, not color reconstruction. RGB Euclidean nearest-palette matching is deterministic but less perceptually faithful than a validated perceptual transform. It can flatten gradients or shift approved colors. The example palette is not the project's actual 128-swatch file; no such palette or prototype video was checked into this repository. Verify the palette path and review outputs on neutral and magenta backgrounds before integration.

Errors after a revision directory is reserved leave that directory in place for diagnosis; choose a new revision for a retry. Never delete or reuse a revision containing outputs you need to preserve.

## Tests

```sh
tools/sprite-processor/.venv/bin/python -m unittest discover -s tools/sprite-processor/tests -v
```

Unit and regression tests use synthetic fixtures, including historical resizing wobble, green spill, palette corruption, boundary clipping, moving chair, incompatible handoff, and false-loop cases. The integration tests encode and process synthetic FFV1 videos through both export and QA. No real prototype videos were found in the repository, so no real-asset result is claimed. Tests do not establish visual approval.

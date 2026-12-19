---
name: generate-game-art
description: Generate original game artwork with Phosphene's local FLUX 3 Klein image engine. Use for concept art, character references, equipment, sprites, textures, UI art, and game backgrounds.
metadata:
  short-description: Generate game art with Phosphene FLUX 3
---

# Generate game art

Use Phosphene's local FLUX 3 Klein image engine for new game-art images. It runs on this Mac through Pinokio and Phosphene's supported image API. Keep generated source assets under a new, unique folder inside `~/AIStudio/outputs/images/<category>/`; do not import them into a game repository unless explicitly asked. Preserve generated images and never overwrite an existing asset.

## Coordinated studio workflow

For production work coordinated by AIStudio, prefer the supported submission
through Studio queue / Tools or the local API documented in
`~/AIStudio/web/API.md` (port 8420). Submit kind `image` with prompt, seed, aspect and optional reference.
Record the returned attempt ID, respect the existing queue order and pause
state, and inspect the final candidate in Review & Validation. A submission
is not a completed asset or an approval. Do not resume a paused queue or
approve/publish an asset without authorization.

The CLI workflow below is for deliberate standalone execution, including
features not exposed by the queue. It does not automatically create a managed
job. Before direct GPU generation, coordinate with the operator to pause the
queue, drain active attempts and verify provider/scheduler idle state. Do not
launch competing work or bypass locks. Read-only diagnostics remain available.

## Inspect the live engine

Check Phosphene with `GET /agents/info` or the `phosphene status` command, then inspect `GET /image/engine_status` for the selected FLUX 3 preset, cache state, and hardware fit. Do not assume settings from the last session. The current 24 GB Mac supports `flux3_distilled_q4`; Phosphene v5.2.13 reports Q4 at 9.5 GiB and Q8 at 11.5 GiB (both fit this Mac); Q8 is not necessarily cached and Q6 is still reported incompatible. Keep Q4 as the default and rely on live hardware fit and cache telemetry. The Q4 weights are cached here, while the isolated FLUX 3 worker installs on first use. Use a small canvas and at most one reference image on this Mac. The FLUX 3 validator requires dimensions divisible by 16 and at most 768×768 pixels’ worth of area below 32 GB RAM. For the supported small presets, use `1:1s` (512×512), `16:9s` (768×432), or `9:16s` (432×768).

## Generate through Phosphene

Use the repository's image client with the shared GPU scheduler. For example,
from the AIStudio root (create the prompt file first):

```sh
tools/phosphene-client/.venv/bin/python tools/gpu-job-scheduler/gpu_job_scheduler.py --wait-timeout 3600 -- \
  tools/phosphene-client/.venv/bin/python tools/phosphene-client/phosphene_image_client.py \
  --prompt-file /absolute/path/to/prompt.txt \
  --output outputs/images/characters/character-concept/r001/candidate.png \
  --preset flux3_distilled_q4 --aspect 9:16s --seed 41
```

For a registered project, add `--project-id ID` to apply its saved Studio art direction.
Prefer the managed queue for production jobs.

Add `--reference /absolute/path/to/reviewed.png` for reference-conditioned
art; omit it for text-to-image. Use a fresh output directory for every job.
Add `--dry-run` to inspect the request and live capability without submitting.
The client preserves the provider job receipt, verifies the engine, checks
reference use when requested, validates PNG dimensions and saves provenance.

If Phosphene returns a license-required error, ask the user to review and
accept the FLUX Kommunity License in Phosphene; never accept it on their behalf.
If the engine is unavailable, report the blocker; do not silently switch models.

## Art direction and validation

Translate the brief into a clear prompt that describes subject, view, silhouette, materials, palette, lighting, composition, and intended game use. Tailor the framing by workflow: readable single subject for icons, full-body with separated limbs and plain background for modeling references, coherent style and silhouette for sprite components, and edge-conscious composition for tileable textures.

FLUX 3 does not guarantee transparent backgrounds, clean sprite edges, exact character likeness, or seamless textures. If transparency is requested, verify the saved alpha channel; use deterministic approved background removal when needed. Do not call a texture seamless without comparing opposing edges and checking a tiled preview. Do not call sprites animation-ready without checking frame dimensions, transparency, and pivots. Do not call an image suitable for 3D reconstruction without checking that the requested pose and all required views/features are visible.

Preserve Phosphene's PNG and JSON sidecar. Record prompt, actual engine/checkpoint, dimensions, seed, reference image, generation time, and validation information with the asset. Confirm a non-empty PNG exists before reporting success. Report worker-install, license, or out-of-memory errors plainly. Do not change system memory limits. Avoid concurrent heavy generation with Devstral, ACE-Step, video generation, or other image models.

Review the FLUX Kommunity License and output terms before commercial shipping. The Phosphene application license does not determine the model license. Keep source art outside production game assets until explicit approval.

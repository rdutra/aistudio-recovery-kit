---
name: generate-game-art
description: Generate original game artwork with Phosphene's local FLUX 3 Klein image engine. Use for concept art, character references, equipment, sprites, textures, UI art, and game backgrounds.
metadata:
  short-description: Generate game art with Phosphene FLUX 3
---

# Generate game art

Use Phosphene's local FLUX 3 Klein image engine for new game-art images. It runs on this Mac through Pinokio and Phosphene's supported image API. Keep generated source assets under a new, unique folder inside `~/AIStudio/outputs/images/<category>/`; do not import them into a game repository unless explicitly asked. Preserve generated images and never overwrite an existing asset.

## Inspect the live engine

Check Phosphene with `GET /agents/info` or the `phosphene status` command, then inspect `GET /image/engine_status` for the selected FLUX 3 preset, cache state, and hardware fit. Do not assume settings from the last session. The current 24 GB Mac supports `flux3_distilled_q4`; Q6 and Q8 require a larger machine. The Q4 weights are cached here, while the isolated FLUX 3 worker installs on first use. Use a small canvas and at most one reference image on this Mac. The FLUX 3 validator requires dimensions divisible by 16 and at most 768×768 pixels’ worth of area below 32 GB RAM. For the supported small presets, use `1:1s` (512×512), `16:9s` (768×432), or `9:16s` (432×768).

## Generate through Phosphene

For text-to-image work, use Phosphene's installed CLI. Get its exact CLI path from `/agents/info`; on this Pinokio install it is `~/Pinokio/api/phosphene.git/agents/phosphene_cli.py`. Run the command through the shared GPU scheduler and write into a new output folder:

```sh
python3 ~/AIStudio/tools/gpu-job-scheduler/gpu_job_scheduler.py --wait-timeout 3600 -- \
  python3 ~/Pinokio/api/phosphene.git/agents/phosphene_cli.py image \
  "Full-body Norse warrior concept art, layered wool and weathered leather, bold silhouette, storm-lit fjord, original game art" \
  --engine flux3_distilled_q4 --aspect 9:16s --n 1 --seed 41 --wait \
  --out ~/AIStudio/outputs/images/characters/norse-warrior/r001
```

Phosphene's CLI queues through the local panel and applies its model, license, memory, and image-size checks. The scheduler holds AI Studio's shared GPU lock until the job finishes and files are fetched. Give every run a new output directory. For character editing with a reference image, use Phosphene's supported `POST /image/generate` JSON endpoint with `engine_override: "flux3_distilled_q4"`, `refs: ["/absolute/path/to/reference.png"]`, the selected small `aspect`, and a stable seed. Resolve the API URL from `/agents/info`, and send the JSON through the installed `agents/phosphene_client.py` request method with `json_body=payload`; run the synchronous request through the same shared scheduler. The endpoint returns candidate `png_path` values and writes Phosphene metadata sidecars. Copy the PNG and sidecar into a new AI Studio output folder without overwriting existing files. On a 24 GB Mac, provide at most one reference.

Reference-edit request body:

```json
{
  "prompt": "Preserve the reference character's face, hairstyle, outfit, proportions, and palette. Show a full-body neutral side-view pose on a plain background.",
  "n": 1,
  "aspect": "9:16s",
  "engine_override": "flux3_distilled_q4",
  "refs": ["/absolute/path/to/approved-character-reference.png"],
  "seed": 41
}
```

If Phosphene returns `451 licence_required`, ask the user to review and accept the FLUX Kommunity License in Phosphene. Do not accept it on the user's behalf.

If Phosphene is unavailable, do not silently switch models. The separate MFLUX client remains available for an explicitly chosen fallback: `~/AIStudio/tools/mflux-client/src/mflux_client.py`. It defaults to FLUX.2 Klein 4B and supports its own prompt, seed, dimensions, reference-image, and quantization options. Read `tools/mflux-client/README.md` before using that path and record the actual model in the output metadata.

## Art direction and validation

Translate the brief into a clear prompt that describes subject, view, silhouette, materials, palette, lighting, composition, and intended game use. Tailor the framing by workflow: readable single subject for icons, full-body with separated limbs and plain background for modeling references, coherent style and silhouette for sprite components, and edge-conscious composition for tileable textures.

FLUX 3 does not guarantee transparent backgrounds, clean sprite edges, exact character likeness, or seamless textures. If transparency is requested, verify the saved alpha channel; use deterministic approved background removal when needed. Do not call a texture seamless without comparing opposing edges and checking a tiled preview. Do not call sprites animation-ready without checking frame dimensions, transparency, and pivots. Do not call an image suitable for 3D reconstruction without checking that the requested pose and all required views/features are visible.

Preserve Phosphene's PNG and JSON sidecar. Record prompt, actual engine/checkpoint, dimensions, seed, reference image, generation time, and validation information with the asset. Confirm a non-empty PNG exists before reporting success. Report worker-install, license, or out-of-memory errors plainly. Do not change system memory limits. Avoid concurrent heavy generation with Devstral, ACE-Step, video generation, or other image models.

Review the FLUX Kommunity License and output terms before commercial shipping. The Phosphene application license does not determine the model license. Keep source art outside production Godot assets until explicit approval.

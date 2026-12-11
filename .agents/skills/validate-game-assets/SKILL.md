---
name: validate-game-assets
description: >
  Semantically review generated game character images, scenes, sampled video frames, sprite sheets,
  animation handoffs, and loops against approved references, art direction, and narrative requirements.
  Pair it with deterministic sprite technical QC. Use Terra through the authenticated Codex CLI by default.
---

# Validate Game Assets

Run the studio tool commands from the primary checkout at `~/AIStudio` (not the current game repository or a dmux worktree). Use absolute paths for game inputs when switching directories.

Use the reusable validator in `tools/vision-validator/` for semantic review. Read its README and the applicable asset-generation specification before composing a request. This evaluation supplements technical QC. It does not prove artistic correctness, repair artwork, or authorize publication.

## Integrated review workspace

Use AIStudio Review & Validation (`http://127.0.0.1:8420/#validation`)
for managed candidates and registered project evidence. Preserve native
revision-bound owner decisions; never create duplicate approval records.
Technical and semantic validation are separate from owner playback and
in-game acceptance. Ambient effects require evaluation in the composed
scene, not isolated texture approval. The retired port 8765 server is
not required. The integrated review is PIN-free on localhost. See
`~/AIStudio/web/README.md` and `~/AIStudio/web/API.md`.
Use the coverage registry to reconcile declared requirements and static
bindings; never record playtests from static evidence alone. Godot publication
is a separate explicit preview/apply action for eligible approved assets.

## Workflow

1. Gather approved character references, scene references, candidate source images, sprite sheets, and the relevant written character, camera, composition, prop, action, and narrative requirements.
2. Write a version 1.0 request using `tools/vision-validator/validation.schema.json`. Label references and candidates clearly. Include exact view direction, fixed-camera behavior, intended action, prop ownership, endpoint, and loop expectations where relevant.
3. Run `vision_validator.py --dry-run` and inspect its planned inputs and prompt. Do not label generated or synthetic placeholders as approved character references.
4. Run the semantic review. The default provider is `gpt-6.1-terra` through the installed, authenticated Codex CLI account. Keep within account usage limits. Local Ollama is available only if explicitly installed with a compatible vision model and is called through the shared GPU scheduler.
5. For video, review the ordered timestamp contact sheet, timestamps around each action transition, and samples on both sides of loop boundaries. State clearly that the model saw sampled stills when it did not inspect continuous playback.
6. Read every check's visible evidence, confidence, status, and recommendation. Keep uncertainty in identity, anatomy, motion, and artistic consistency at `REVIEW_REQUIRED`. A positive model report does not establish a likeness or production approval.
7. Run `tools/sprite-processor/quality_assurance.py` or its documented CLI independently for deterministic source, palette, alpha, frame, loop, handoff, and registration checks. Resolve both reports before approval.
8. If useful, request a bounded corrective prompt. Apply it in a separate generation step, save the new candidate as a new revision, and validate again. Never conflate generative edits with deterministic image processing.
9. Preserve the original reference and candidate files, configuration, hashes, sample frames, prompt, provider response, and report. Do not publish assets into a game repository without the project's approval process.

## Commands

```sh
tools/sprite-processor/.venv/bin/python tools/vision-validator/vision_validator.py \
  path/to/visual-validation.json \
  --output outputs/vision-validation/character-walk-r001

tools/sprite-processor/.venv/bin/python tools/vision-validator/vision_validator.py \
  path/to/visual-validation.json \
  --output outputs/vision-validation/character-walk-review \
  --dry-run
```

See `tools/vision-validator/README.md` for task types, video sampling, provider limitations, examples, and tests.

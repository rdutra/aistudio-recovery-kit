# Vision provider capability check

Checked on the AI Studio Apple Silicon machine on 2026-12-05.

| Capability | Observed result |
|---|---|
| Codex CLI | Version 0.174.0, authenticated with the existing ChatGPT account |
| Terra | `gpt-6.1-terra` present in the local Codex model catalog and successfully invoked with `codex exec --image` and strict JSON Schema output |
| Account usage | Uses existing signed-in account access and its supported limits. No API key or paid API dependency is configured. |
| Ollama | Executable and local service unavailable |
| MLX VLM | No `mlx-vlm` package or ready vision-language model found in the existing virtual environments |
| Cached Hugging Face models | Only `black-forest-labs/FLUX.2-klein-4B` was found in the inspected model cache. It is an image-generation model, not a visual evaluator. |
| Existing image/video tools | MFLUX and Phosphene are generation clients, not semantic visual evaluators |
| Hardware | Apple M5, 24 GB unified memory |

## Terra evaluation fixture

Input fixture files are `tests/fixtures/designated-smoke-character.png`, `tests/fixtures/designated-smoke-generated-video.mp4`, and `tests/fixtures/designated-smoke-generated-contact-sheet.png`. The latter two are actual outputs from the prior, short Phosphene smoke run of a synthetic test figure. The request is `examples/designated-smoke-video.json`.

Terra returned overall `FAIL`:

- `view_direction` and `camera_perspective` were `FAIL`, because samples showed a front-facing figure while the request called for a side view.
- `adult_anatomical_proportions`, `intended_action_and_motion`, `unwanted_camera_movement_or_morphing`, and `loop_playback_and_seam` were `REVIEW_REQUIRED`. The test figure is too simplified for a confident adult assessment, subtle motion was not discernible from samples, and stills do not establish playback continuity.
- Identity, face, clothing, and character/prop continuity checks returned `PASS` for the simple geometric figure.

This run demonstrates image attachments, structured output, check-level evidence, corrective prompt generation, and conservative review around temporal uncertainty. It is one small synthetic example. It does not establish broad visual accuracy. The generated report and provider response are preserved in the local ignored output tree at `outputs/vision-validation/designated-synthetic-smoke-terra/`.

No local model was benchmarked because no compatible local VLM was installed. The 24 GB memory measurement is machine capacity, not a recommendation that any particular VLM will fit or perform well. Local inference must be re-evaluated when a candidate model is installed, using approved character references and production-representative frames.

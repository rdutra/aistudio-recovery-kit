# AI Studio visual validation

This tool provides semantic visual review for generated game art. It evaluates supplied images and sampled video frames against references and structured art/narrative requirements. Its report is separate from the deterministic sprite processor and its technical QC. Run both. A semantic `PASS` never proves exact palette membership, valid alpha, frame dimensions, or pixel-perfect handoff.

## Providers investigated

On this Apple M5 machine with 24 GB unified memory, Codex CLI 0.174.0 is installed and authenticated with the existing ChatGPT account. Its live model catalog lists `gpt-6.1-terra`, and `codex exec` supports image attachments plus strict JSON Schema output. The validator defaults to Terra, uses `--ephemeral`, read-only sandboxing, and account authentication. It does not use an API key, call a private ChatGPT endpoint, or add paid API dependencies. Model usage remains subject to the signed-in account's supported limits.

Ollama is not installed, and no local Ollama service was available. The existing Python environments contain MLX for image/audio generation but have no `mlx-vlm` package or ready visual-language checkpoint. The inspected Hugging Face model cache contained FLUX.2 Klein 4B, an image-generation model. MFLUX and Phosphene are generation clients, not semantic vision evaluators. No other installed compatible visual-language provider was found.

The Ollama adapter is included for future local use. When an Ollama server and vision model are available, inference is called through its local `/api/chat` interface under `gpu-job-scheduler.py`, with `keep_alive: 0` so the request unloads the model afterwards. The common GPU lock serializes this validator with AI Studio jobs using the same scheduler. A model loaded externally or a job bypassing that scheduler is outside its control. No local-model benchmark was possible, so no local quality or memory estimate is claimed.

The bundled designated fixture set contains a synthetic geometric starting reference, a contact sheet from the real short Phosphene smoke render, and the actual smoke video. In the Terra evaluation, identity and facial/clothing continuity passed for this deliberately simple figure. Terra marked the requested side view as `FAIL` because the generated samples appeared front-facing, marked adult proportions and idle motion as `REVIEW_REQUIRED`, and required review of between-sample morphing and the loop seam. The overall result was `FAIL`. This is a single synthetic benchmark, not an accuracy claim. The model also treats matching a simple geometric test design as character identity, illustrating why results still need human review.

## Input and usage

Input specs follow [`validation.schema.json`](validation.schema.json). All paths resolve relative to the JSON file. Provide at least one approved reference, candidate assets, and a written specification with the character, narrative, composition, view, camera, action, prop ownership, and intended endpoint details that apply. Add `additional_checks` for project-specific review points.

```sh
tools/sprite-processor/.venv/bin/python tools/vision-validator/vision_validator.py \
  tools/vision-validator/examples/designated-smoke-video.json \
  --output outputs/vision-validation/designated-smoke-terra \
  --provider codex_cli --model gpt-6.1-terra
```

The output directory must be absent or empty. Files are preserved and not overwritten. The validator records SHA-256 hashes, an ordered video contact sheet, extracted timestamped frames, the provider response, CLI trace, and final `visual-validation-report.json`. To view the proposed inputs and prompt without writing files or invoking a model, add `--dry-run`.

The selected checks depend on `task_type`:

| Type | Focus |
|---|---|
| `starting_image` | Identity, adult proportions, face, hair/accessories, clothing, view, perspective, narrative |
| `scene_art` | Narrative, composition, perspective, props, art direction |
| `video` | Character continuity, action, camera/morphing, motion, loop seam |
| `sprite` | Character appearance, limbs, pixel-art style, palette/shading, narrative |
| `handoff` | Identity/prop continuity, orientation, view/camera, transition and loop |

For video, the tool uses FFprobe duration and FFmpeg timestamp seeks. It includes evenly spaced frames, any explicit timestamps, samples around configured action transitions, and samples around loop boundaries. The labelled contact sheet presents the selected samples in timestamp order. A few individual samples are also attached when the provider accepts them. The report lists every timestamp and explicitly says that still samples were used. It never claims the model inspected continuous playback. Increase `representative_count` or add transition/boundary windows when short actions might fall between regular samples.

Provider outcomes are normalized to `PASS`, `WARN`, `FAIL`, and `REVIEW_REQUIRED`. Missing checks, invalid provider statuses, and low-confidence positive results become `REVIEW_REQUIRED`. Loop playback cannot receive a semantic `PASS` from still samples. The report includes check-level evidence, confidence, issues, severity, recommended action, and corrective generation instructions. `--corrective-prompt --max-corrective-retries 2` asks for a prompt with a two-round ceiling. Increment `--correction-attempt` on each separately generated candidate. Prompt issuance stops at the configured limit. This tool creates instructions only. A separate generation step must apply them and produce a new candidate; every candidate gets a new immutable validation report.

## Technical QC and limitations

Run the deterministic checks separately on sprite revisions:

```sh
tools/sprite-processor/.venv/bin/python tools/sprite-processor/sprite_processor.py \
  --qa path/to/sprite/revision
```

Semantic models can miss identity drift, facial changes, malformed anatomy, small props, palette errors, or temporal defects. They can also infer details that are not visible. Confidence scores are model estimates. Human review remains required for uncertain identity, anatomy, action, and style, and for production approval. This report does not repair artwork, reconstruct missing content, or publish to a game project. Reference files and assets are sent to the selected provider: account-backed Codex may process them remotely under the account's policies and usage limits.

## Tests

```sh
tools/sprite-processor/.venv/bin/python -m unittest discover -s tools/vision-validator/tests -v
```

Mocked provider tests cover report normalization, conservative review outcomes, collision safety, dry-run, and ordered timestamp extraction from the real designated synthetic fixture video. The Terra benchmark was a manual account-backed evaluation and is recorded above.


## Illustrated project context

`project_context.py` verifies a versioned art profile and attaches relevant reference art, palette swatches and exact RGB values, style/motion/transition rules. `review_animation_revision.py` prepares or runs an independent Terra review of completed generations, corrected sprites or pose candidates. Use `--profile` and `--output`; `--prepare-only` performs no cloud inference. The autonomous generator accepts the explicit `AISTUDIO_ART_PROFILE` environment variable. Each report is advisory, not production approval. Existing legacy check identifiers containing pixel_art refer to the specified art direction, not a mandatory pixel-art aesthetic. The provider receives labeled ordered still evidence, not continuous playback.

### Noninteractive Codex invocation

Desktop Commander can provide a non-TTY stdin socket that remains open. Codex reads piped input to EOF even with a positional prompt. Always launch with subprocess.DEVNULL stdin; use read-only sandbox, explicit Medium effort, ignored user config and JSONL events. Keep provider diagnostics for failures. A Dec 6 process sample confirmed the old child blocked inside Stdin::read_to_end; no inference latency should be inferred from that timeout.

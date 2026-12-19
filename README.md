# AIStudio

Portable local AI game-development studio for Apple Silicon macOS. The
Control Center (Vue 3 / TypeScript, FastAPI, SQLite) coordinates generation,
review and monitoring through one persistent dispatch queue. It reuses the
installed generation clients and the shared GPU scheduler rather than replacing
them.

**Current release: v0.9.0.** Character & Style Library, visual animation authoring, engine-aware projects,
selectable skill families, a unified generation queue, PIN-free localhost review,
explicit Godot publishing and animation coverage reconciliation.

- [HTML instruction manual](docs/instruction-manual.html) — complete visual operator guide
- [Quickstart: install, restore and first job](QUICKSTART.md)
- [Control Center: operator guide](web/README.md)
- [Local API and adapter contract](web/API.md)
- [Backup, recovery and maintenance](web/OPERATIONS.md)
- [Registered animation pipeline](tools/game-animation/README.md)
- [Character animation: image generation to gameplay](docs/character-animation-workflow.md) — end-to-end rig and video production walkthrough

## Start here

From the primary checkout at `~/AIStudio`:

```sh
./install.sh                 # first-time installation of studio tools and web UI
./scripts/download-audio-models.sh  # install audio model weights as needed
./studio.sh start
./studio.sh open
```

Open [AIStudio](http://127.0.0.1:8420). For a fresh Mac, follow the
[Quickstart](QUICKSTART.md) for prerequisites, Codex sign-in and Pinokio /
Phosphene model installation. The full installer provisions the tool
environments, builds the web UI and registers all 39 versioned skills by default.
Use `./install.sh --engine generic` for the 24 non-Godot-family skills.
The installer does not install game-specific production adapters, download every model, or restore
private credentials. Keep the primary checkout at `~/AIStudio`.

### Daily workflow

1. Start Phosphene from Pinokio and confirm its status in **Overview**.
2. Register a game under **Projects**, choose its target engine, or use Shared studio.
3. Register character and style revisions in **Character & style library**.
   Reuse approved canonical poses, fixed palettes and registration profiles.
4. Submit images, video or existing JSON specifications in **Studio queue**,
   or use **Animation editor** to create and validate a motion visually.
   For audio, open **Tools**, start ACE-Step or enable AudioGen and enter
   a prompt and duration.
5. Inspect engine/type labels, reorder pending jobs, and resume the queue.
   A new database starts paused; subsequent restarts preserve queue state.
6. Inspect candidate playback, technical reports and available owner decisions
   in **Review & Validation**; no PIN is required on localhost. Ambient effects
   are evaluated in the composed scene, not by standalone layer approvals.
7. For Godot projects, preview and explicitly publish eligible approved
   assets. Other engines have publishing disabled. Mapped integrations update
   known gameplay bindings; unmapped exports remain standalone.
8. Reconcile declared requirements in **Animation coverage** to inspect
   missing assets, revision conflicts and static bindings. Record actual
   game playtests separately.

| Asset | Engine | Submission |
|---|---|---|
| Image / character pose | FLUX 3 Klein Q4 | Prompt, optional reference, seed, aspect |
| Video | LTX 2.5 / Hailuo H3 | T2V, I2V or start/end keyframes |
| Registered character animation | LTX / H3 | Video authoring or JSON spec; references, palette, anchor and technical QC |
| Rigged character animation | CPU weighted rig renderer | Authored clip JSON or Animations workspace; rendered atlas, technical QC and owner review |
| Music | ACE-Step 1.5 | Prompt and duration |
| Sound effect | AudioGen | Prompt and duration |
| Existing project production task | Adapter-declared engine / CPU | Import from a trusted local production adapter |

Registered production tasks share the global queue with direct submissions.
Project-specific revision and owner-review ledgers remain authoritative for
their assets. Existing provider jobs started outside the studio are monitored,
not silently adopted. No asset is automatically published.

### Update and service lifecycle

```sh
./studio.sh status
./studio.sh worker-status
./studio.sh logs
./studio.sh worker-logs
```

For a code/dependency update: pause the queue in the UI, let the active attempt
drain, request `./studio.sh worker-stop` and confirm it has stopped. Then:

```sh
./studio.sh stop
./install.sh --web-only
./studio.sh start
```

Resume the queue explicitly when ready. A UI-only restart does not stop the
worker or generation engines. Worker stop drains active work; use the queue
Cancel action for an explicit cancellation. ACE-Step start/stop and AudioGen
enable/disable are in Tools; Phosphene lifecycle remains with Pinokio.
The app is loopback-only, not a LAN service. Use `AISTUDIO_PORT` consistently
if changing its default port.

### Engine profiles and skill families

Project onboarding supports Generic (default), Godot, Unity, Unreal Engine,
Phaser, GameMaker, Ren'Py and Custom. The engine is editable project metadata:
it selects recommended skill families and gates explicit Godot publishing,
not the generation backend. Onboarding itself never installs an engine,
imports assets or modifies game files.

| Family | Skills | Scope |
|---|---:|---|
| `core` | 6 | AIStudio generation and validation |
| `game-development` | 17 | General techniques, sometimes with engine-specific examples |
| `godot` | 15 | Godot implementation and testing |
| `utilities` | 1 | Skill discovery |

The versioned `.agents/skill-packs.json` catalog defines the grouping and
recommendations. Godot recommends all families; other profiles recommend the
24 core/general/utility skills. Dedicated Unity, Unreal and other engine packs
are not yet bundled. The Skills UI groups and filters the catalog by project.
Canonical skill folders stay flat for agent discovery and stable symlinks.

### Skills-only installation

```sh
./install.sh --dry-run
./install.sh --skills-only
./install.sh --check
./install.sh --list-packs
./install.sh --skills-only --engine generic
./install.sh --skills-only --pack godot
./install.sh --check --engine generic
```

Identical existing skill copies are backed up and replaced by symlinks.
Divergent entries require explicit `--backup-conflicts` in skills-only mode.
Unrelated entries are untouched. Selection is additive: it never uninstalls other
registered families or enforces agent-level isolation. Repeat `--pack` to select
multiple families. See the [Quickstart](QUICKSTART.md).

## Standalone CLI workflows

The following commands are useful for diagnostics, unsupported queue features
and deliberate standalone work. They do **not** automatically create a
Control Center job or review record. Prefer queued submissions for production
work and agents. Before starting direct generation, pause the unified queue,
let any active attempt drain, verify the GPU scheduler and provider queues are
idle, and avoid launching unmanaged GPU work concurrently. Do not bypass or
delete scheduler locks.

### Inspect or start providers

```sh
# Start Phosphene from Pinokio, then inspect its capabilities:
curl -fsS http://127.0.0.1:8198/status
curl -fsS http://127.0.0.1:8198/image/engine_status
```

ACE-Step normally starts in Tools. For an intentionally external server,
run `./start_api_server_macos.sh` from `~/AIStudio/tools/ACE-Step-1.5`
and stop it in that terminal; the studio will not signal it. Do not start a
second instance. AudioGen runs on demand. The Control Center uses fixed local
provider endpoints 8198 and 8001; standalone clients have their own options.

### Image — FLUX 3 through Phosphene

```sh
PY=tools/phosphene-client/.venv/bin/python
OUT=outputs/images/concepts/example/r001
mkdir -p "$OUT"
printf '%s\n' 'Original game environment concept, readable shapes' > "$OUT/prompt.txt"
"$PY" tools/gpu-job-scheduler/gpu_job_scheduler.py --wait-timeout 3600 -- \
  "$PY" tools/phosphene-client/phosphene_image_client.py \
  --prompt-file "$OUT/prompt.txt" --output "$OUT/candidate.png" \
  --preset flux3_distilled_q4 --aspect 16:9s --seed 41
```

Add `--reference /absolute/path/to/reference.png` for image conditioning.
On a 24 GB Mac, use small Q4 presets (`1:1s`, `9:16s`, `16:9s`) and at
most one reference. Add `--dry-run` to inspect live capabilities without
rendering. The client writes a PNG, metadata and job receipt.
[Phosphene client documentation](tools/phosphene-client/README.md).

### Video — LTX through Phosphene

```sh
PY=tools/phosphene-client/.venv/bin/python
"$PY" tools/gpu-job-scheduler/gpu_job_scheduler.py --wait-timeout 3600 -- \
  "$PY" tools/phosphene-client/phosphene_client.py \
  --mode t2v --prompt "Slow cinematic establishing shot of a coastal town" \
  --duration 5 --width 512 --height 320 --quality balanced \
  --output-name coastal-town
```

For image-to-video, use `--mode i2v --image /absolute/path/to/art.png`.
For H3, use `--engine h3 --mode keyframe --start-image PATH --end-image PATH`
and live-supported quality and duration presets.

### Registered character animation — H3 or LTX

```sh
PY=tools/sprite-processor/.venv/bin/python
"$PY" tools/game-animation/generate_game_animation.py \
  tools/game-animation/examples/smoke-test.json --dry-run
"$PY" tools/game-animation/generate_game_animation.py \
  /absolute/path/to/animation.json --output-root outputs/animations
```

The specification defines the reviewed source art, canonical poses, camera,
palette, action, output cell and anchor. Choose H3 for distinct start/end
keyframes and LTX for single-image I2V. The generator schedules the render,
preserves its source and metadata, then exports registered sprites and runs
technical QA. See the [animation guide](tools/game-animation/README.md)
and [schema](tools/game-animation/animation.schema.json).

### Music and sound effects

```sh
tools/ace-step-client/.venv/bin/python tools/gpu-job-scheduler/gpu_job_scheduler.py --wait-timeout 3600 -- \
  tools/ace-step-client/.venv/bin/ace-step \
  --prompt "Atmospheric exploration music" --duration 30 --output-name exploration

tools/mlx-audiocraft/.venv/bin/python tools/mlx-audiocraft/sfx_client.py \
  --prompt "Heavy wooden door closing" --duration 3 --output-name door-close
```

The AudioGen Medium weights have non-commercial restrictions. ACE-Step and
Phosphene have their own model terms; the setup script grants no license.

## Process and validate existing animations

These operations do not generate new videos:

```sh
PY=tools/sprite-processor/.venv/bin/python
# Inspect an interrupted export, then recover it into a new immutable revision.
"$PY" tools/game-animation/recover_animation.py /absolute/path/to/failed/revision
"$PY" tools/game-animation/recover_animation.py /absolute/path/to/failed/revision --apply

# Plan and export playback candidates from a completed registered revision.
"$PY" tools/game-animation/finalize_registered_motion.py /absolute/path/to/exported/revision
"$PY" tools/game-animation/finalize_registered_motion.py /absolute/path/to/exported/revision --apply
"$PY" tools/game-animation/finalize_registered_motion.py /absolute/path/to/playback_candidate --verify
```

Finalization selects idle loops, gait families or one-shot transitions,
checks canonical boundaries and preserves source revisions. Partial gait
families require a separate stop transition. Derived clips need fresh
playback approval; technical success is not production approval.

For semantic review with the authenticated Codex CLI, use:

```sh
tools/sprite-processor/.venv/bin/python tools/vision-validator/vision_validator.py \
  /absolute/path/to/validation.json \
  --output outputs/vision-validation/review-r001 \
  --provider codex_cli --model gpt-6.1-terra
```

See [sprite processing](tools/sprite-processor/README.md),
[animation transitions](tools/sprite-processor/ANIMATION_TRANSITIONS.md),
[semantic validation](tools/vision-validator/README.md) and
[cutout rig animation](tools/rig-animation/README.md).

## Agent skills

All 39 portable skills have a single source of truth:
[`.agents/skills/`](.agents/skills/). The [family catalog](.agents/skill-packs.json) classifies six AIStudio production
skills, 17 general game-development skills, 15 Godot skills and the
`find-skills` utility.
The old `skills/` path is a compatibility symlink. The installer links
each complete skill folder into `~/.agents/skills` (or `AGENTS_SKILLS_DIR`).
Do not run third-party skill updaters on these managed symlinks; update the
versioned repository copy and provenance together. Pinokio's two generated
skills remain under Pinokio's ownership and are not vendored.

Third-party code and docs are pinned to their upstream commits, with license
and notice files in [third_party/](third_party/); see the
[skill lock](third_party/skills-lock.json). All skill files are available
offline after cloning the repo. The repository layout also supports
repo-local static configuration scanners without following global symlinks.

From AIStudio, run `dmux` or `codex`. Ask the agent to use
`$generate-game-art`, `$generate-game-animation`, `$generate-game-cinematic`,
`$generate-game-music`, `$generate-game-sfx` or `$validate-game-assets`.
Prefer the [queue API](web/API.md) for supported production requests.
The skills also describe the standalone tools, outputs and limits; direct CLI
work does not automatically appear in the managed queue.
Never publish without explicit authorization; use the revision-bound
Godot publishing workflow for eligible managed assets.

## Tests and pre-commit checks

```sh
python3 -m unittest discover -s scripts -p test_install_skills.py
web/backend/.venv/bin/python -m unittest discover -s web/backend -v
(cd web/frontend && npm run build)
PY=tools/sprite-processor/.venv/bin/python
"$PY" -m unittest discover -s tools/game-animation/tests
"$PY" -m unittest discover -s tools/sprite-processor/tests
"$PY" -m unittest discover -s tools/rig-animation/tests
"$PY" -m unittest discover -s tools/vision-validator/tests
"$PY" -m unittest discover -s tools/gpu-job-scheduler/tests
(cd tools/phosphene-client && .venv/bin/python -m unittest discover -s tests)
(cd tools/mlx-audiocraft && .venv/bin/python -m unittest discover -s tests)
(cd tools/ace-step-client && .venv/bin/python -m unittest discover -s tests)
git diff --check
git status --short
```

The portable unit tests use synthetic or mocked inputs and do not submit
GPU jobs. Local controllers may add project-specific integration tests.

## Keep project data separate

The portable repository contains clients, skills, setup scripts, schemas, web
application, reusable adapter contracts and synthetic test fixtures. The ignored
`.studio/` directory contains SQLite state, immutable direct-job inputs, local
adapter scripts and configuration, character/style revision records, Godot publishing mappings/receipts/backups,
service logs and runtime process files.
`outputs/` contains generated media and project production state, including
immutable library copies under `outputs/character-library/`. Local project
controllers, runbooks and review ledgers are not installed by a new clone.

Keep those local assets and their game repository backed up together. See
[operations and recovery](web/OPERATIONS.md) for the backup and restore boundary.
Never commit credentials, legacy PIN files, model caches, generated assets, personal paths
or local production state. Third-party skills remain pinned with their license
and provenance records. No historical approval or generated asset is restored
merely by cloning this repository.

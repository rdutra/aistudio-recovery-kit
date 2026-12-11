# AIStudio recovery kit

Portable local AI game-development tools for Apple Silicon macOS. Git contains
the reusable clients, generation skills, setup scripts, schemas, synthetic
test fixtures and technical validation tools. Generated media, model weights,
credentials, local production queues and game-specific scripts are not tracked.

## 1. Install or restore

Install Xcode Command Line Tools and Homebrew, then:

```sh
cd ~/AIStudio
./install.sh
./scripts/download-audio-models.sh
codex
```

Open Pinokio, finish first-run setup, install Phosphene from Discover, and
start it. Install the FLUX 3 image preset and the desired LTX/H3 video
presets in Phosphene after checking their license, cache and hardware
requirements. The installer provisions Python environments, FFmpeg, dmux,
the ACE-Step server/client, AudioGen and the Phosphene clients, then registers
all repository skills. Use the stable checkout path `~/AIStudio` because
the studio clients and shared scheduler use it.

For skills only (no package installation or GPU/model downloads):

```sh
./install.sh --dry-run
./install.sh --skills-only
./install.sh --check
```

Existing identical skill directories are backed up and replaced by symlinks;
divergent entries are never replaced without explicit
`./install.sh --skills-only --backup-conflicts`. Backups are kept in the
gitignored `backups/skills-*/` directory. Unrelated entries are untouched.
See [QUICKSTART.md](QUICKSTART.md) for the full factory-reset procedure.

## Control Center (web interface)

The local Vue + FastAPI application provides live engine and resource monitoring,
registered project directories, searchable media previews, adjacent manifest/QC
summaries, and inspection of versioned agent skills. The project registry uses
SQLite under the ignored `.studio/` directory. The studio queue supports typed generation submissions, reordering, cancellation,
immutable retries and human review of completed candidates. Registered production controllers can migrate pending tasks into the same
persistent dispatch queue using a trusted single-task adapter. The Tools page
starts/stops studio-owned ACE-Step, enables/disables on-demand AudioGen and
submits audio prompts to the shared queue. Unowned engine jobs remain monitoring-only.

The full installer builds the UI. To add/update just the web application:

```sh
./install.sh --web-only
./studio.sh start
./studio.sh open
./studio.sh status
./studio.sh logs
./studio.sh stop
```

Default URL: http://127.0.0.1:8420. The server binds only to loopback; LAN access
is not supported. Stop the web server before rebuilding it, then restart.
Stopping the web server does not stop the independent studio worker or generation
services. Use `./studio.sh worker-status` or `./studio.sh worker-stop` (drains active
work safely). The queue initially starts paused; enable it from Studio queue. See
[web/README.md](web/README.md) for the API, tests and architecture boundaries.

## 2. Start and inspect the services

```sh
# Start Phosphene using Pinokio's Start button, then inspect local capabilities:
curl -fsS http://127.0.0.1:8198/status
curl -fsS http://127.0.0.1:8198/image/engine_status

# Start ACE-Step in a separate terminal:
cd ~/AIStudio/tools/ACE-Step-1.5
./start_api_server_macos.sh
```

Phosphene defaults to port 8198 (`PHOSPHENE_URL` overrides it).
ACE-Step defaults to port 8001. AudioGen runs on demand.
Always serialize managed GPU work through the shared scheduler, and check
the status of jobs launched outside it. Never remove the GPU lock to bypass
a running job.

## 3. Generate game assets

Run the following from the AIStudio root. Use a new output directory or
revision for each candidate; inspect the actual model license before
commercial distribution.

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
tools/ace-step-client/.venv/bin/ace-step \
  --prompt "Atmospheric exploration music" --duration 30 --output-name exploration

tools/mlx-audiocraft/.venv/bin/python tools/mlx-audiocraft/sfx_client.py \
  --prompt "Heavy wooden door closing" --duration 3 --output-name door-close
```

The AudioGen Medium weights have non-commercial restrictions. ACE-Step and
Phosphene have their own model terms; the setup script grants no license.

## 4. Process and validate existing animations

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

## 5. Agent skills

All 39 portable skills have a single source of truth:
[`.agents/skills/`](.agents/skills/). This includes six AIStudio production
skills, 32 Godot/game-development skills and the `find-skills` utility.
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
The skills describe the matching tool, workflow, outputs and limits.
They never publish assets directly into a game repository.

## 6. Tests and pre-commit checks

```sh
python3 -m unittest discover -s scripts -p test_install_skills.py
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

## 7. Keep project data separate

`outputs/`, virtual environments, backups and local production orchestration
are ignored. Keep game-specific specs, queues, character references,
generated sprites and review state in the project or its own backups, not
this kit. Existing local production controllers remain usable on this
machine; a new clone does not install them. Their separate
`tools/game-animation/LOCAL_PROJECT_RUNBOOK.md`, when present, documents
their operational commands. Back up the ignored project files and outputs
before a factory reset.

Never commit model caches, authentication state, local secrets, generated
media or personal machine configuration. Synthetic test fixtures under
`tests/fixtures/` are intentionally versioned.

The **Review & Validation** workspace provides native production playback,
pose-pair review, evidence inspection, managed candidate approvals and source
diagnostics without depending on a separate review HTTP server. See
[web/README.md](web/README.md) for the adapter contract and review boundaries.

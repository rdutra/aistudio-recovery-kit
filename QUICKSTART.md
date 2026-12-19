# AIStudio Quickstart

Install, restore and run AIStudio on an Apple Silicon Mac.
See the [HTML instruction manual](docs/instruction-manual.html) for all workflows.
For character motion production, follow the [end-to-end animation workflow](docs/character-animation-workflow.md). Skip prerequisites
that are already installed. For normal day-to-day use, start at step 4.

## 1. Install prerequisites and clone

Install Xcode Command Line Tools and Homebrew (see [brew.sh](https://brew.sh)).
Authenticate GitHub CLI to an account with access to the repository:

```sh
xcode-select --install
brew install gh
gh auth login
gh repo clone rdutra/aistudio-recovery-kit ~/AIStudio
cd ~/AIStudio
```

Use the primary checkout at `~/AIStudio`; tools and scheduler paths expect it.
If the command-line tools are already installed, continue.

## 2. Install studio tools

```sh
./install.sh
./install.sh --check
```

The installer provisions Homebrew dependencies, tmux/dmux, Codex CLI, Pinokio,
ACE-Step 1.5, Python tool environments, the web application and all 39 skills by default.
Alternatively, `./install.sh --engine generic` installs the same tools and the
24 recommended engine-neutral skills. `./install.sh --list-packs` lists families;
`./install.sh --check --engine generic` verifies only that selection.
It links complete skill folders in `~/.agents/skills` to the canonical
`.agents/skills/` directory. Pinokio's generated skills remain separate.
Use `./install.sh --skills-only` for skill registration without reinstalling
tools, `--dry-run` to preview registration, and `--backup-conflicts` only
when intentionally replacing divergent local skills (with backups).

Open Pinokio and complete first-run setup:

```sh
open ~/Applications/Pinokio.app
codex
```

Sign in to Codex for agent and Terra semantic-review use. The optional ChatGPT
desktop app, connected services, API credentials and login state are configured
separately.

## 3. Install models

```sh
./scripts/download-audio-models.sh
```

The script downloads AudioGen Medium, T5 Large, ACE-Step 1.5 and its 5 Hz
language model into the Hugging Face cache. Some models require login or license
acceptance. Check model terms and hardware requirements before download/use.
AudioGen Medium weights are non-commercial.

Install Phosphene through Pinokio **Discover**, start it, and install the
desired compatible FLUX 3, LTX and H3 presets. Model downloads can require
many gigabytes. Use live provider capability checks rather than assuming all
presets are supported; the studio's small image presets target limited-memory
Apple Silicon machines. Phosphene should respond at http://127.0.0.1:8198.

## 4. Open the Control Center

```sh
cd ~/AIStudio
./studio.sh start
./studio.sh open
```

The application runs at http://127.0.0.1:8420. This starts both the web server
and the independent worker. A fresh queue is paused by default. Existing
installations retain their last persisted queue state.

**Overview** shows provider and resource status. In **Projects**, register a
game root, select a target engine (Generic by default) and optionally an asset
directory; choose Shared studio if there is
no game yet. Registration does not install production adapters or import
game animations automatically.

## 5. Submit a first job

With Phosphene ready, open **Studio queue**, select Image and enter:

- Title: `Coastal observatory concept`
- Prompt: `Original flat-shaded adventure game observatory at dusk, readable silhouettes, no text`
- Aspect: `16:9s`
- Seed: `42`

Choose Add to queue. Inspect the engine and output-type labels, then resume
the queue when ready. The worker checks provider availability, memory, disk
and the shared GPU scheduler before claiming work. The output candidate is
stored under `outputs/studio-jobs/<attempt-id>/`. Check execution logs or
the worker message if the job waits.

For video, select LTX T2V/I2V or H3 keyframes; H3 needs both start and end
images. For registered video character animation, use **Advanced tools → Video authoring** or submit a validated JSON spec
(see [animation guide](tools/game-animation/README.md)). For a weighted CPU
rig, use **Animations → Create & edit** or submit a rig clip JSON directly. Paths must be
absolute or `~/...` and inside the chosen project or shared outputs.

For audio, open **Tools**:

- ACE-Step: Start / enable, then enter a music prompt and duration (5–120 s).
  The service starts with lazy model loading. Stop / disable requires idle
  telemetry and a studio-owned process.
- AudioGen: Enable, then enter a sound-effect prompt and duration (0.5–15 s).
  It loads on demand, not as a permanent service.

Direct submission types share one dispatch order. CPU rigs check native memory pressure and the shared dispatch lease without requiring Phosphene; the audio resource gate still requires Phosphene telemetry.

### Register reusable character references

Select the project and open **Character & style library**. Create a style
revision with art direction, motion and transition standards and optional
fixed palette. Save a character revision with exact registered pose files,
per-pose approval evidence, registration coordinates, identity and mirroring
constraints and a pinned style revision. Explicitly activate the revision
for future authoring. Provisional poses are inspectable but unavailable as
canonical defaults. A new project starts with an empty library.

### Create a registered animation without writing JSON

Select a project, open Animation editor, choose a motion template, browse
the starting pose and fixed RGB palette (or choose a current character and
approved start/end poses and Apply canonical references), select LTX or H3 and configure the
cell size, anchor and FPS. Validate specification, inspect the generated
prompt/warnings, then Add to queue. H3 loop candidates use identical start
and end references. Validation does not launch a render. Existing JSON specs
can still be submitted directly in Studio queue.

## 6. Manage and review work

Drag pending jobs or use up/down arrows. Pause prevents new claims but does
not cancel the active attempt. Cancel a queued job immediately; active work
must stop through a matching provider receipt or drain safely. Retry creates
a new attempt, preserving previous artifacts; it does not change the prompt.

Open **Review & Validation** to inspect generated candidates and their
reports. Review supported project-specific animations and pose pairs using
explicit revision-bound decisions (no PIN on localhost). Direct studio candidates have their own
digest-bound approval record. Visual acceptance does not replace technical
QA, semantic QA, loop checks, import or playtesting. Ambient effects belong
in in-game validation, not isolated-texture approval.

For a registered Godot project with a real `project.godot`, inspect an
eligible approved candidate and use **Preview publication**, inspect the file
changes, then confirm **Publish to project**. Other engine profiles have the
button disabled. Only configured mappings update existing gameplay; unmapped
complete families export standalone SpriteFrames and direct attempts export
media only. Replaced files and receipts are retained under
`.studio/publications/`. Let Godot reimport, reconcile coverage and playtest.

Open Animation coverage after selecting a project to register requirements,
compare installed atlas evidence and record actual in-game playtests. Coverage
findings do not modify the generation queue.

A new installation includes the direct studio candidate workspace. A
production catalog appears only after restoring/registering a trusted local
adapter. See [adapter documentation](web/API.md).

## 7. Work with agents

Run `dmux` or `codex` from the primary checkout. The selected skill families are
linked globally. The Skills workspace recommends families for the project engine;
existing globally linked skills are not removed or restricted. Use
`./install.sh --skills-only --pack godot` to add the Godot family later. Ask for the matching `$generate-game-art`,
`$generate-game-animation`, `$generate-game-cinematic`,
`$generate-game-music`, `$generate-game-sfx` or `$validate-game-assets`
skill. Prefer submitting supported generation requests to the local
[queue API](web/API.md) when coordinating production work. There is no
automatically installed MCP server or automatic import of standalone
CLI-generated jobs. Skills still document direct CLI workflows; use those
only with the queue paused and active work drained, unless performing
read-only or CPU-only diagnostics that are safe for the current state.
Do not overwrite production outputs.

## 8. Maintenance and restore

```sh
./studio.sh status
./studio.sh worker-status
./studio.sh logs
./studio.sh worker-logs
```

For updates: pause the queue, let the active attempt drain, stop the worker,
verify it is stopped, then stop the web server, run `./install.sh --web-only`
and start the studio. Resume explicitly once verified.

Back up `.studio/` (including library records, publishing mappings and receipts),
`outputs/`, local controller code and project data
before a reset. Git alone restores tools, skills and schemas, not queued
work, model caches, approval history or generated assets. See
[backup and recovery](web/OPERATIONS.md) before copying SQLite or restoring
a production adapter. The retired port 8765 review server is not required.

For detailed commands and troubleshooting, see [README.md](README.md),
[Control Center](web/README.md) and [operations](web/OPERATIONS.md).

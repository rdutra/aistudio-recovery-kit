# AIStudio Control Center — v0.9.0

[HTML instruction manual](../docs/instruction-manual.html) · [Quickstart](../QUICKSTART.md) · [API and adapter contracts](API.md) · [Operations and recovery](OPERATIONS.md)

The local Vue 3 / TypeScript frontend and FastAPI backend provide a unified
production workspace over the existing AIStudio tools. SQLite persists the
global dispatch order, project registry, attempts, events, direct review
decisions and imported production catalog. The independent single worker
executes typed adapters and reuses the shared GPU scheduler. The browser
is not the execution process.

## Launch

```sh
cd ~/AIStudio
./install.sh --web-only  # only if installing/updating the web application
./studio.sh start
./studio.sh open
```

Default URL: http://127.0.0.1:8420. The full installer already builds the UI.
The app binds to loopback; use `AISTUDIO_PORT` consistently to change the
port. Closing the browser or stopping the web process does not stop active
generation. See [operations](OPERATIONS.md) for safe updates and shutdown.

## Workspace

| Page | Purpose |
|---|---|
| Overview | Phosphene and ACE health, resource telemetry and current engine jobs |
| Projects | Register project roots, target engine and optional asset directories |
| Asset library | Search media, play previews and inspect adjacent manifest/QC evidence |
| Character & style library | Immutable project-scoped character/style revisions, canonical poses, palettes and registration |
| Animation editor | Visual registered animation authoring, reference browser, CPU preflight and queue submission |
| Animation coverage | Reconcile declared requirements, generation identity, installed atlases, bindings and playtest evidence |
| Studio queue | Submit, reorder, pause/resume, cancel, retry, inspect attempt history |
| Tools | ACE-Step lifecycle, AudioGen enable/disable, audio prompt submission |
| Review & Validation | Native production review, direct studio candidates, operations/diagnostics |
| Engine jobs | Read-only external Phosphene queue/history |
| Skills | Browse skill families, engine recommendations and symlink registration |
| System | Resource and service status |

Project selection scopes direct submissions, the reference browser, coverage,
asset library and direct review. Native production sources are selected
separately; publishing checks the source-to-project binding.
The queue itself is global across projects. Registering a directory does
not automatically discover every animation requirement or import a game
production scheduler. That requires a trusted project adapter.

## Engine profiles and skill families

The project registration form stores the target engine in SQLite. Existing
projects migrate to Generic unless explicitly assigned an engine; the project
card can change that selection without re-registering the directory or changing
its ID. Supported selections: Generic, Godot, Unity, Unreal, Phaser, GameMaker,
Ren'Py and Custom. These are metadata; only Godot enables publication. Onboarding never
installs an engine or changes game files.

The Skills page defaults to families recommended for the selected project and
can browse all families. The versioned `.agents/skill-packs.json` defines all
39 skills: 6 Core, 17 Game Development, 15 Godot and 1 Utilities. Godot is the
only dedicated engine family currently bundled. General skills can contain
engine-specific examples. Generic and other engines recommend the 24 non-Godot
family skills. No project selection changes global agent registrations.
Use `./install.sh --list-packs`, `./install.sh --skills-only --engine generic`
or repeated `--pack` options to install families additively; a plain install
retains the all-skills default. No existing skill is unlinked by selection.

## Studio queue

A newly created database starts paused. Submit jobs in the queue form or
Tools, drag pending rows or use the arrows, then Resume queue when ready.
Pause stops new claims, not active generation. Active jobs cannot move.
Queue changes are atomic; stale reorder requests require refresh.
The queue displays all pending/active attempts and the latest 200
terminal attempts.

Each row displays an engine and output-type label with pending engine
counts. Labels distinguish LTX 2.5, Hailuo H3, FLUX 3 Klein, ACE-Step,
AudioGen and CPU/validation work. Planned engine information comes from
the request/spec or source adapter; a live active-source engine can be
reported separately. Unknown/last-known labels do not imply confirmed
engine availability.

### Direct generation

| Type | Inputs | Output |
|---|---|---|
| Image | Prompt, seed, small aspect, optional reference | FLUX 3 Klein Q4 image |
| Video | Prompt, LTX text/image-to-video or H3 start/end keyframes, quality, seed | Video candidate |
| Registered animation | Video authoring or JSON spec matching the existing animation schema | H3/LTX source and registered sprites, technical QC |
| Rigged animation | Authored rig/clip JSON or Animations → Create & edit | CPU-rendered weighted rig atlas, playback and technical QC |
| Music | Prompt, 5–120 s | ACE-Step music |
| SFX | Prompt, 0.5–15 s | AudioGen WAV |

Provider capabilities constrain the submitted presets. Direct animation
uses the existing spec and processor; the video editor is an authoring and
admission layer, not an automatic Terra correction loop. CPU rig rendering
is available separately through the Animations workspace or direct clip submission.

Input files are scoped to the selected project or shared outputs.
Direct submissions snapshot and hash input files under
`.studio/job-inputs/<attempt-id>/`; registered specs rewrite supported
references to snapshots. Results and logs use unique
`outputs/studio-jobs/<attempt-id>/` folders. Retry creates a new
immutable attempt with the same settings and snapshot. Submit a new
job to change the prompt or parameters. Seed control only applies to
engines that support it. Music/SFX queue forms expose prompt and
duration, not all standalone CLI parameters.

### Unified project production

Trusted local adapters can import eligible pending production work into
the same global SQLite queue as direct submissions. The worker
dispatches one source task at a time, retaining the source's dependency
checks, correction limits and native review ledger. Pending work keys
prevent duplicate import; cancelled tasks are not resurrected by polling.
Source revisions can supersede queued tasks. New owner-directed
corrections become eligible through the source's own state.

Unified dispatch is not a migration of all historical revisions into
a new approval database. Existing production artifacts and approval
history remain in their original storage. The production catalog below
the queue is a source of review/history and diagnostics, not a second
autonomous scheduler. Older non-unified sources and unmanaged provider
jobs remain separate, with only declared adapter controls available.
Do not run an autonomous scheduler alongside a unified source.

A production attempt marked completed has completed the requested
action; asset review, technical validation and game import are separate.
Retry of an imported action must still pass source eligibility checks.
If a legacy interrupted render was never imported, it requires explicit
source reconciliation before it can enter the queue. Never regenerate
merely because the source status is stale.

### Rigged character animation policy

Pipeline settings provides a per-project Rigged character animations switch. It routes new character video generation and corrections into the Rig authoring backlog instead of submitting LTX/H3. It does not automatically build a rig, generate missing motion clips, or publish an asset. Existing approvals, static pose jobs and CPU review/recovery remain available. Explicit standalone cinematic jobs are separate. Turning the switch off restores video routing, subject to existing queue history and holds.

### Cancellation and safety

One studio worker holds an exclusive worker lock and shared dispatch
lease. It checks the shared GPU lock, external source state, Phosphene
telemetry, memory pressure, disk space and ACE-Step status before claiming
a job. The resource gate currently requires valid Phosphene telemetry
even for audio. Normal OS memory pressure permits dispatch below 95% used RAM; warning or missing pressure-level telemetry retains the 90% ceiling. Critical pressure always blocks dispatch. The queue waits at a disabled/unavailable head job;
move it down or resolve the blocker, rather than bypassing the gate.

Cancel is immediate for queued work. Direct active Phosphene jobs
receive exact-ID cancellation when a durable receipt is available.
Audio work drains safely; production adapters use their cancellation
contract. Worker failure or ambiguous provider completion can mark
work interrupted and pause the queue with a recovery hold. Resume
only after reconciling the previous attempt and provider state.

## Tools

ACE-Step runs as a persistent local REST service on port 8001.
Start/enable launches the studio-owned entry point with lazy
initialization; Stop/disable verifies ownership and idle status before
requesting graceful shutdown. External ACE-Step servers must be
stopped by their original operator. Do not launch duplicate instances.
AudioGen is an on-demand process; enable/disable controls admission of
new SFX jobs, not a resident daemon or immediate active-job stop.
Phosphene remains managed by Pinokio on port 8198. The UI links to the
provider; it does not start or stop the Pinokio process.

AudioGen Medium model weights are non-commercial. Verify applicable
model licenses for any distribution, including music and video.

## Review & Validation

Open `/#validation` to access the native workspace; no separate
review HTTP server is needed. It has three views:

- **Production review:** registered source assets, actual playback clips
  and sequences, restart/full-size previews, atlases, contact sheets,
  canonical poses, supported pose-pair decisions, technical/semantic
  reports, and revision history. Source decisions use the original
  revision-bound ledger. Already-decided revisions cannot be re-reviewed;
  eligible approved candidates can be published.
  Blocked standalone poses are not automatically eligible for approval.
- **Studio candidates:** direct jobs awaiting approval, including image,
  video, animation and audio media. Approval is bound to the artifact
  bundle digest, with technical QC blocking approval on a known failure.
  The preview inventory is capped at 40 selected media files; the
  artifact hash inventory includes all eligible media and JSON.
- **Operations & diagnostics:** source controller state, resource and
  budget telemetry and redacted logs, available directly on localhost. Open `/#validation/operations` directly if desired.

The localhost review workspace requires no PIN for decisions or redacted
diagnostic logs. Explicit confirmation and revision checks remain.
Production evidence media are hash-verified; report reads require
membership in the current evidence bundle and matching digest.
Decisions are checked against current state and evidence, and supported
pose adoption is serialized with the controller. A changed candidate
requires refresh. Visual approval does not certify a loop, replace
deterministic QA or Terra semantic review, or publish into the game.
A direct studio animation runs technical QC; project adapters and
standalone semantic review tools provide additional semantic gates.

Ambient effects are classified as **In-game validation**, not owner
approval inbox entries. Evaluate them in the composed game scene;
their existing technical evidence is retained without isolated-layer
approval buttons. Approved-but-unclosed loops remain technical work.

The migrated local deployment retired both review listeners on port
8765. The integrated workspace is independent of the original HTTP
server, but LAN review access has not been migrated. A fresh portable
installation has direct studio review; production catalogs and native
source-specific decisions require a configured local validation adapter.

## Development and boundaries

The local API and adapter schemas are in [API.md](API.md). Runtime
state, backups and recovery are covered in [OPERATIONS.md](OPERATIONS.md).

```sh
web/backend/.venv/bin/python -m unittest discover -s web/backend -v
(cd web/frontend && npm run build)
```

Tests use temporary state, fixtures, mocked provider calls and harmless
subprocesses. They do not intentionally submit GPU jobs or modify
production approvals. Backend requirements and the frontend dependency
lock are versioned. Stop/drain running workers before updating their
code; a web restart does not reload an already-running worker.

The application uses strict local host validation, mutation header and
origin checks, CSP, bounded/redacted logs and path containment.
No arbitrary shell API, CORS, or multi-user/LAN authentication is
provided. Source adapters are trusted operator-installed scripts.

Not yet implemented: automatic game-engine discovery, non-Godot publishing,
complete dependency graphs, unified cross-source historical
approval storage, full engine lifecycle control for Pinokio, native
MCP service, and full standalone generation-option coverage. Live
engine support is discovered at runtime; the available queue features
are not proof that every model/preset has been integration-tested.


## Animation Coverage Registry

Select a project, then open Animation coverage. Reconcile reads the current
SQLite queue, declared requirement records and local project files, plus
optional trusted source evidence. Requirements are scoped by canonical project
root and contain stable IDs, character, scene, priority, disposition, notes,
explicit source job or direct attempt lineage, registered manifest paths and
literal code probes. Add or edit requirements in the UI; advanced evidence
mappings use JSON. No generation is automatically submitted, reordered or
cancelled. An obsolete/deferred flag is an audit finding, not a scheduler rule.

Atlas evidence checks frame count, the presence of `sheet_rgba.png`, available
recorded SHA-256, and review provenance against the latest linked source
decision. Missing or partial families, rejected/outdated revisions, unknown
source evidence, and multiple live attempts remain distinguishable. Static
binding evidence is a project-relative literal match, not semantic analysis
or proof that an execution path is exercised. Playtest recording is explicit
and binds to the current evidence digest; changes invalidate that observation.
Technical status and owner visual approval are separate from integration.

Every newly registered project starts with no declared requirements. The current local Godot project
has an explicitly mapped initial registry, populated by a local seed script.
There is no universal Godot parser, automatic scene discovery, or complete
asset-dependency graph yet. The generic registry can be used by other engines
with the same registered atlas convention and project-relative probes. New
engine-specific interpretation belongs in adapters, not in the core.


## Godot publishing

Select a registered Godot project and open Review & Validation. The Publish
to Godot panel is visible on inspected candidates, disabled for other engine
profiles and unapproved or incomplete candidates. Select an approved complete
production motion family or an approved direct studio attempt. Preview
publication lists exact target paths, creates/replacements and integration
scope. Confirm Publish to project to write the previewed revision. No approval
automatically publishes a file.

Complete registered motion families export RGBA atlases, provenance manifests
and a Godot 4 SpriteFrames resource. Without a local mapping the export is
standalone under the project asset directory's `aistudio/` subdirectory
(default `assets/aistudio/`), and gameplay
binding remains separate. Direct attempts export approved media and a
publication manifest; source video/GIF formats may require conversion before
Godot can play them. Direct animation export does not synthesize a SpriteFrames
resource from arbitrary source outputs. The chosen asset root must be inside the
project. A real project.godot file is required.

A trusted local mapping in .studio/godot-publishing.json can target an existing
SpriteFrames resource, atlas paths, index and exact script substitutions.
Mappings pin the approved family hash and original target file hashes. The
publisher refuses unexpected changes and name collisions; it does not infer
gameplay code edits. Only explicitly mapped complete families support existing
runtime integration. A new approved revision requires review/update of its
mapping. The local waiter left gait mapping is the first example; its publication
and static bindings were verified. Full visual playtesting remains separate.

Preview and apply re-check source approval, hashes and Godot project identity.
Apply verifies the plan digest, serializes writes per project and saves
original files plus a publication receipt under .studio/publications/.
A failed write attempts rollback; unresolved receipts block another attempt.
Exact repeated publication is idempotent while all output bytes match.
Close the running game or avoid concurrent edits of mapped files during
publication; Godot must reimport changed textures. Reconcile Animation
coverage after publishing and record actual playtesting separately. There is
no automatic full-project import, visual verification, or one-click undo yet.


## Visual animation editor

Open Animation editor, select the project or Shared studio, and choose a
motion template (idle, walk, run, typing, dialogue, turning, sit/stand,
interaction, transition or composite). Set the character/animation IDs,
direction, pose, motion notes, loop intent and prop ownership. Choose LTX
image-to-video or H3 start/end keyframes, duration/preset and seed.

For registered projects, optionally select a current character, choose approved
start/end poses and click Apply canonical references to populate identity,
style guidance, palette and per-pose registration. Detach for manual edits.
Browse existing project or shared-output reference images and palette JSON
files without typing paths. The browser is scoped to those directories.
Preview the selected images, inspect palette swatches/version and optionally
add identity references. A reference file is not automatically designated
approved or canonical. Use the reference dimensions or enter the desired
output cell, anchor type and coordinates, sampling and playback FPS and
atlas columns. The clickable cell diagram sets the output anchor; it is
illustrative, not a registered render. The reference-size shortcut estimates
an anchor and requires operator inspection. Advanced options include
scale, nearest-neighbor upscale, padding, letterbox detection and loop ranking.

Validate specification runs the existing schema plus offline CPU checks
for valid images, binary alpha or pure-green opaque background, palette,
dimensions, anchor, H3 length and endpoint rules. The exact prompt and JSON
can be inspected and the JSON downloaded. This does not generate anything.
A validation digest binds the project, spec and input file hashes. Add to
queue revalidates and stages copies, then uses the existing immutable queue
snapshot path; temporary files are removed. Editing inputs invalidates the
validation. No queue resume or reordering is performed. The existing JSON
spec submission remains available for advanced settings outside the editor.

Live provider capability and preparation fit are checked by the worker at
dispatch, not certified by offline validation. LTX has no guaranteed final
keyframe. Direct generation runs technical QC; full start/loop/stop family
finalization, autonomous Terra correction, automatic game integration are not part of this editor. The visual editor
uses an existing fixed RGB palette; it does not generate or approve one.

## Character & Style Library

Open **Character & style library** after selecting a registered project.
Records are engine-neutral and isolated by canonical project root. The
Characters and Styles tabs show current revisions and optionally inactive
history. Create a style with art direction, motion/transition standards,
decision authority and an optional fixed RGB palette. Create a character
with a stable ID, revision, identity constraints, mirroring policy, optional
character palette and exact pinned style revision. Each pose records a stable
ID, direction, status (approved or provisional), explicit authority/evidence,
registered image, cell, anchor, scale, FPS, atlas columns and automatic-fit
policy. Pose dimensions, binary alpha or green background, and RGB palette
shape are checked offline. Images and palettes are copied and hashed; source
files are not modified. Palette maturity distinguishes independently approved,
reference-derived technical palettes, and provisional palettes.

A saved revision is immutable. Use New revision from this to clone it into
a new revision; changing a pose file resets its approval status in the UI.
Activate revision is explicit and checks current evidence/digest. A current
character must have at least one approved pose. Older revisions remain
inspectable; activation never modifies the native production ledger,
existing queue snapshots or game assets. Mirroring policy is descriptive:
no missing pose is synthesized, and derived motion still needs review.
The palette can inherit from the exact pinned style, not a silently changed
current style. Reference-derived palettes retain that label, not independent
owner approval.

The Animation editor accepts current, healthy character revisions and
approved poses only; a usable non-provisional palette is required. Apply
canonical references fills exact start/end, approved identity references,
palette, orientation and registration and appends pinned style and identity
guidance to the motion prompt. Distinct H3 endpoints must share registration.
Geometry and motion remain configurable; Detach allows manual reference
changes. The optional character_library field pins the ID, revision, record
digest and selected pose IDs. Offline preflight and direct queue admission
re-check current selection and exact bytes. Retries retain the original
immutable job snapshot, not the latest library revision.

Coverage links requirements by exact character ID to the current library
record and shows its revision/health/approved pose count. This is a character
association, not proof of which revision an installed animation used.
Automatic historical dependency inference and invalidation are a separate
future stage. No library changes automatically enqueue or cancel generation.

SQLite stores definitions, digests and active revision pointers; reference
snapshots are under outputs/character-library/. Back up both. New installations
have empty libraries. The Third Interface local seed script imports verified
source profile hashes into ten current character records, four historical
revisions and the illustrated style profile, with 29 approved standing
references and nine explicitly provisional endpoints in current revisions.
That local data is not included in a portable clone.

### CPU rig rendering

Submit **Rigged animation · CPU clip** in the queue using an authored clip JSON. All rig assets, palette, reference and endpoint files are copied into immutable inputs. CPU dispatch checks native macOS memory pressure and the shared dispatch lease; it does not require Phosphene to be running. The renderer must pass technical QC before digest-bound owner review. No automatic game publication or video fallback.

In a registered project manifest with rigged animation enabled, an explicit `rig_clips` mapping keyed by production job ID can route a Rig authoring task to a CPU candidate. Each mapping contains `clip_path` (inside studio outputs), `direction`, `from_pose`, and `to_pose`. Character, action, endpoints and loop intent must match. The full dependency fingerprint identifies the candidate; incompatible/missing clips remain in authoring. The rig candidate uses the Studio review ledger, and source production approval/game binding remain separate explicit actions. Do not map an older rig or a loop to a job requiring a different pose/family.

### Visual rig animation editor

Open `/#rig-editor` to browse authored JSON cutout clips, inspect live articulated artwork and bone hierarchy, edit rotations and permitted translations, scrub/play the timeline, insert/delete keyframes, and save a new clip revision or queue a CPU render. Loop endpoints remain synchronized; existing contact and exact endpoint constraints are preserved. Full render QC and owner review remain mandatory. The editor supports v1.0 rigid cutouts and v1.1 hybrid weighted meshes through the same timeline; toggle Mesh to inspect the deformed triangulation. Mesh topology/weight authoring and full migration of the separate Linda game-specific procedural rig remain separate.

The rig editor includes a **Rendered candidate review** panel with the exact CPU-rendered GIF, contact sheet, atlas and endpoints. It uses the Studio queue's existing digest-bound review endpoint; technical PASS is required for approval. Review is available while the queue is paused. Shared studio scope lists all rig attempts; a selected project filters the panel to that project. Approval does not publish assets.

Existing game-authored rig atlases may be registered through the local CLI helper `rig_atlas_import.register`. They are explicitly read-only baked-atlas baselines, not editable v1.1 skeletal conversions. Original frame order (including reversed playback), FPS, hashes, and scope are recorded; atlas-level QC does not imply skeletal QC. Historical approval imports identify their source authority, rather than recording a new owner decision. Pending imported candidates use the same digest-bound approval UI. Rejected imports cannot be retried as generation jobs.

Rig review displays game-scale playback when the authored clip includes a motion-quality contract. The rig editor supports discrete bone visibility for facial attachments on schema 1.1 clips. Owner approval remains mandatory.

The Rig Animation Editor review panel opens in **Awaiting review** by default. Status filters show scoped counts and allow browsing approved, rejected, superseded, in-progress and all rig attempts. After a decision, the next pending candidate is selected automatically. The dedicated rig review listing is independent of the general queue's 200-attempt history window.

The Rig Animation Editor separates **Rendered candidate review** (owner decisions) from **Animation authoring**. The authored catalog groups clip IDs by character/direction/motion family and defaults to latest saved revision by modification time, not latest approved or published revision. Historical versions and the synthetic test clip can be included explicitly. Character, direction and lifecycle filters distinguish needs rendering, rendered but not registered, queued/rendering, needs review, needs correction, approved and superseded. Ledger status is matched against the clip/rig and dependency content, including immutable job snapshots with rewritten paths. Standalone render manifests with matching source hashes are not considered owner approvals. New edits still use Save & queue render; no catalog view publishes assets.

For the complete operator procedure from a new image to a validated game asset, see the [character animation workflow](../docs/character-animation-workflow.md).

### Guided animation workflow

Open **Animation guide** in the sidebar for a project-scoped, six-step walkthrough from artwork to playtesting. The guide links existing workspaces and stores checklist progress in the browser. It does not change approval or publication state. See the [full workflow](../docs/character-animation-workflow.md).

### Everyday animation workspace
The main navigation now groups Dashboard, Characters, Animations, Assets and Jobs. Configuration, video authoring, legacy review, coverage and engine tools are under Advanced tools. The Animations workspace provides:
- Library: current editable motion families, reference thumbnails, character/direction/status/search filters, rejection notes, explicit older revisions and test clips.
- Create & edit: choose a character, direction and an existing motion to reuse as a starting point; edit keyframes, save drafts, or render for review. Video authoring remains available as an alternative. This is template-based authoring, not automatic AI motion generation or rig creation.
- Review: one rig candidate inbox with historical filters. Rejected candidates link back to their matching editable revision where available.
- Approved exports: explicit Godot media-export preview and confirmation. Export is not gameplay integration and existing approvals are not proof of publication.
- Game requirements: opens the existing coverage workspace. Global pause/resume is available with explicit confirmation on resume. The library's exact-draft render action verifies the source digest and avoids duplicate attempts. Unsaved rig edits survive library refresh/tab changes; leaving the editor, switching project or loading another clip requires confirmation.

## Sprite consistency and game motions

Open Characters and select a registered character profile under Sprite consistency.
Adjust uniform scale and offsets for linked sheets, preview the fixed-palette result,
then save corrected copies. Preview checks the declared transition handoffs and rejects
cropping. Saved copies include the profile and a report. The game is updated through
its own installation workflow.

The Game motion library plays the registered game atlases at their native timing.
Select a comparison reference and use the guides to inspect size and proportions.
Anatomical changes require an authored pose or rig correction.

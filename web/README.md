# AIStudio Control Center — v0.2

Game-neutral, local-only Vue 3/TypeScript + FastAPI interface. SQLite persists
projects, studio attempts, queue order, events and review decisions. A separate
single worker executes typed adapters for existing AIStudio clients; no arbitrary
shell command is accepted. The web process can restart without interrupting it.

## Launch

From `~/AIStudio`:

```sh
./install.sh --web-only
./studio.sh start
./studio.sh open
```

Default URL: http://127.0.0.1:8420. `start` starts the web and worker processes.
`stop` stops the web only. `worker-start`, `worker-status`, `worker-logs`, and
`worker-stop` manage the separate worker. Worker stop drains an active attempt
rather than killing its generator. Use the queue's Cancel action for cancellation.
Set `AISTUDIO_PORT` consistently for alternative web ports. Stop the web server
before rebuilding; stop/drain the worker before changing backend worker code.

## Studio queue

The new queue is initially paused. Select a registered project or Shared studio,
submit jobs, drag pending rows or use up/down buttons, then Resume queue.
The queue is global across projects, with atomic ordering and one active managed
attempt. Active work cannot be moved. Pause prevents new claims without stopping
current work. Reordering is optimistic: if the queue changed, refresh and retry.

Supported submission adapters:

- Image: FLUX 3 Klein Q4, small aspects, prompt, seed, optional reference.
- Video: LTX T2V/I2V or H3 keyframes, supported presets, seed and inputs.
- Registered animation: existing JSON specification and registered sprite/QC
  orchestrator; validates against the versioned animation schema.
- Music: ACE-Step text-to-music, prompt and duration.
- SFX: AudioGen, prompt and duration, WAV. Model weights are non-commercial.

Input paths must resolve inside the selected project or shared outputs; input
files are copied to `.studio/job-inputs/<attempt-id>/` and hashed. Animation
spec references and palette are rewritten to their snapshots. Retry creates a
new immutable attempt and unique `outputs/studio-jobs/<attempt-id>/` directory,
reusing the same input snapshot, settings and seed where supported. To change
settings, submit a new job. No completed attempt is overwritten.

## Safety and cancellation

The worker requires a free shared GPU lock, valid idle Phosphene telemetry, safe
memory (<90%, no critical pressure), at least 30 GiB free disk, and an idle
ACE-Step server if present (music requires ACE-Step). Existing managed schedulers
are reused; animation and SFX already schedule internally. External workloads
can bypass those locks, so do not launch unmanaged GPU work concurrently.

Queued cancellation is immediate. Active image/video/animation cancellation
uses only the exact provider job ID from the attempt receipt, confirmed against
current/queued provider state. The worker waits for its client to exit and a
terminal provider state on error; ambiguous completion triggers a recovery hold.
Active music/SFX cancellation is cooperative: the operation drains and its result
is excluded from approval. No guessed ACE-Step cancel endpoint or force-kill is
used. A worker restart with unresolved active rows marks them interrupted and
pauses the queue. The user must inspect previous work before acknowledging the
hold. All new work still passes resource/provider checks. External engine jobs
and game-specific controllers remain separate and cannot be reordered or stopped
from the Studio queue.

## Review and history

Completed candidates await human review. Approve/reject requires the exact
artifact bundle digest and recomputes hashes of the generated media/JSON at the
moment of decision. Technical animation QC failures block approval. Review
records are immutable; rejected attempts can be retried. Review is not automatic
publication, licensing clearance, or a substitute for semantic/playback review.
Preview cards display up to 40 selected media files; all media/JSON files in the
attempt remain part of the hash inventory. Logs and event history are inspectable.
The queue view shows all pending/active attempts and the 200 latest terminal
attempts. Runtime state and output media are intentionally gitignored.

## Existing modules

Overview: Phosphene jobs, resource monitoring, ACE health and scheduler state.
Projects: local registry and scoped asset roots, unregistering never deletes files.
Assets: shared outputs or project assets, media search/playback and adjacent QC
summaries (30,000 inspected files, up to 120 shown in the UI). Skills: repository
skill inspection and global symlink checks. Engine jobs: separate read-only
Phosphene queue/history. System: resource and service status.

Loopback only, strict host validation, same-origin mutation checks, local request
header, CSP, file containment, bounded/redacted logs, no CORS or arbitrary shell
API. This is a single-user local tool, not an authenticated LAN service.

## Tests

```sh
web/backend/.venv/bin/python -m unittest discover -s web/backend -v
(cd web/frontend && npm run build)
```

Tests use temporary SQLite state, fake media, mocked providers and a harmless
subprocess. They do not render or modify game repositories. Dependency versions
are locked in `backend/requirements.lock` and `frontend/package-lock.json`.

Next: richer animation forms, semantic-review integration, pagination and a
shared MCP interface. Real GPU integration tests should run only when the existing
production GPU workload is idle.

## External production controllers

The Studio queue page also shows live Phosphene jobs and registered external
controller snapshots, grouped separately from new studio attempts. An existing
controller remains the authority for its execution order, retries and approvals;
this integration does not import or resubmit its jobs. Controller and engine
telemetry can describe the same render, not two distinct jobs.

An operator can register a trusted local Python snapshot adapter in the ignored
`.studio/adapters/` directory and list it in `.studio/external-queues.json`:

```json
[{"id":"production","name":"Game production","adapter":"production.py","review_url":"http://127.0.0.1:8765/","operations_url":"http://127.0.0.1:8765/operations"}]
```

The adapter prints a JSON object with `mode`, `running`, and an ordered `rows`
array (each row has `id`, `group`, `status` and optional `owner`, `detail`,
`generation_engine`, `actual_engine`). Optional `manifest` and `loaded_manifest`
indicate whether controller reload is pending. The API allowlists fields and
runs only explicitly registered local scripts, with a bounded timeout. There is
no web endpoint for configuring or executing arbitrary adapters. Review and
operations links must be loopback HTTP URLs. These adapters are read-only by
convention and trusted by the machine owner; do not register untrusted scripts.
Project-specific configuration is deliberately excluded from the portable repo.

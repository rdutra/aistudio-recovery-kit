# AIStudio Control Center — v0.4.1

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
hold. All new work still passes resource/provider checks. External production controllers are integrated through the registered adapter
protocol described below. Raw provider jobs without a verified controller
receipt remain monitoring-only.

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

## Integrated production controllers

The Studio queue includes registered production controllers and managed studio
attempts in one control surface. The original controller remains authoritative
for its dependency phases, immutable revisions, recovery, correction budgets
and review ledger. Existing jobs are not copied or submitted again.

The shared `.studio/dispatch.lock` lease covers a managed attempt or an
integrated controller run. The studio worker also checks controller snapshots before claiming work. Running
controllers, scheduled resumes, unresolved active rows and unavailable telemetry
block dispatch. Unified adapters must disable their autonomous scheduler before
cutover.
Controllers must acquire the same lease before dispatching work; integration
with this contract is required to avoid races. The existing GPU scheduler
continues to serialize GPU generation. Do not run unmanaged GPU jobs concurrently.

Adapters are registered by the operator in ignored `.studio/adapters/` and
`.studio/external-queues.json`. Example:

```json
[{"id":"production","name":"Game production","adapter":"production.py","actions":["pause","resume","reorder","hold","release","cancel_active","review"],"review_url":"http://127.0.0.1:8765/"}]
```

The trusted Python adapter prints a JSON snapshot with `mode`, `running`,
`resume`, `rows`, and an opaque queue `token`. Rows provide `id`, `group`,
`status`, `lane`, `actions`, and optional `owner`, `detail`, `generation_engine`,
`actual_engine`, and `provider_job_id`. The action invocation is `<adapter> action`
with a JSON payload on stdin. Only explicitly declared actions are exposed;
mutation requests require the normal local application header. Adapter action
responses use `{ "ok": true, "message": "..." }` or an error. The trusted
adapter is responsible for authorization, state validation, safe action handling,
and revision-bound review. A `candidate` read invocation for review-capable
adapters returns a candidate identity/digest and bounded relative preview paths.
The API validates preview paths under the shared outputs directory. PINs are
passed only in the POST body and are not stored in studio state.

`production_queue_controls.py` provides generic phase-aware reorder, hold and
release helpers using an atomic sidecar in a controller's run directory.
Controllers must adopt these controls at safe boundaries. Reorder validates the
snapshot token and cannot cross a scheduling lane. Hold is reversible and
preserves history; it is not a retry or deletion. The legacy controller adapter
supports exact-receipt active cancellation by pausing production, holding the
job, and requesting an ID-bound provider stop. Cancellation is not declared
complete until the provider/controller confirms terminal state. Visual approval
and rejection of supported playback candidates delegate to the original owner
review ledger using its PIN, manifest digest and playback hashes; technical
validation and publication gates remain unchanged. Special pose/ambient review
and blocked recovery continue through the native review workflow.

## Unified production dispatch

An operator can set `unified: true` in a trusted local adapter registration.
Its pending rows must supply a stable 64-character SHA-256 `work_key` derived
from the specific source job and revision/decision. The worker imports these
rows into `studio_jobs` with `kind=production`. The `production_catalog` table
retains the latest source catalog snapshot. The unified queue has one global
order, pause/resume, cancellation and attempt history. Cancelled work keys are
not automatically reimported. A changed source work key supersedes the old
pending task; the new task is imported once. No generation input is invented.

At cutover, stop the original autonomous scheduler at a safe boundary, confirm
provider terminal/idle state and back up its manifest/status/review ledger and
SQLite before enabling unified execution. The source adapter must implement
`<adapter> execute <request-file>` to execute **one** task only. The request
contains the source job ID, stable work key and isolated attempt directory.
The worker holds its dispatch lease for the entire attempt. The adapter must
revalidate the work identity and dependencies before any render, preserve the
source revision and review policies, and write `production-result.json` with
`status` and `message`. A `cancel-request` file signals cooperative cancellation;
stop an active provider job only when its durable receipt matches the exact
current job ID. A missing result or ambiguous completion creates a recovery
hold. Never restart the old autonomous scheduler concurrently.

The original artifact catalog and owner review ledger remain authoritative for
historical revisions, technical/semantic acceptance and publication; the source
review adapter continues to record decisions in that ledger. New pending owner
corrections are imported automatically. Legacy recovery and special pose/ambient
review still require the original workflow when not supported by the adapter.
Retry of a migrated task revalidates its original work key; a changed/ineligible
source task is superseded rather than blindly regenerated. A queue reorder does
not override a dependency, budget or technical gate. The project-specific
adapter and controller bindings remain local, outside the portable repo.

## Tools workspace

ACE-Step is a persistent local service: Start launches the installed fixed
entry point on loopback with lazy model initialization, Stop verifies ownership
and idle provider statistics before sending SIGTERM. It refuses to stop an
externally launched instance. The process identity and log live in `.studio/`.
AudioGen is on demand: Enable/Disable controls admission of new SFX jobs, not an
idle daemon. Its active work drains through normal cancellation. Engine enable
preferences are stored in SQLite and checked again at claim time. Phosphene is
still lifecycle-managed by Pinokio. Audio submission forms send typed music/SFX
requests into the same global dispatch queue. A disabled or unavailable head
job waits until its engine is enabled or the job is moved down/cancelled. No
arbitrary process start or signal operation is exposed. The current resource
gate still requires valid Phosphene telemetry, including for audio jobs.


## Review & Validation workspace

The dedicated Vue workspace includes production review, managed studio candidates,
and source operations/diagnostics. A trusted, locally configured adapter reads
the source catalog and returns structured review evidence; the browser does not
load or proxy the old review HTTP server.

Register a `validation_adapter` Python filename alongside the source's existing
registration in `.studio/external-queues.json`. The script must be located under
`.studio/adapters/`. It receives a JSON object on stdin, and emits a JSON object
with `ok: true` (or `ok: false, error: ...`). Supported actions:

- `catalog`: `items` with stable ID, title, type, group, status, revision, owner,
  note, `reviewable` and `has_evidence`. Includes historical and blocked entries.
- `detail`: `id`; returns `item` with metadata, history, review mode, SHA-256
  digest and evidence assets (relative path under outputs, label, role, SHA-256).
- `decision`: `id`, digest, approve/reject, notes, PIN. Adapter must validate the
  existing authorization and exact current evidence before applying its native
  revision-bound decision. The PIN is not stored by the studio.
- `operations`: optional PIN; return native diagnostic snapshot, redacted logs
  only when the PIN is valid. Unified queue remains authoritative for dispatch.

Media reads verify the supplied hash; report reads require membership in the
current evidence bundle and matching digest. JSON is displayed as text with
secret-key redaction. The UI exposes individual and continuous GIF playback
with restart, atlases, contact sheets, canonical references, pose decisions,
technical/semantic reports and original decision history. Decisions do not
publish assets or bypass technical gates. Already-decided revisions are
read-only. Standalone blocked poses are inspectable but not approvable unless
registered as explicit reviewable pairs. Pose-pair approval uses the original
endpoint ledger and acquires the dispatch/controller locks before adopting
registered endpoints. Deferred motions still require explicit activation.

Ambient effects are not standalone owner-review candidates. The source adapter
classifies pending ambient checks as `In-game validation` and exposes their
existing diagnostic reports only. They require evaluation in the composed game
scene; historical evidence records are retained, but no new isolated-layer
approvals are accepted. Approved-but-unclosed loops remain visible as technical work. The adapter does not start a render or automatically
resolve technical failures. The existing original production owner review
ledger remains the source of truth for animation corrections and approvals.

The integrated workspace runs entirely on port 8420. The local legacy loopback
and LAN listeners on port 8765 were retired after verification; LAN review
access is not migrated. Use `/#validation` or `/#validation/operations` for
the integrated views. Sources with native validation adapters link internally. Local adapter configuration
and game-specific review code are deliberately outside the portable repository.


### Queue engine and asset labels

The queue response exposes a `generation` descriptor (engine, asset type,
certainty and display labels). Direct jobs use the typed submission settings
and immutable animation spec; production tasks use the current source work
identity and declared engine, with actual-engine reporting for active rows.
Unavailable metadata is marked unconfirmed or last-known, rather than
guessing from a job name. Optional adapter row fields `planned_engine` and
`asset_type` distinguish image poses, animation, ambient and CPU work.
The queue displays pending engine counts without changing execution order.

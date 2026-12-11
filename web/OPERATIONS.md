# AIStudio operations and recovery

[Control Center](README.md) · [Local API and adapters](API.md) · [Quickstart](../QUICKSTART.md)

## Operating the studio

Run these commands from the primary checkout at `~/AIStudio`.

| Command | Effect |
|---|---|
| `./studio.sh start` | Starts the web application and independent worker, or reports existing owned processes |
| `./studio.sh open` | Opens the configured local URL |
| `./studio.sh status` | Checks the owned web process and API |
| `./studio.sh logs` | Tails the web log |
| `./studio.sh stop` | Stops only the web process |
| `./studio.sh worker-start` | Starts the worker if not already owned |
| `./studio.sh worker-status` | Checks the worker process |
| `./studio.sh worker-logs` | Tails the worker log |
| `./studio.sh worker-stop` | Requests a graceful stop; the active attempt drains |

Stopping the UI, closing the browser or rebooting is not equivalent to
cancelling a generation. A graceful worker stop is asynchronous at the shell
level: check worker status before changing code or restoring files. Pause
first to avoid any additional dispatch. The persisted queue state survives
restarts; an enabled queue may resume dispatch when the worker restarts.

For a planned update, pause the queue, let current work drain, stop the worker
and verify the provider is idle. Stop the web server and run
`./install.sh --web-only` to synchronize the locked Python and Node
dependencies and rebuild the frontend. Start the studio and verify the UI,
queue and engine states before resuming. This does not reinstall generation
models or modify project assets.

## State and backups

The portable Git repository is not a full backup of a production studio.

| Location | Contents / restore requirement |
|---|---|
| `.studio/studio.sqlite3` | Projects, queue order, attempts, events, direct approvals, engine preferences, coverage requirements/playtest records, library revisions/current pointers and imported production catalog |
| `.studio/job-inputs/` | Immutable input snapshots for direct jobs and retries |
| `.studio/adapters/`, `.studio/external-queues.json` | Trusted local production, validation and coverage adapter scripts/configuration |
| `.studio/godot-publishing.json` | Explicit revision-pinned Godot integration mappings |
| `.studio/publications/` | Publication receipts and original replaced files |
| `outputs/studio-jobs/` | Direct attempts, logs, media, manifests and production adapter request/result files |
| `outputs/character-library/` | Immutable pose and palette snapshots linked by library revision records |
| Other `outputs/` directories | Standalone outputs and source-specific revisions, reference art, manifests, reports, recovery state and review ledgers |
| Game repository and local controller code | Game assets, runtime bindings, production requirements, project-specific scripts and runbook |
| `backups/` | Local snapshots and skill backups; not a substitute for an off-machine backup |

Before a consistent backup, pause and drain the queue, stop the worker,
confirm no external controller or provider is writing to production state,
and stop the web server to prevent review edits. Copy the required state,
outputs and local project files to protected storage. SQLite uses WAL:
do not copy a live database file alone and assume it is complete. If taking
a database-only snapshot while services are running, use SQLite's backup
API, but remember it does not snapshot associated inputs or artifacts.

Example database snapshot (from the primary checkout; destination must be
private and have adequate free disk):

```sh
mkdir -p backups
web/backend/.venv/bin/python - <<'PY'
from pathlib import Path
from datetime import datetime, timezone
import sqlite3
src = Path(".studio/studio.sqlite3")
assert src.is_file(), "Studio database missing"
dest = Path("backups") / ("studio-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + ".sqlite3")
assert not dest.exists()
with sqlite3.connect(src) as live, sqlite3.connect(dest) as backup:
    live.backup(backup)
print(dest)
PY
```

For a full restore, install the portable repository and tools first. With
both studio processes stopped, restore the consistent database, snapshots,
outputs (including library snapshots), local adapters, publishing mappings/receipts and their original
project/controller paths. Many
stored inputs and manifest references are absolute. Restore the same
`~/AIStudio` path or explicitly migrate references and verify hashes; do not
blindly rewrite history. Do not restore stale PID files as evidence of live
process ownership. Re-establish model caches and sign-ins separately. Verify
the queue is paused before starting the worker. With both studio processes
stopped and the restored database in place, the repository's Store can
record a pause without launching any generation:

```sh
web/backend/.venv/bin/python - <<'PYCODE'
import sys
from pathlib import Path
root = Path.cwd().resolve()  # run from ~/AIStudio
assert (root / ".studio/studio.sqlite3").is_file()
sys.path.insert(0, str(root / "web/backend"))
from studio_jobs import Store
Store(root, root / ".studio").pause()
PYCODE
```

Do not start an enabled restored queue until its sources are ready. Never run the old autonomous scheduler concurrently with a unified
adapter. No new installation automatically recreates local controller code.

## Troubleshooting and recovery

| Symptom | What to inspect |
|---|---|
| Web server unavailable | `./studio.sh status`, web log, port ownership; do not kill an unrelated listener |
| Worker unavailable | Worker status/log, worker heartbeat, outstanding child processes |
| Queue does not advance | Pause state, head job's engine availability, worker message, external catalog reachability, provider queue, memory and disk |
| Music waits | Tools / ACE-Step health and idle stats, engine enabled state, lazy model loading |
| Sound effects wait | AudioGen enabled state, installed weights and Phosphene telemetry |
| Generation fails / media absent | Attempt log, provider receipt, generation failure record, exact source and output revision |
| Approval refused | Refresh exact candidate and verify digest, existing owner decision or technical blocker |
| Animation editor validation fails | Check source images, alpha/green corners, palette, cell/anchor and endpoint rules; revalidate changed inputs |
| Godot publishing disabled | Select a Godot project and eligible approved asset; check project.godot and project-local asset directory |
| Publication conflict | Refresh preview, inspect exact approval, target hashes, mapping and unresolved receipts |
| Character library integrity issue | Check snapshot paths and SHA-256; restore exact reference bytes from backup or create a new revision; never overwrite a revision to conceal drift |
| Coverage gap after publication | Reconcile; inspect manifest paths, provenance and static probes; standalone export does not wire gameplay |
| Imported task superseded | Source work key changed or no longer eligible; inspect production catalog instead of regenerating blindly |
| Recovery hold | Inspect orphan processes and exact provider state, preserve artifacts, acknowledge reconciliation only after safe terminal/idle confirmation |

### Resource gates and cancellation

The worker requires at least 30 GiB free disk, the shared GPU lock, valid
idle Phosphene telemetry, pressure percentage below 90 and no critical
pressure. It also checks ACE-Step: music requires confirmed idle status;
reachable but ambiguous statistics block dispatch. Phosphene telemetry is
required even for audio jobs. Unmanaged external jobs may bypass these
checks: avoid starting them concurrently. These are admission checks, not
a guarantee that all model combinations fit unified memory.

Cancel pending jobs immediately through the queue. An active direct
Phosphene job can receive a stop request only for the exact recorded
provider ID. Active music/SFX drains; a cancellation request is not proof
that a provider has stopped. Production adapters have their own bounded
single-task cancellation logic using the attempt's cancellation marker.
Do not force-kill a worker, remove a lock or delete an output directory
to recover a queue. If completion cannot be confirmed, the worker marks
the attempt interrupted and establishes a recovery hold.

### Interrupted animation revisions

First determine whether the interrupted revision contains a complete source
video with matching provenance. For completed footage that failed in
post-processing, prefer CPU-only recovery and technical QA over rendering
again. See [animation recovery](../tools/game-animation/README.md) and the
`recover_animation.py` / `finalize_registered_motion.py` tools. Run a
dry-run/inspection before applying changes, and coordinate with the queue
and controller locks. A recovered or derived clip still requires its own
appropriate validation and review.

For a cancelled render without recoverable footage, confirm the exact
provider receipt and terminal cancellation from preserved evidence. A
direct-job retry creates a new attempt with the same immutable inputs.
For an imported production correction, the project adapter must explicitly
reconcile the blocked source work key and preserve the previous rejected
candidate, failure record, owner notes, revision history and attempt
counters. Simply clicking Retry cannot override a stale or blocked source
task. A fresh eligible correction can then use the next unused revision.
Do not clear failure records, pretend an interrupted attempt was approved,
or overwrite the previous revision. The project-specific recovery procedure
is not a generic automatic recovery feature.

## Review and publication

Direct studio attempts and source-specific assets have separate review
ledgers. The Review & Validation workspace uses the appropriate ledger and
digest checks. A valid owner decision is not permission to bypass technical
or semantic gates. Ambient effects are tested in context in the target game engine; an
isolated contact sheet cannot certify playback. The local review workspace is
PIN-free. Approval does not automatically publish. Explicit Godot publication
is available for eligible assets; only trusted mapped integrations edit
existing runtime resources. Reconcile Animation coverage after publishing,
then record actual game playtests separately. Other engine publishing,
automatic scene discovery and automated visual verification are not implemented.

The old review HTTP server on port 8765 has been retired for the current
integrated local deployment. Use `http://127.0.0.1:8420/#validation` or
`/#validation/operations`. The new UI does not proxy or require that
listener. Do not restart it for normal operations. The legacy source code
may be retained for archival recovery; LAN review has not been migrated.

## Local security and licensing

Keep the studio bound to loopback. The application is designed for a
trusted single-user workstation, not an authenticated multi-user service.
Never expose the PIN-free interface through a LAN listener, proxy, port
forward or tunnel. Keep local mutation and origin guards intact.
Keep state backups private; never commit secrets, PID files,
generated assets or local adapters to the portable repository. Model terms
are independent of the tool license. In particular, AudioGen Medium model
weights have non-commercial restrictions. Codex/Terra semantic review may
send scoped evidence to a remote authenticated provider; local generation
does not mean every validation step is offline.


## Publication recovery

Back up `.studio/godot-publishing.json` and `.studio/publications/` with project
state. Each receipt records original and published SHA-256 values and status;
replaced files are retained in the receipt directory under before/ using the
project-relative paths. Publication is serialized by project. If a failure
leaves a prepared or rollback_incomplete receipt, inspect the actual files
against the recorded before/after hashes. Restore replaced files only if their
current contents match the failed publication, and remove newly created files
only when their hashes match; preserve unrelated concurrent edits. Keep the
receipt and record reconciliation before allowing a new publication. There is
no automatic crash recovery or UI undo. After a successful publication allow
Godot to reimport, reconcile coverage, and playtest the actual scene.

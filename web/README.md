# AIStudio Control Center — milestone 1

A game-neutral local frontend for the existing AIStudio installation. Vue 3 +
TypeScript is built with Vite; FastAPI serves the compiled SPA and JSON API on
loopback only. The server is a lightweight observer, not a render orchestrator.

## Launch

From `~/AIStudio`:

```sh
./install.sh --web-only
./studio.sh start
./studio.sh open
```

`studio.sh status`, `logs`, and `stop` manage only the web process. The default
port is 8420. Set `AISTUDIO_PORT` consistently for alternative ports. Stop before
updating the web build, and restart after installing. No new rendering jobs are
started by this application. No dependency on a specific game repository exists.

## Implemented

- Overview: live Phosphene status, current job and progress, memory pressure,
  disk space, ACE-Step health, shared GPU lock observation and skill count.
- Projects: SQLite registry; user-supplied paths only. Optional asset directory
  must be inside the project or AIStudio outputs. Unregistering never deletes files.
- Assets: shared outputs or registered asset directory, filter by media type and
  path, image/video/audio playback, selected adjacent metadata and QC fields.
  A scan is capped at 30,000 inspected files, with at most 300 returned items;
  the UI shows up to 120 newest matching items. Raw frame directories are skipped.
- Engine jobs: current/queued/recent Phosphene jobs, progress, elapsed time, error
  indicators. This is the engine's reported state, not a durable studio job ledger.
- Skills: read-only inspection of repository skill definitions and global link status.
- System: connection and resource status. AudioCraft and semantic validation are
  on-demand tools and are not live-probed in this milestone.

## Data and safety

The local registry database and server logs are kept in `.studio/` (gitignored).
Only known media extensions are served, with resolved path containment checks.
Metadata is restricted to known fields; raw logs, secrets, shell commands and
arbitrary file reads are not exposed. Host validation, same-origin mutation
checks, custom request header and a restrictive CSP limit browser attacks. No CORS,
remote exposure, shell execution API, generation controls or production approval
endpoints. This is a single-user localhost app, not an authenticated LAN service.
Polling is bounded; upstream status timeouts are reported as unavailable, never
as proof of an idle engine. GPU lock observation never deletes the lock file.

## Tests

```sh
web/backend/.venv/bin/python -m unittest discover -s web/backend -v
(cd web/frontend && npm run build)
```

Tests use temporary state, fake media and mocked engine probes; they do not render.
Dependencies are locked in `backend/requirements.lock` and
`frontend/package-lock.json`. Runtime files and compiled artifacts are not tracked.

## Next milestone

Add a persistent studio job ledger and a separate worker with typed per-engine
adapters, validated job specs, resource gates, recovery and safe cancellation.
Continue to use the existing GPU scheduler. Only then expose generation forms
and agent/MCP job submissions. Project-specific review controllers remain separate.

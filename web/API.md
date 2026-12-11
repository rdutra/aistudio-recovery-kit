# AIStudio local API and adapter contracts

[HTML instruction manual](../docs/instruction-manual.html) · [Operator guide](README.md) · [Operations and recovery](OPERATIONS.md)

The control center serves a local JSON HTTP API at
`http://127.0.0.1:8420/api`. Use the configured port if changed. This is
a single-user loopback interface, not a public service, a stable external
SDK, or a deployed MCP server. Swagger/ReDoc are disabled. The source
of truth for request schemas is `backend/app.py` and
`backend/studio_jobs.py`; dependencies are pinned in the web directory.

All mutations require `X-AIStudio: 1`; JSON bodies require
`Content-Type: application/json`. Browser mutations with an Origin must
match the request host. The header is a local request guard, **not**
user authentication. The studio is a trusted localhost-only single-user application; no review PIN is required. Keep the loopback binding and request guards intact.

## Queue submissions

Use the shared queue for supported generation requests, including agents.
The queue is asynchronous: HTTP 201 confirms admission, not generation
or approval. Retain the returned job ID, inspect `GET /api/queue` and
events, and wait for a terminal or review state. Respect pause and
resource holds. Do not automatically resume a paused production queue
or approve assets without the operator's authorization.

Example: submit a new music cue to Shared studio without starting or
resuming the worker:

```sh
curl -fsS -X POST http://127.0.0.1:8420/api/queue/submit \
  -H 'Content-Type: application/json' -H 'X-AIStudio: 1' \
  -d '{"title":"Exploration cue","kind":"music","params":{"prompt":"Restrained ambient synth, slow pulse, no vocals","duration":30}}'
```

Supply `project_id` from `GET /api/projects` for a registered game.
An omitted/null project ID is Shared studio. The top-level payload is
`title` (1–160 characters), `kind`, optional `project_id`, and `params`.
Unknown fields are rejected. Direct input files must resolve under the
registered project root or shared outputs. Use absolute or `~/` paths;
nested animation spec paths may be relative to that spec. Direct-job
files are copied and hashed at submission. References to an imported
production task are governed by its source adapter instead.

| Kind | Required parameters | Optional / defaults |
|---|---|---|
| image | prompt | seed 42, aspect 1:1s, optional reference; small aspects 1:1s, 9:16s, 16:9s |
| video | prompt | mode t2v; duration 5 (1–15 s), width 512 / height 320 (256–768, multiples of 32), quality balanced, seed 42 |
| animation | spec_path | Valid registered animation JSON specification |
| music | prompt | duration 30 (5–120 s) |
| sfx | prompt | duration 5 (0.5–15 s) |

Prompts are 1–12,000 characters, nonblank. Seeds are integers from 0 to
2,147,483,647. For video I2V, provide mode `i2v` and `image`. For H3,
provide mode `keyframe`, `start_image`, `end_image`, optional
`h3_quality` (default draft) and `h3_length` (default 3s).
Other video modes must not include inappropriate image fields. LTX
quality choices: quick, balanced, standard, high. H3 quality choices:
ultra_draft, fast_draft, draft, standard, high, best, fast_hd. H3
length choices: 3s, 5s, 10s, 10s_dense, 15s. These are request-schema
choices; live engine availability may be narrower. No arbitrary shell
command, raw engine arguments or user-provided environment variables
are accepted.

Example registered animation submission:

```json
{
  "title": "Character idle",
  "kind": "animation",
  "project_id": 1,
  "params": {"spec_path": "~/projects/example/production/idle.json"}
}
```

Use the actual registered project ID and existing input file, not these
placeholder values. Review the [animation schema](../tools/game-animation/animation.schema.json).
The `production` kind is reserved for trusted imports, not public
submission.

## Endpoint reference

All paths below are relative to `/api`.

| Method and path | Behavior / body |
|---|---|
| GET /status | Provider, resource and engine-job snapshot |
| GET /projects | Project registry |
| POST /projects | name, root, optional asset_root and engine (default generic) |
| POST /projects/{project_id}/engine | engine: change target engine metadata |
| DELETE /projects/{project_id} | Unregister; does not delete project files |
| POST /projects/{project_id}/publishing/preview | source, item, digest; preview exact Godot publication |
| POST /projects/{project_id}/publishing/apply | source, item, digest, plan_digest; confirm publication |
| GET /projects/{project_id}/library | List immutable character/style revisions, active flags and hash health |
| POST /projects/{project_id}/library/styles | Create style revision and optional palette snapshot |
| POST /projects/{project_id}/library/characters | Create character revision and pose/palette snapshots |
| POST /projects/{project_id}/library/activate | Activate an exact revision with expected current revision |
| GET /projects/{project_id}/coverage | Reconcile coverage requirements with current evidence |
| POST /projects/{project_id}/coverage/requirements | Upsert explicit requirement by stable ID |
| POST /projects/{project_id}/coverage/playtest | Record an explicit playtest observation for the current evidence digest |
| GET /assets, /assets/detail, /assets/media | Scoped library inspection and media |
| GET /skill-packs | Versioned families and project engine recommendations |
| GET /skills, /skills/{name} | Inspect versioned skill registry (list includes pack ID) |
| GET /queue | Queue state, active/pending jobs, recent history, generation descriptors |
| GET /animation-editor/files | project_id, scope, directory, kind; bounded input browser |
| GET /animation-editor/image | project_id, path; scoped reference preview |
| GET /animation-editor/palette | project_id, path; fixed RGB palette metadata |
| POST /animation-editor/validate | project_id, spec; offline preflight and digest |
| POST /animation-editor/submit | project_id, spec, title, digest; immutable queued animation |
| POST /queue/submit | Typed job request above |
| POST /queue/reorder | ids: exact ordered list of all pending IDs |
| POST /queue/pause | Pause new claims (no cancellation) |
| POST /queue/resume | reconciled: false (default); true only after inspecting a recovery hold |
| POST /queue/{job_id}/cancel | Request cancellation |
| POST /queue/{job_id}/retry | Create a new attempt from the latest eligible attempt |
| POST /queue/{job_id}/review | decision: approve/reject, artifact_digest, notes |
| GET /queue/{job_id}/events | Attempt event history |
| GET /queue/{job_id}/log | Bounded redacted attempt log |
| GET /queue/{job_id}/media?path=… | Media in the attempt inventory |
| GET /engines | Installed, enabled, ownership and health state |
| POST /engines/{engine}/action | operation: start/stop; music or sfx |
| GET /external-queues | Trusted source snapshots and capabilities |
| POST /external-queues/{source}/action | Declared legacy/federated action or supported source review |
| GET /external-queues/{source}/candidate?job_id=… | Supported original-source playback candidate |
| GET /validation/sources | Registered validation sources |
| GET /validation/{source}/catalog | Source review catalog |
| GET /validation/{source}/detail?item=… | Exact review evidence and digest |
| POST /validation/{source}/decision | id, digest, decision, notes |
| GET /validation/{source}/report?item=…&path=…&digest=… | Report belonging to current evidence |
| GET /validation-media?path=…&sha256=… | Hash-verified shared-output media |
| GET /validation/{source}/operations | Diagnostic snapshot with redacted logs |

Project engine values: `generic`, `godot`, `unity`, `unreal`, `phaser`,
`gamemaker`, `renpy`, `custom`. The choice controls UI recommendations and Godot publication eligibility,
not queue dispatch or automatic skill installation.

For bodyless POSTs send the local header; for Resume use an explicit JSON
body such as `{"reconciled":false}`. Queue reorder requires the full
current pending ID set; on 409 refresh before retrying. 422 means invalid
input, 403 means request guard failure, 404 means missing resource; 409
usually indicates conflicting state or adapter rejection. Error detail
can be a string or validation structure. Do not retry an ambiguous
submission blindly: there is no public client idempotency key.

The queue response contains `queue.paused`, `queue.hold`, heartbeat,
worker message and `jobs`. Each listing row includes status, attempt,
lineage, parent ID, parameters, artifact digest and a `generation`
descriptor when enriched: engine, engine_label, asset_type, asset_label,
certainty. Actual engine is reported where source telemetry supports it;
planned/last-known/unconfirmed labels are not guarantees. Mutation
responses need not include enrichment; refresh GET /queue.

Direct work moves from queued to running, then review, failed, cancelled
or interrupted. Running cancellation passes through cancel_requested.
Review becomes approved or rejected. Imported production actions may
also end completed, blocked or superseded; completed means the action
finished, not that its asset is approved or published. Production review
decisions use the native source ledger, not the direct job's review API.

## Trusted production adapters

Register scripts locally under `.studio/adapters/` with
`.studio/external-queues.json`. No browser endpoint installs adapters.
Only use scripts trusted by the machine owner: they run with local
process permissions. Example registration (illustrative, not a bundled
working project adapter):

```json
[
  {
    "id": "example-production",
    "name": "Example project production",
    "adapter": "example-production.py",
    "unified": true,
    "project_id": 1,
    "project_name": "Example project",
    "actions": ["review"],
    "validation_adapter": "example-validation.py"
  }
]
```

For a new unified source, the operator must provide both scripts,
configure real project paths and disable any autonomous scheduler.
A source without `validation_adapter` can still provide a snapshot.
Register only capabilities the script implements; the validation
adapter is independent of the optional older source action interface.

Snapshot invocation is the registered Python script with no arguments;
it prints a JSON object. Fields include mode, running, resume, rows,
token, and optional manifest/loaded_manifest. Rows include id, group,
status, lane, actions, detail, owner, generation_engine, actual_engine,
planned_engine, asset_type, provider_job_id and work_key where applicable.
Only pending Queued/Owner actions rows with a valid 64-hex-character
work key import into unified dispatch. Use a stable key derived from
the exact job and its revision/decision identity; do not vary it on
each polling timestamp. Source snapshots are bounded to 2,000 rows;
unified import rejects a truncated catalog. An unavailable source
blocks dispatch rather than pretending that it is empty.

The importer creates a stable lineage from source ID, job ID and work
key. It retains historical attempts and cancellation tombstones.
Repeated imports do not duplicate work. A changed source identity
supersedes a no-longer-eligible queued row when the controller is not
running, then imports the new identity. Reordering the global queue
does not bypass source dependencies or technical gates.

The unified worker invokes the registered adapter as:

```text
python <adapter> execute <request-file>
```

The JSON request file has job_id, work_key and attempt_dir. Validate
identity, current source eligibility, prerequisite approvals and
revision constraints before performing one action only. Acquire the
source controller lock; the studio already holds the shared dispatch
lease. Use the existing GPU scheduler in the tool layer (avoid
double-locking a client that already schedules internally). Do not
start a source scheduling loop. Preserve immutable source revisions,
technical/semantic reports, owner ledger and attempt counters. Write
`production-result.json` into attempt_dir with status (completed,
failed, blocked, cancelled, superseded or interrupted) and message.
Exit normally only after a confirmed result. An absent or ambiguous
result causes recovery hold. A `cancel-request` marker in attempt_dir
signals cancellation; stop only the provider job identified by a
matching durable receipt, or drain safely. Never reuse failed revision
directories.

Non-unified adapters may opt into pause/resume/reorder/hold/release,
cancel_active and review actions. The action invocation is
`python <adapter> action`, JSON on stdin, JSON result with ok and
message/error. Capability allowlisting, snapshot-token checks,
source locks and dependency-safe phases remain necessary. Unified
sources use the SQLite queue for dispatch controls. The old source candidate/action interface remains compatibility support.
Sources with an integrated validation adapter must use the structured
validation protocol for review decisions.

## Validation adapters

The registered validation script receives a JSON request on stdin
(no extra command-line arguments). It returns JSON with `ok: true`
or `ok: false, error: ...`. Supported operations:

- catalog: return items, each with id, title, kind, group, status,
  revision, owner, note, reviewable and has_evidence.
- detail: accept id; return item with those fields, assets, digest,
  review_mode, summary, metadata and history. Assets have path
  relative to shared outputs, label, role and SHA-256. JSON reports
  are identified by role report. A detail response must bind the
  exact reviewed revision/evidence and never accept arbitrary paths
  from the caller.
- decision: accept id, digest, approve/reject decision and notes.
  Revalidate exact bytes and candidate eligibility,
  then delegate to the native ledger. Return a message. Rejections
  should carry actionable correction feedback. Never approve a
  technical failure by bypassing its gate.
- operations: return operations with bounded, redacted diagnostic logs.

The API checks safe paths and evidence digests, and displays reports
as text. The adapter owns source-specific decision eligibility and correctness.
There is no owner PIN in the integrated localhost workflow.
Use one shared native ledger; do not create a second owner approval
record for the same revision. Pose adoption must coordinate with
dispatch/controller locks. Classify ambient effects as in-game
validation with no isolated-layer decision. Keep adapter bindings
game-specific and out of the portable repository.

See [operations](OPERATIONS.md) before integrating or restoring a
production controller.


## Coverage registry

Requirement fields: `id`, `title`, optional `character`, `scene`, `priority`
(P0–P3), `disposition` (required/optional/deferred/obsolete/unassessed), `note`,
`source`, `job_id`, `studio_lineage`, `manifests` (project-relative JSON paths),
`probes` (objects containing project-relative `path` and literal `contains`).
Use a source/job pair or direct studio lineage, not both. Unmapped requirements
are not proof of missing assets. No generated asset or queue order is modified.
Playtest POST requires `id`, current report `digest`, and a specific `note`
from an actual operator playtest. Changed evidence invalidates old observations.

An optional local `coverage_adapter` script is registered alongside the existing
source in `.studio/external-queues.json`, with `coverage_project_root` equal to
the canonical registered project root and matching `project_id`. The script
receives `{ "project_root": "..." }` on stdin and prints a JSON object with
`jobs` keyed by source job ID, each containing `kind` (animation or other),
`status`, `decision` and optional `review_hash`. It must be read-only and must
not start the controller. Missing source evidence is reported separately.
Project-specific requirement mappings and seed scripts are local configuration.


## Godot publication contract

Both endpoints require a registered Godot profile and an existing project.godot.
source=studio refers to an approved direct attempt ID and artifact digest.
For production use the registered source ID, item ID and current validation
detail digest. The source registration must bind publishing_project_root and
project_id to the selected project. Its validation adapter supports
publish_evidence with id and digest; it returns ok, folder, review and family
after revalidating exact native approval and complete technical family checks.
Source files must stay under shared outputs. No client-supplied filesystem
paths, patches or commands are accepted. The publisher generates standalone
SpriteFrames or uses a local, revision-pinned mapping. The apply payload adds
plan_digest from preview. A stale source or target returns a conflict.
A successful response includes status, details, file hashes and receipt path;
coverage is reconciled separately. The local operator owns mappings and
backup restoration. Other engines are rejected at the API, not only in the UI.


## Animation editor contract

The editor uses the existing registered animation schema and the installed
sprite-processor environment for offline CPU checks. Validate accepts the
project ID (null for shared) and spec object, returns digest, inputs with
hashes, generated prompt, engine, palette size, input dimensions and warnings.
Submit requires the same spec and digest plus title. It repeats validation
on staged input copies and submits via Store.submit; the worker sees the
same immutable spec_path contract as existing JSON submissions. Source
paths must resolve within project or shared outputs. The editor restricts
custom QA, matte, continuity and crop extensions; advanced JSON submissions
retain their existing contract. No arbitrary commands or provider calls are
accepted by the editor. Provider fit and live preset availability are checked
at dispatch.

## Character and style library contract

All endpoints are project-scoped. Create-style body: id, revision, name,
authority, description, optional motion_standard, transition_standard, palette
and activate (default false). Create-character body: id, revision, name,
authority, description, identity_constraints, mirroring (restricted/allowed/
unknown), mirror_note, optional style_id plus exact style_revision, optional
palette, poses and activate. A palette has path, optional expected sha256,
maturity (approved/reference_derived/provisional) and note. Each pose has id,
label, direction, path, optional expected sha256, status (approved/provisional),
evidence and registration: width, height, anchor_type, x, y, scale, auto_fit,
fps and columns. The approved status and authority are operator attestations;
the server checks bytes/geometry, not artistic approval.

Input paths follow the existing project/shared-output policy. Creation
copies assets to project-scoped library snapshot directories; duplicate
revision IDs are rejected. Activation takes kind (character/style), id,
revision, digest and expected_current (null when no current revision).
No revision is overwritten. Catalog returns characters/styles including
active, healthy, digest, source_path, snapshot path and SHA-256, palette
swatches and exact pinned style digest.

The animation schema optionally includes character_library:
id, revision, digest, start_pose, and end_pose when an end image is used.
The server verifies project, current character revision, approved pose IDs,
orientation, palette and reference hashes at editor validation and queue
admission, including existing JSON submissions. The immutable job spec
preserves this provenance. The field establishes selected reference identity,
not final motion quality, canonical geometry after overrides, or in-game
dependency certification. Coverage report adds library_characters and
library_character on matching rows; prior coverage evidence digest and
playtest status are not changed by current-library association alone.

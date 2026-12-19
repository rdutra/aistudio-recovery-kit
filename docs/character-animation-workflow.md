# Character animation: from reference image to playable asset

Operator runbook — verified against the Control Center and renderer sources on 2026-12-16.
Applies to any registered project. For project-specific visual rules, registration,
asset bindings and test commands, also read the game's own animation guide.

## Guided interface

Open **Animation guide** in the Control Center sidebar and select a registered
project. Work through the six steps, opening the linked workspaces and checking
each step when complete. The guide remembers its checklist per project in
this browser. Return to Animation guide from the sidebar after each workspace.
The checks are personal progress markers and do not approve, publish or bind
assets. Choose the motion method in step 3 to open the rig or video editor.
Rig preparation and gameplay binding may require separate authoring, as
explained below.

## 1. Prepare the job

1. Open AIStudio at http://127.0.0.1:8420 (from `~/AIStudio`, run
   `./studio.sh start` and `./studio.sh open` if needed).
2. Select the actual game in the project picker. In **Advanced tools → Projects**,
   register its root and engine if not already registered; for Godot select Godot
   and use an asset root inside the project. Do not use Shared studio for a
   project-owned asset.
3. Inspect **Characters**, **Animations → Library**, and **Animations → Game
   requirements** before generating. Reuse healthy approved assets and record the
   missing character/motion/direction requirement. Coverage is a requirement and
   evidence registry, not a generation queue.
4. Define the brief: character ID and exact design revision, source/target poses,
   action and view, initial/final states, loop versus one-shot, registration,
   desired FPS/duration, movement/foot contacts, prop ownership and target scene(s).
   Identify any existing exact endpoint that must be reused.
5. Check **Advanced tools → Pipeline settings**, the queue state, available
   providers and memory. Coordinate with the operator before resuming a paused
   queue; never bypass the scheduler or start overlapping GPU work.

## 2. Generate or reuse the reference artwork

Skip generation when the current approved canonical pose already meets the
brief. Never regenerate an exact previous endpoint for a chained action.

- In **Jobs → Submit generation**, select Image, set a descriptive title, prompt,
  aspect and seed; optionally provide the current approved reference. Input paths
  must be absolute or start with `~/` and lie in the project or studio outputs.
  Phosphene FLUX 3 Klein is the local image backend. Inspect its live presets
  and memory/caching status; small presets (e.g. 9:16s) are appropriate to the
  current 24 GB Mac. Do not assume a model/preset is available.
- Prompt for the project's exact style, full-body framing, specific orthographic
  or fixed view, consistent silhouette, proportions, outfit, accessories and
  palette, a readable neutral pose and a clean flat background. Avoid shadows,
  text, perspective/camera drift and cropping hands/feet. For a new character,
  approve the design first, then derive front/back/side views one at a time
  from that design. Generate seated or interaction poses only as required.
- Choose Add to queue. The worker checks resources; wait for the actual
  completed image and inspect it in **Jobs** / **Advanced tools → Legacy review
  & diagnostics**. Preserve the original PNG, provenance (prompt, seed, model,
  reference, receipt and sidecar), attempt ID and review record. A successful
  image job is not necessarily an approved pose.
- Remove background deterministically; prepare lossless RGBA, binary alpha with
  transparent RGB zeroed, no green edges or stray pixels. Register into
  consistent-size cells with the same character scale and ground anchor; retain
  fixed RGB palette and source files. Inspect all viewpoints together at target
  display size, verify handedness, bag/strap side, clothing and silhouette.
  Approve the exact prepared pose, not just the raw concept. Obtain actual owner
  approval for new designs/poses; mark uncertain poses provisional.
- In **Characters**, create/select the pinned **Styles** revision, then save
  a character revision with stable ID, approved registered pose files, pose
  evidence/authority, direction, dimensions, anchor, palette, scale, FPS,
  atlas columns and mirroring rules. Activate only the authorized revision.
  Saved references are copied and hashed; changing a pose creates a new
  revision and needs new evidence. A library activation does not update installed
  Godot art or cancel historical work.

Image tool specifics: [generate-game-art skill](../skills/generate-game-art/SKILL.md).
For model licenses, check the actual installed model terms before shipping.

## 3. Select an authoring backend

| Need | Recommended starting point |
| --- | --- |
| Repeatable walking, idle, talking, typing, sitting or simple interactions on flat illustrated characters | Weighted 2D rig, reusable by view |
| Large perspective changes, complex acting, difficult foreshortening | H3 start/end keyframes or LTX I2V when project policy permits; alternatively authored intermediate poses |
| Already approved clip with correct design and handoffs | Reuse; do not regenerate |
| Cinematic | Separate cinematic/video workflow (not a registered sprite-motion family) |

Both character animation routes can export compatible RGBA atlases. They can
coexist in one character and scene. The **Rigged character animations** switch
is a per-project production-routing policy, not a Godot playback switch:
enabled holds new automatic video character motion/corrections in rig authoring
until mapped; disabled restores eligible video routing. Direct authored CPU
rig clips remain a separate submission route. With rig-only policy enabled,
do not submit video character motion as a workaround. Per-animation automatic
backend selection is not implemented by that global switch. Never change it
silently, and never infer that flipping it retires an approved asset.

## 4A. Rigged animation (deterministic CPU)

**Rig preparation (once per character/design revision and view):**

- Reuse a matching reviewed layered rig if available. Otherwise prepare layers
  from the canonical pose: torso, head, upper/lower limbs, hands/feet, face and
  accessories; reconstruct hidden surfaces where joints bend. Establish bones,
  rest joints, pivots, draw order and character-specific anchor.
- Use continuous weighted limb meshes (schema 1.1) across articulated joints;
  normalized weights, full rest-pixel coverage and valid triangles. Keep rigid
  props/non-articulating layers separate; never leave detached straps, seam
  gaps, or transparent holes. Follow the [rig format and renderer guide](../tools/rig-animation/README.md).
  Author separate front/back/side rigs; mirror only when approved asymmetry
  permits. Mesh creation/weight painting and hidden-art reconstruction are
  still separate authoring tasks: the browser does not automatically rig a
  flat image or synthesize a new natural motion.
- Author an initial clip JSON linked to the rig, palette, approved pose and
  exact endpoints so the editor can load it. Use a unique revision and keep
  all referenced files in the approved input scope. Preserve editable rig,
  layers, clip and source reference together.

**Motion authoring in the Control Center:**

1. **Animations → Create & edit → Rigged animation (CPU, reusable artwork)**.
   Choose Character, Direction, Starting motion, enter a New animation name,
   then **Create editable draft**. Or load an exact authored clip JSON under
   Advanced. Verify the revision matches the active design; templates are
   starting points, not approvals for new actions.
2. Scrub the timeline, select bones or drag joints; shift-drag translation-enabled
   joints, use the root for translation. Set rotation/offsets, action, FPS,
   duration and loop. Toggle Skeleton/Mesh to inspect geometry, edit keyframes
   and Play to preview. Contacts/endpoint constraints inherited from a template
   must remain meaningful; contact retiming may require external clip editing.
3. For loops, virtual last key equals the first and is not exported. For
   one-shots, finish at the intended next-state pose. Walk in place with
   foot-contact tracks, sensible joint bending, cadence and displacement;
   synchronize game movement later. Define seated pelvis height and support;
   animate the chair separately unless a composite was expressly intended.
4. **Save draft** preserves an editable revision without rendering. **Render
   for review** saves/submits a CPU attempt. Alternatively submit an existing
   clip JSON in Jobs as **Rigged animation · CPU clip**. The immutable job
   inputs include the rig, artwork, palette and endpoint files. Do not submit
   duplicate attempts for the same saved draft. CPU jobs use the shared
   dispatch lease and resource checks, not Phosphene video inference.
5. Inspect completion in Jobs and rendered evidence (actual atlas, GIF,
   contact sheet, endpoints, manifest and QC report). For project production
   tasks, an explicit valid `rig_clips` mapping can route a deferred-for-rig
   authoring requirement to the matching CPU candidate; see the [operator
   guide](../web/README.md#cpu-rig-rendering). Missing mappings do not
   magically generate clips.

Optional developer preflight (from `~/AIStudio`; not a queue submission):
```sh
tools/sprite-processor/.venv/bin/python tools/rig-animation/render_rig_animation.py \
  /absolute/path/to/clip.json --dry-run
```

## 4B. Video-generated 2D animation (Phosphene H3/LTX)

1. Confirm video character generation is permitted by current project policy.
   Open **Animations → Create & edit → Video generation (advanced) → Open video
   authoring** (also **Advanced tools → Video authoring**).
2. Choose a template (idle, walk, seated typing, dialogue, turn, sit/stand,
   interaction, transition/composite). Select the current character and
   approved start/end poses, then **Apply canonical references**. For chained
   states, use the exact previously approved endpoint file, not a recreation.
3. Set character/action ID, direction, loop/one-shot, intended path, fixed
   camera and scale, palette, prop ownership, common cell/anchor, sampling
   FPS, playback FPS and atlas columns. Describe the needed motion without
   changing clothing, identity or camera. Use in-place motion when Godot
   controls world travel.
4. **H3:** registered start/end keyframes sharing the same dimensions and
   anchor, identical reference endpoints for loops. **LTX I2V:** approved
   starting image; endpoint is not guaranteed. Check live engine capabilities
   and memory; prefer the appropriate supported quality preset. Both can
   drift; keyframe conditioning is not exact endpoint proof.
5. **Validate specification** checks the schema and files, shows the prompt
   and produces a validation digest. Review the result, then **Add to queue**.
   Advanced submission uses a validated JSON spec (kind animation), not a raw
   cinematic video. Do not resume or retry without regard to the queue.
6. The worker prepares the source on chroma, sends the render via the shared
   GPU scheduler, retains raw video/receipts and runs sprite processing:
   remove chroma, sample frames, register once per clip, quantize to the
   approved palette, preserve alpha, export row-major RGBA atlas(s), generate
   diagnostics and technical QA. Inspect actual decoded endpoints, loop seam
   and silhouettes. Do not repair drift by resizing each frame or concealing
   incompatible endpoints. Registered motion-family finalization can produce
   start/loop/stop or other linked clips with exact handoffs; a direct video
   authoring submission does not automatically finalize that family.
7. Corrections are new revisions with explicit feedback. Respect the
   project's QA/semantic review settings and bounded retry policy; a disabled
   or unavailable semantic validator is not semantic PASS.

See [registered animation tool](../tools/game-animation/README.md),
[video-to-sprite notes](phosphene-sprite-pipeline-v0.1.md), and
[animation transitions](../tools/sprite-processor/ANIMATION_TRANSITIONS.md).
Use managed Jobs for normal work. Standalone GPU CLI is only for deliberate
operator-coordinated work after queue pause/drain and idle verification.

## 5. Review and approve the exact rendered candidate

- Rig: **Animations → Review**, default Awaiting review; use the history
  filters for rejected/approved attempts. Video and project production
  families: **Advanced tools → Legacy review & diagnostics** / Jobs.
- Read technical QC, compare approved reference and exact endpoints, watch
  the real rendered playback (not just editor preview) at normal speed and
  gameplay scale. Inspect alpha on contrasting backgrounds, absence of
  detached pixels, consistent face/clothes/handedness, no joint separation,
  natural motion, ground contact, prop/occlusion, timing, loop seam and
  chained endpoints. Review diagnostics for affected frames.
- Make an explicit digest-bound owner decision. Technical PASS is not visual
  approval. Reject with a concrete action/frame/view note; fix the underlying
  rig/source/spec, save a fresh revision, render and review again. A rejected
  rig is corrected via its editable draft, not endlessly requeued unchanged.
  Do not publish a candidate with unresolved blockers or treat a user
  review request as approval. Source production approvals and Studio direct
  approvals are separate ledgers; record the actual authority and scope.
- Keep approval, exact atlas hashes, provenance, manifest, QC and editable
  source. Reviewed does not mean installed, and installed does not mean
  visually validated in the scene.

## 6. Export and integrate into Godot (separate explicit step)

For an approved direct rig, open **Animations → Approved exports**; for a
complete approved production family or eligible direct video candidate, open
Legacy review & diagnostics. Select the Godot project and exact digest,
**Preview publication** then **Publish to project** with authorization.
Respect file hash/conflict checks; receipts and replaced originals are kept
in `.studio/publications/`. Avoid concurrent writes.

- Mapped registered production-family publications can generate/update
  SpriteFrames and explicitly configured bindings. Unmapped complete
  families export standalone SpriteFrames under the configured asset root.
- Direct Studio export is **media only**, even for a rig or registered
  animation attempt. Use the lossless RGBA sheet, not green/chroma, GIF or
  source MP4, for sprite gameplay. Preserve manifest and QC/review evidence
  from the approved original bundle (they are not all copied by media export).
  Construct a native SpriteFrames resource or update the existing atlas
  player with the manifest's row-major frame regions, FPS, frame count,
  loop flag and anchor. Use exact approved bytes. Do not assume export
  created a scene binding.
- Checked game integration: load the new resource in the existing actor
  controller or scene; keep animation IDs used by gameplay; route movement
  and state transitions; align anchor, scale, draw depth and props; preserve
  existing approved fallback until its replacement works. No model runtime
  dependency is needed for baked atlases.

## 7. Validate, reconcile and finish

Run the target game's import/regression tests. In a graphical playtest,
check each view, start/stop and direction switches, diagonal motion, timing,
seat height, chair/desk/board layering, dialogue handoffs, repeated actions,
cancellation and every scene using the actor. Check the actual displayed
atlas and playback speed. Do not move surrounding environment art just to
make an animation fit unless separately authorized.

Open **Animations → Game requirements** (Animation coverage), reconcile the
current library revision, installed asset/manifest hash, requirements,
runtime bindings and actual playtest evidence. Record missing/failed
requirements honestly. Coverage is not an approval or queue mutation.

Done means: approved reference and exact clip revision, QC and owner review
recorded, published RGBA and metadata, correct Godot binding, graphical
playtest and relevant automated checks recorded, source retained, coverage
and game asset registry updated. Retire superseded variants only after
checking all dependencies, approvals and restoration needs. Do not erase
history, unrelated clips or current inputs.

## Detailed references

- [Quickstart](../QUICKSTART.md) · [Control Center](../web/README.md) ·
  [API](../web/API.md) · [Operations](../web/OPERATIONS.md)
- [Rig renderer / input format](../tools/rig-animation/README.md)
- [Registered video motion](../tools/game-animation/README.md)
- [Art generation skill](../skills/generate-game-art/SKILL.md) ·
  [Animation skill](../skills/generate-game-animation/SKILL.md)

## Production wizard and corrections

Open **Production wizard** in the Control Center. Select the project in the
header, then generate a reference or choose an existing attempt. Reject a
candidate with specific feedback, edit the prompt and seed, and queue a
corrected revision. The previous attempt and its reference remain preserved.
Jobs also provides a **Correct in wizard** shortcut.

After approving an image, select video or weighted-rig authoring. Video
authoring receives the approved starting image and still requires a palette,
motion settings and validation before queueing. Rig authoring opens the
reference for comparison and reuses a matching authored rig and motion.
Import a flat image or choose an approved image to generate a front-facing
rig draft. Review its mask, joints, layers and motion before rendering.
Occluded surfaces and larger poses may require additional artwork.

Rejected registered animations reopen an editable video specification.
Rejected rigs open their saved editable clip when available in the selected
project. Queueing the corrected motion links the new attempt to its prior
review. Review and publication remain explicit steps. Project routing policy
still applies to video submissions.

## Shared image art direction

In Production wizard, select the project and use Project art direction to add guidelines or select a saved style. Load a project Markdown document for editing or paste the relevant guidance. An optional style image is used when no character reference is supplied. New studio image jobs pin the selected revision and reference at submission. Registered production jobs receive the current guidance at dispatch, including FLUX and the ChatGPT pose fallback. Standalone FLUX jobs can use --project-id ID to load the same guidance. Other external tools must explicitly pass the guidance. Guidance influences prompts and does not guarantee visual compliance. Review generated candidates before approval.

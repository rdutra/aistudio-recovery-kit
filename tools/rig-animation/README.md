# Unified deterministic 2D rig animation (v1.1)

Use this CPU-only backend for simplified flat-shaded, vector-like or modular characters. It complements, rather than replaces, the Phosphene video-to-sprite backend in `../game-animation/`. It never invokes a model, GPU scheduler, network service or publishing operation.

## Routing policy

| Motion | Simplified character default | Alternative |
|---|---|---|
| Directional walking/running | Authored skeletal gait and reusable directional rigs | Authored complete sprite frames if perspective or silhouette changes cannot be represented by cutouts |
| Idle, breathing, typing, simple talking | Rigged limbs, restrained torso motion, authored face/hand variants | Frame-by-frame authored sprites |
| Sitting/standing | Rigged one-shot, explicit pelvis/foot/seat anchors and separate chair | Authored pose sequence if foreshortening/occlusion demands it |
| Large body turn or complex acting | Authored intermediate views or discrete pose variants, then reviewed transition | H3 start/end keyframes or LTX only when appropriate, with the existing review gates |
| Cinematic or highly textured art | Existing video/image pipeline | Explicit artist-directed alternatives |

For simplified assets, never start by asking I2V to invent a walk cycle from a standing image. A rejected gait is not repaired by changing seeds indefinitely. Model-generated art can be a candidate source for missing parts or poses, but it must be reviewed before use. Do not replace the approved face or reinterpret the graphic style.

## Input contract

Separate **rig authoring** (once per character/view) from **clip authoring** (reusable joint motion). The renderer does not automatically segment a flat turnaround, reconstruct hidden limbs, solve inverse kinematics, synthesize poses, or determine whether a gait looks natural. Prepare and visually approve the layered artwork first. Use explicit per-view rigs rather than pretending a 2D side rig can rotate into a front view. Mirror only when character asymmetry permits it. Keep one reference scale and ground anchor across directional rigs. The scene/engine handles travel, perspective scale, lighting, furniture and occlusion.

Rig JSON (paths relative to this file; absolute paths accepted):
```json
{
  "schema_version": "1.0",
  "character": "example",
  "direction": "right",
  "canvas": [384,576],
  "anchor": [192,521],
  "root_origin": [192,290],
  "palette": "palette.json",
  "references": ["approved_right.png"],
  "prop_ownership": "character_only; chair and desk are scene layers",
  "bones": [
    {"id":"pelvis","joint":[0,0]},
    {"id":"thigh","parent":"pelvis","joint":[0,0],"angle_limits":[-50,50]},
    {"id":"shin","parent":"thigh","joint":[0,105],"angle_limits":[-110,10]}
  ],
  "parts": [
    {"id":"torso","bone":"pelvis","image":"torso.png","pivot":[50,150],"z":2},
    {"id":"thigh","bone":"thigh","image":"thigh.png","pivot":[25,12],"z":1},
    {"id":"shin","bone":"shin","image":"shin.png","pivot":[20,10],"z":1}
  ]
}
```
This is illustrative, not a complete anatomy rig. Each parent precedes its children; the joint location is relative to the parent bone's coordinate system. The PNG pivot is the bone origin in local part pixels. Positive rotation is clockwise on the y-down canvas. Art is assembled in ascending z order (stable declaration order for ties). Parts must be binary-alpha RGBA with zero transparent RGB, exact palette colors, no chroma foreground. The palette JSON contains a `colors` array of RGB triplets. There is no per-frame resize or adaptive recoloring. Nonroot translation is disallowed unless `allow_translation: true` is intentionally specified (e.g. a sliding accessory); don't use it to separate limb joints. Optional angle limits constrain authored rotations. Rest rotation defaults to zero.

Clip JSON:
```json
{
  "schema_version":"1.0",
  "id":"idle_right",
  "revision":"r001",
  "rig":"rig.json",
  "action":"idle",
  "fps":12,
  "frame_count":8,
  "columns":8,
  "loop":true,
  "keyframes":[
    {"frame":0,"bones":{"pelvis":{},"thigh":{},"shin":{}}},
    {"frame":4,"bones":{"pelvis":{"angle":1},"thigh":{},"shin":{}}},
    {"frame":8,"bones":{"pelvis":{},"thigh":{},"shin":{}}}
  ]
}
```
Every key specifies every bone; angle and offset default to zero. Poses interpolate linearly. A loop has a virtual terminal key at frame_count identical to frame 0; it is not exported. A one-shot ends at frame_count-1. `previous_endpoint` and `expected_endpoint` optionally specify exact RGBA frame files to compare. A mismatch fails rather than silently redrawing the boundary.

### Walking gate

Author contact, down, passing and up poses, then the opposite half-cycle. Maintain plausible stride length and short low steps; both knees flex in the proper direction, opposite arms swing subtly, no lateral kicks, crossed legs or hopping. Inspect at gameplay scale and actual playback speed. Every walking clip must loop and supply explicit contact tracks for both feet, covering every frame with at least one support. Example contact entry:
```json
{"bone":"foot_left","point":[0,12],"start":0,"end":5,"ground_y":521,"x_per_frame":-4,"tolerance_px":1.5}
```
Point is local to the bone; the renderer tests transformed y against the ground and consecutive x movement against the declared root-relative ground speed. For front/back views x_per_frame is commonly zero; projected stride depth must be visually reviewed. This is a numerical constraint checker, not an IK solver or proof of biomechanics. Match engine travel speed to authored stride and playback rate; use additional engine tests for foot sliding. For seating, optional contact tracks may also constrain a pelvis/seat point or prop marker. Sitting/standing transitions are nonlooping; a chair remains independent unless an explicit composite is intended.

## Run

From `~/AIStudio`:
```sh
tools/sprite-processor/.venv/bin/python tools/rig-animation/render_rig_animation.py path/to/clip.json --dry-run
tools/sprite-processor/.venv/bin/python tools/rig-animation/render_rig_animation.py path/to/clip.json --output-root outputs/rig-animations
```
No new dependencies beyond existing Pillow, NumPy and OpenCV. For a runnable synthetic example:
```sh
tools/sprite-processor/.venv/bin/python tools/rig-animation/examples/create_synthetic_demo.py outputs/rig-demo-input
tools/sprite-processor/.venv/bin/python tools/rig-animation/render_rig_animation.py outputs/rig-demo-input/clip.json
tools/sprite-processor/.venv/bin/python -m unittest discover -s tools/rig-animation/tests -v
```
The synthetic example is a technical fixture, not an actual walk asset.

## Output and review

New immutable revision: `outputs/rig-animations/<character>/<clip>/<revision>/`. Contains fixed-size row-major RGBA/chroma sheets, first/last PNGs, GIF preview, dark contact sheet, input snapshots and SHA256s, manifest and QC report. RGBA is the production import candidate; chroma and GIF are diagnostics. Exit 0 means technical checks passed (or dry run), 1 means technical failure with diagnostics, 2 means invalid input. Visual status always remains REVIEW_REQUIRED; production approval always false. A blocked gait must not be published. Check silhouette, hidden-part art, feet, motion, depth and handoffs manually, then test in the target Godot scene. No direct Godot import or Skeleton2D export exists yet. Runtime can use the same AnimatedSprite2D atlas contract as the video pipeline.

Known limits: fixed layer order per rig, no perspective deformation, generic IK solver, automatic rig extraction, angle easing, pose-dependent sprite variants or animation retargeting yet. Author separate rigs/poses or use the other backend for these cases. This version is a renderer and validator, not a library of approved production animations.

## Unified mesh attachments (schema 1.1)

Existing v1.0 rigs and clips are accepted unchanged. A v1.1 rig uses the same bones, canvas, anchor, part order and clip keyframes. Each part may optionally contain a mesh; rigid attachments omit it. A mesh stores image-space vertices and normalized weights to up to four existing bones, plus indexed triangles. Vertex coordinates are measured from the source PNG top-left. Bind-space is calculated from the part pivot and the skeleton's authored rest pose. At playback, each vertex is transformed by the weighted pose-to-bind bone matrices. Example:

```json
{"id":"sleeve","bone":"upperarm","image":"sleeve.png","pivot":[20,10],"z":3,"mesh":{"vertices":[{"xy":[0,0],"weights":{"upperarm":1}},{"xy":[40,0],"weights":{"upperarm":1}},{"xy":[0,100],"weights":{"forearm":0.75,"upperarm":0.25}},{"xy":[40,100],"weights":{"forearm":1}}],"triangles":[[0,1,2],[1,3,2]]}}
```

The renderer rejects invalid normalized weights, invalid/degenerate/duplicate triangles, missing rest-pose pixel coverage, and posed triangle foldover or out-of-canvas vertices. Nearest-neighbor texture sampling preserves binary alpha and palette constraints. It does not yet prove global self-intersection absence, natural motion, or seam quality. Visual review remains mandatory. Browser canvas previews share the weighted bone math; final CPU render is authoritative (browser triangle edge rasterization may differ). Mesh editing/weight painting, generic IK, native Godot mesh resource export and full migration of the game-specific Linda animations are separate.

A non-production Linda r005 standing-right gesture candidate can be created using `examples/import_linda_weighted.py`. This reuses the game generator's segmentation and smooth joint weights, but does not execute its top-level generator or change game assets. Existing game animation approvals are not transferred.

### Layered character motion and quality contracts
Schema 1.1 poses can set a bone's `visible` boolean, sampled discretely at keyframes and inherited by child bones. This supports facial replacement sprites; original v1.0 clips are unchanged. The optional clip `motion_quality` contract checks peak changed pixels at an authored display scale, protected pixel rectangles, minimum joint excursions and visible/hidden frame counts. These are character/action-specific diagnostic thresholds, not proof of natural motion. A repeating dark-background game-scale GIF is emitted for review. The receptionist layered r003 example follows Linda's isolated upper-arm/forearm/wrist skinning structure, separates torso/head and facial artwork, and locks hip/leg pixels. Preserve owner review before publication.

## Mandatory articulated-character mesh standard

Use Linda as the visual benchmark. Author continuous weighted meshes across elbows, knees, wrists and ankles for articulated characters. Rigid cutout limb chains are legacy and must not be submitted as new animation work. Preserve historical revisions. Validate normalized weights, mesh folding, detached silhouette pixels, palette, contacts and playback before owner review. Rigid props and non-articulating layers remain permitted. Technical PASS is not visual approval.


## Automatic front rig proposals

In **Production wizard**, select an approved front-facing image or import an existing flat image,
choose **Rigged animation**, and prepare the automatic rig. Adjust the
proposed joint markers and choose trousers or skirt. The builder creates a
new editable draft with a skeleton, continuous weighted arm and leg meshes,
a fixed palette, a registered reference and a subtle idle clip. The rig
editor opens the draft for inspection and rendering.

The extractor supports transparent, green-screen and plain-background images.
Inspect and correct the foreground mask when needed. Green clothing can be
removed by the chroma key. The split uses visible pixels and cannot reconstruct
occluded anatomy or garment surfaces. Inspect joint placement, layer seams,
motion and identity at gameplay scale. Large poses may need painted
underlayers or separate views. The draft remains unapproved.

CLI from the studio root

    tools/sprite-processor/.venv/bin/python tools/rig-animation/auto_rig_front.py analyze SOURCE.png
    tools/sprite-processor/.venv/bin/python tools/rig-animation/auto_rig_front.py build SOURCE.png --output NEW_DIRECTORY --character character_id --garment skirt
    tools/sprite-processor/.venv/bin/python tools/rig-animation/render_rig_animation.py NEW_DIRECTORY/idle.json --dry-run

Pass --landmarks POINTS.json to use adjusted source-image coordinates.

Pass --mask MASK.png to use a corrected grayscale mask at source resolution. White pixels are kept.

### Occlusion repair
Flat-image auto-rigs conservatively reconstruct hidden torso pixels where the
arm overlaps the inferred body contour. This uses existing palette swatches;
it cannot know the true hidden garment design. In Animations > Create & edit,
open a saved clip and select **Repair hidden torso artwork**. Suggest pixels,
sample existing colors, paint or erase at pixel resolution, then save an
immutable repaired rig revision. Stress-test saved artwork at shoulder and elbow
limits; inspect for exposed gaps and seams before rendering/visual approval.
The diagnostic counts enclosed transparent pixels but is not an artistic
quality gate. Existing reviewed rigs and source images are never modified.

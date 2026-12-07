# The Third Interface — Phosphene video-to-sprite pipeline

**Version:** 0.1 (2026-12-04)  
**Status:** Working production specification; implementation and automated quality thresholds require validation.  
**Audience:** Codex / automated asset-processing agents, artists and Godot integration.  
**Scope:** Character animations for the cinematic pixel-art adventure game. This is not a claim that Phosphene supports every proposed configuration option.

## 1. Goal and non-negotiable constraints

Convert image-to-video clips into consistent, registered, reusable sprite sheets. Treat the generated video as source motion, not authoritative character art. The approved character turnaround, scene camera, palette and preceding animation endpoint are authoritative.

- Preserve adult anatomy, identity, facial structure, hairstyle, glasses if present in the approved turnaround, silhouette, clothing and distinguishing graphics.
- Maintain the fixed scene camera and intentional character scale. Perspective scaling as a character moves across the room is handled by Godot, not baked into an in-place walk cycle.
- Do not independently resize every extracted frame to its bounding box. This produces size wobble and foot sliding.
- Use discrete pixel clusters, restrained shading and nearest-neighbor sampling. Avoid photorealistic detail, smooth edges and unstable fine-grained dithering.
- Use the established muted project palette and character-specific approved accent colors. Do not allow video compression noise or chroma pixels to influence the color palette.
- Preserve the exact animation handoff: the previous state's last approved frame must match the next state's first frame in pose, scale, perspective, pixel density, color and registration. If the old endpoint is defective, a paired revision must update both assets together; never silently change only one side.
- Export both hard-alpha transparent PNG and opaque pure chroma-green PNG (`#00FF00`) versions. Verify pixel values, not merely filenames or viewer appearance.
- Never silently accept source clipping, anatomical mistakes, unstable faces, altered clothing or incompatible poses as final assets.

## 2. Source of truth and inputs

| Input | Purpose |
|---|---|
| Original Phosphene video | Motion and timing reference; retain unchanged. |
| Approved character turnaround and portrait | Identity, anatomy, garment design, scale ratios and palette. |
| Approved scene/environment and camera angle | Pose and view direction; occlusion and contact points. |
| Previous animation endpoint PNG + metadata | Exact starting state and anchor for chained animations. |
| Shared palette JSON | Fixed project base colors. `shared_palette_128.json` contains the actual 128 unique RGB swatches from the father typing asset pack. |
| Character accent palette | Versioned extensions sampled only from the approved character artwork, if needed (e.g. coworker's cosmic T-shirt). |
| Animation job configuration | ID, frame rate, state type, expected pose and direction, required crop/anchor, intended props and export dimensions. |

Reference files currently used: `Linda Front.webp`, `Linda Back.webp`, `Linda Right.webp`, `Hoja de sprites_coworker.webp`, `Retrato pixelado del padre frente al croma verde.webp`, and the approved Anthropos pixel-art environment. Keep the actual references available to the job rather than inferring their appearance from filenames. The coworker is a stocky adult with rectangular glasses, curly brown ponytail, dark cosmic-octopus T-shirt, jeans and canvas sneakers. Linda's approved character art is the visual benchmark; preserve each character's own colors, rather than recoloring everyone into Linda's clothing colors.

## 3. Prepare the starting image and generate video

1. Choose the appropriate approved pose and angle for the animation. For background coworker typing, mostly rear view; for the father at the foreground desk, three-quarter rear/side view. Match the actual workstation.
2. For a transition, extract the exact last approved frame of the preceding animation. Use the unscaled PNG (not a screenshot, GIF preview or regenerated approximation). If a combined character/prop asset must switch to a character-only asset, separate masks without changing the retained character pixels and retain the corresponding prop layer and positions. Record the crop, offset and anchor.
3. Extend canvas with pure `#00FF00` where needed to accommodate the movement (e.g. extra headroom for standing up). Do not shrink the character to make room. Include enough foot and side clearance for all poses.
4. For Phosphene, use a nearest-neighbor integer upscale of the prepared input if a higher input resolution is required. Keep the source and its upscale separately. Record the factor.
5. Prompt for a locked camera, fixed perspective, scale and lighting, preserved reference anatomy and clothing, no external props unless deliberately part of a composite, uniform green background, and one specific motion. For walking, animate in place; for a transition, state a definite endpoint and no looping. For idle/typing, request a repeatable loop and stationary chair/feet. Explicitly forbid camera zoom, reframing, shrinking, morphing, childlike proportions, color shifts and texture flicker.
6. Starting defaults: source 24 FPS and 3–5 seconds; output 12 FPS. Duration and frame rate are configurable, not fixed Phosphene requirements. Allow longer duration for complex motion and trim stationary holds if appropriate.

**Composite vs independent sprites:** workstation typing, swiveling and standing-up may use a combined character+chair sprite to preserve perspective and occlusion. Once standing, restore the independent chair sprite and switch to the registered character-only animation. No baked desk, keyboard or monitor in the isolated character unless explicitly required. A chair clipped by the video boundary is not repaired merely by padding the canvas.

## 4. Probe, decode and inspect

Use FFprobe for video stream width, height, frame rate, timestamps and duration. Decode the video stream to lossless RGB frames (FFmpeg or OpenCV, taking care of BGR/RGB order). Ignore audio. Do not use lossy JPEGs as processing intermediates. Keep the original source video and its checksum. Handle variable frame rates using timestamps rather than assuming frame indices equal time.

When the video has letterbox or pillarbox bars, inspect representative frames and record an explicit `source_crop` rectangle in decoded-video pixels. For paired uniform near-black bars, the processor can deterministically detect the crop from the first decoded frame; it records the resolved rectangle and applies it identically to every extracted frame and source-boundary QA, while retaining and checksumming the unmodified original video. Do not infer/crop arbitrary scene content; automatic detection only accepts paired uniform dark bars.

Produce a contact sheet with first, middle and last frames; include extra samples at action transitions. Identify the actual motion, static holds, any drift, changes in orientation, body deformation, green contamination, missing limbs/props and source clipping. Record issues before processing.

For normal 24 FPS material, sample every second frame for 12 FPS. For 121 frames at 24 FPS, sampling indices 0,2,...,120 produces 61 output frames. Always preserve required endpoints; record timestamp and original index for every selected frame. Non-looping transitions must not be arbitrarily shortened to optimize a loop.

## 5. Chroma extraction, spill suppression and matte cleanup

Process in original resolution before final downsampling. Convert RGB to signed integer/float before subtracting color channels. A useful initial key is green dominance `G - max(R,B)` plus a minimum green intensity. Example starting thresholds: strong green `G > 135 && excess > 45`; transitional edge candidates around `G > 80 && excess > 20`. These are tuning defaults, not universal rules; actual video compression and edge colors vary. Use HSV or distance from sampled background color if needed.

- Identify connected background and genuine green holes between limbs or chair components. Do not remove legitimately green garment details merely because they are green. When key color collides with costume colors, use a segmentation mask or an alternative capture background with explicit approval.
- Use a binary alpha matte for game sprites. If using a soft matte for recovery, alpha must *decrease* as background similarity increases. Avoid the inverted-alpha edge formula used in an early prototype. Do not apply the alpha twice during compositing.
- Suppress green spill at silhouette edges and within genuinely contaminated pixels before palette mapping. Limit green to a plausible neighboring foreground value or estimate foreground color from nearby clean pixels. Do not desaturate the whole character or remove legitimate color accents.
- Remove tiny isolated specks using connected-component analysis; preserve intentional thin features (glasses, ponytail strands, finger gaps, chair casters). Apply small morphological changes only when validated visually. Blanket median filtering can erase thin details or introduce opaque holes. Fill only demonstrated false holes.
- Set fully transparent RGB to zero after processing for reproducibility. Export RGBA using the explicit matte; when copying into a blank sheet, copy RGBA directly without alpha-masked pasting a second time.
- Inspect against green, dark neutral and contrasting magenta backgrounds. A green-only preview hides green fringes. Review at 1× and nearest-neighbor 2× or 3× enlargement, particularly hair, clothing edges, hands, feet, chair mesh and gaps.

## 6. Registration, stabilization and anatomical continuity

Establish a shared coordinate system for an animation family. A frame canvas is not the same as the visible character bounding box. Define the reference scale in pixels per approved character height, a ground/pelvis anchor or seat marker, and prop contact points. Store origin/offset metadata explicitly.

- For a video, calculate a global union crop with clearance, one output scale and fixed canvas for the entire clip. Do not fit each frame separately. Position based on a stable scene-space or body reference, not the moving bounding-box center.
- Measure unwanted camera drift using stationary features. For seated loops, register against the chair back/pedestal with feature/template matching, rejecting moving hands/head. Use robust translation or a similarity transform (uniform scale + translation; rotation only if genuinely needed). Smooth estimated camera transforms to avoid introducing jitter. The early coworker typing clip had roughly 8% zoom, compounded by independent crop resizing. Correct camera drift, not intended acting motion.
- For genuinely stationary regions, reuse a clean stable plate when it will not erase intended motion. A locked lower chair/legs region worked for seated typing; it is wrong for a stand-up action with a moving chair. Never stabilize intentional chair displacement out of a transition.
- For in-place walking, stabilize the root and keep the ground-contact baseline; preserve natural foot lift, pelvis bob and stride. Movement through the room is implemented as Godot position and perspective-scale tracks. Do not interpret each step's changing silhouette height as camera zoom.
- When different generated sheets have different drawing scales, calibrate each source against the same approved adult reference and preceding endpoint. Fixed scaling per coherent source section may be necessary; never let a row boundary produce a size jump. For redrawn sheets use anatomical landmarks (crown/chin, shoulders, pelvis, knees, floor) to compare proportions rather than merely measuring bounding-box height. Do not force a generic seven-heads-tall ratio onto an established character.
- Compare the new first frame pixel-for-pixel to the previous approved endpoint after accounting for integer placement and intended prop separation. A new first frame may be obtained by cropping/masking the old endpoint; it must not be recreated by a generative model if exact continuity is required. Store both originals and mapping. For matching visible retained pixels, the RGB difference should be zero unless a paired correction has been explicitly approved.
- Check head/torso/leg proportions, including side versus front perspective, against the approved turnaround. The latest coworker regenerated turn was too small and appeared childlike when compared with the standing frame. The review pass normalizes to a 396 px standing height and adjusts the generated head/torso/leg bands modestly; this geometric operation does not substitute for an on-model redraw.
- Do not paste a frontal face onto a turning head. Earlier facial compositing created an uncanny result. Prefer regenerating the entire head or whole pose with reference conditioning while preserving the pose sequence, then compare identity across all angles. If a generated sprite sheet redraw is required, use the source frames as motion guidance, not permission to invent new anatomy. Require artist/owner review for any generative correction. No tool should claim exact face likeness from automated checks alone.

## 7. Pixelation and palette normalization

Process after registration and color spill recovery. Work at a consistent pixel grid across related animation states. A larger frame canvas for standing does not imply a different character pixel density. Existing exports use 256 × 320 for seated typing, 384 × 416 for stand-up and 384 × 464 for walking. These are legacy/job-specific canvases, not mandatory global sizes. A transition may use a larger padded canvas with an explicit offset so the sprite never changes scale merely to fit.

- Downsample to the chosen native sprite grid using nearest-neighbor to preserve hard edges. When source has fine texture or compression noise, optionally use mild edge-preserving denoising before quantization; validate that it does not blur pixel clusters or remove important details. Do not simply pixelate a photorealistic render and call it approved art.
- Use nearest-neighbor for integer preview upscaling and Godot texture filtering. Keep native and enlarged versions distinct. Avoid resampling the same sprite repeatedly; combine transforms where practical and apply once.
- Normalize modest exposure/contrast and color cast against reference skin, hair, shirt, pants and shoes using stable foreground samples. Do not stretch contrast per frame. Use one fitted correction per coherent clip or state family. Do not inadvertently turn neutral charcoal clothing purple.
- Map to the actual fixed 128-color base palette (`shared_palette_128.json`), with a documented versioned character extension if needed. Use nearest-color matching, ideally in perceptual space for color quality; no new per-frame adaptive palette or temporal dithering. An earlier implementation used `palette_image.convert('P')` on the swatch chart, which generated a new palette rather than guaranteeing the original RGB swatches. Load the exact RGB triplets, use overflow-safe integer distances, construct a fixed indexed GIF palette by exact color-to-index lookup, and validate output colors against it. Exclude pure chroma from foreground palette construction. Keep the true `#00FF00` reserved for opaque background exports only.
- Sample accent colors from approved reference artwork, not from arbitrary generated frames. The coworker cosmic shirt needs its orange, purple and teal accents. Preserve the graphic, not just its colors; if the model changes its artwork, mark for redraw/review. Match actual approved shades and clusters, rather than forcibly applying a small palette that causes ugly posterization. The 128-color base is a working baseline, not permission to destroy identity for the sake of a number.
- Compare representative poses with Linda and the relevant character reference at both actual gameplay size and enlarged size. Report exact palette version and any exceptions (e.g. preserved prior endpoint RGB). If exact endpoint color differs from new art, correct both connected assets in a paired revision rather than masking the discontinuity.

## 8. Animation segmentation and timing

Classify the job as `loop`, `transition`, or `composite` (e.g. turn + walk). For a loop, identify a complete motion cycle with the same gait phase, body orientation and foot contact at both ends. Compare first/last images after registration; image similarity alone is insufficient (a held pose can minimize error without making a real cycle). Compare silhouette, joint/limb pose and temporal velocity at seam. Inspect actual playback. Avoid duplicating the seam endpoint when it produces a pause. For a transition, preserve starting and ending pose; trim only unnecessary hold frames and record the decision. Preview can optionally repeat for review, but runtime metadata must reflect the real loop setting.

Examples: father typing A (42 frames) and B (45 frames) at 12 FPS; coworker typing A (46 frames) and B (41 frames); stand-up raw extraction (61 frames, non-looping); turn and walk must be split into a one-time entry transition and a reusable walk loop. Frame counts are per asset, not constants. Avoid hard-coding durations from a previous clip. Preserve exact boundary poses and ensure turning exit matches walk entry; if not, generate or author a bridge rather than jumping.

## 9. Output format and asset contract

Use one fixed cell width/height per animation, a common family reference anchor and row-major frame ordering. Default eight columns; rows = ceiling(frame_count / columns). No trimming/repacking per tile. Padding transparent on the RGBA sheet, exact pure green on the chroma sheet, including unused cells. Maintain sufficient padding around subject. Use lossless PNG. GIF review previews are not production sprites: fixed palette including green, no accidental transparency index collision, correct disposal and timing, explicit loop behavior. At 12 FPS use an appropriate 80/90 ms delay pattern for GIF's centisecond granularity. Verify decoded GIF frames as well as PNGs. Export first/last native resolution PNGs and an optional integer-upscaled Phosphene input.

Suggested directory:

```text
<character>/<animation_id>/<revision>/
  source/                   # original video, starting PNG, references or immutable IDs
  <id>_rgba.png
  <id>_chroma.png
  <id>_preview.gif
  first_frame_rgba.png
  last_frame_rgba.png
  last_frame_chroma.png
  contact_sheet.png
  reference_comparison.png
  manifest.json
  qc_report.json
  README.md
```

Example job configuration (illustrative only; derive actual parameters from source):

```json
{
  "id": "coworker_stand_up",
  "character": "coworker",
  "source_video": "source/stand_up.mp4",
  "reference_turnaround": "references/coworker_turnaround.png",
  "previous_endpoint": "coworker_seated_typing/last_frame_rgba.png",
  "animation_type": "transition",
  "target_fps": 12,
  "frame_size": [384, 416],
  "columns": 8,
  "loop": false,
  "palette": "shared_palette_128.json",
  "chroma_rgb": [0, 255, 0],
  "anchor": {"type": "ground_contact", "px": null},
  "prop_mode": "character_and_chair",
  "keep_source_endpoints": true,
  "require_review": true
}
```

Manifest must record source checksum, reference IDs/checksums, pipeline version and config, frame indices/timestamps/durations, frame count, cell dimensions, rows/columns, frame order, loop flag, anchor coordinates and coordinate system, scale, crop, transformations and matte parameters, palette/version/accents, source and output file hashes, prop ownership, transition links, QC metrics and unresolved issues. Preserve deterministic random seeds if any. Keep previous revision intact; do not overwrite approved assets. JSON example above uses `null` for not-yet-measured anchors; an export cannot be marked ready if required anchor remains unknown.

## 10. Quality gates and review policy

| Gate | Required behavior |
|---|---|
| Source integrity | Source exists, decoded timestamps valid, original unchanged. Fail on corrupted/missing frames. |
| Canvas and registration | Uniform cells, consistent scale and known anchor, sufficient margins, no clipping introduced. Detect source boundary contact and flag if feet/props are cut off. |
| Matte | Alpha exactly 0/255, transparent pixels zero RGB, no unintended background specks/holes, solid chroma exactly [0,255,0] at all pixels where alpha=0. |
| Color | Foreground within explicit approved palette + documented extensions/exceptions; chroma excluded from foreground. No purple/green cast or temporal color shifts. |
| Temporal stability | Camera drift corrected, no unwanted scale changes, chair static where intended, actual motion preserved. |
| Anatomy / identity | Adult proportions and recognizable full head, same approved hair/clothes/graphic; no face patches or morphing. Compare reference and poses. |
| State continuity | Previous final and next first retained character pixels equal after recorded integer registration; check last-to-first transition and prop ownership. New palette or proportions require paired revision. |
| Loop | Complete motion cycle, no disruptive seam or double hold; human review of playback. |
| Engine import | Dimensions, populated cells, frame order, animation FPS, correct loop flag, nearest filtering and ground/seat alignment validated in Godot. |

Suggested automated warnings (provisional, tune against approved examples): stationary anchor drift >1–2 native pixels, unexplained uniform scale change >2%, reference anatomical ratios differing >5% in comparable poses, opaque pixels touching a source edge, unexpected frame-count mismatch, unapproved palette colors, foreground green-dominance edge pixels, large seam difference relative to normal consecutive-frame differences. Do not equate intended pose differences, body turns or gait bob with errors. Report measures and thresholds, don't silently correct anatomy solely from these metrics. Use explicit `PASS`, `WARN`, `FAIL`, `REVIEW_REQUIRED` status. Any source clip, face/identity problem, transition mismatch, clipping or broken loop blocks **production approval**; the agent may still export clearly labeled review previews and diagnostics. Never manufacture missing video content or claim successful visual validation from headless tests alone.

## 11. Automation design

Implement as separable stages: `probe -> decode -> inspect -> matte/despill -> register -> normalize -> segment -> atlas -> verify -> review -> publish`. Recommended local tools: FFmpeg/FFprobe, Python, NumPy, OpenCV and Pillow. Separate deterministic processing from generative redraw or human review. Parameterize per character and animation, cache source frames by checksum, record transforms and provide reproducible reruns. Run non-destructive diagnostics first; write new revisions into separate paths. Save logs, manifest, QC and previews even if a gate fails. The agent must stop at a review gate rather than auto-install a known-defective sprite. Generative correction is a distinct reviewed stage, not an implicit filter. If input references or previous endpoints are missing, report that blocker rather than making up proportions.

### Godot integration

Use `AnimatedSprite2D` / `SpriteFrames` with `AtlasTexture` regions in row-major order; include only populated cells. Texture filtering `Nearest`, no lossy compression or smoothing; avoid mipmaps for the intended pixel-art pipeline unless tested. Set animation speed to recorded FPS and loop from manifest. Set node origin/offset from common anchor, not canvas center alone. A `Node2D` parent or animation track handles actual navigation, depth scaling, and chair/character swap. Compare in-game at the 960 × 540 world viewport and target window scaling; scene-level shadows and occlusion remain separate. UI rendering is separate from the world sprites.

## 12. Lessons from current prototype assets

- Per-frame bounding-box fitting caused noticeable size wobble. Fix with stable crop, measured drift correction and a fixed canvas.
- Chroma spill sometimes appeared green on a dark background but was hidden on a green preview. Verify both alpha and actual decoded RGB, including GIF preview. Correcting background compositing does not recover clipped chair pixels or missing feet.
- Earlier adaptive palette conversion introduced purple clothing/shadow artifacts. Use literal swatch RGB values and reference-based correction; do not confuse a palette chart with an indexed palette.
- Pasting only the approved face onto a generated head looked uncanny through rotation. Redraw the whole head/pose and check across the sequence.
- Regenerated turn and walk sheets used inconsistent scales and short-looking proportions. Use a shared adult reference and the exact prior endpoint. Normalization is a review aid, not guaranteed artistic approval.
- Stand-up video left part of the chair off-screen; walking video clipped shoes. Padding cannot restore absent content. Regenerate or redraw using motion guidance, or split prop ownership where feasible.
- The latest turn review preserves the previous stand-up character pixels with an integer placement and chair mask, but the old frame's purple color cast contrasts with the new frames. A paired correction of the entire previous animation and successor is needed for seamless color continuity if that mismatch is unacceptable.

**Definition of done:** A reproducible pack with verified dimensions, frame order, alpha/chroma, stable registration, approved palette, approved reference likeness, correct motion, seamless state handoffs and a Godot visual test. The pipeline must distinguish exported, technically validated, visually reviewed and production-approved states.

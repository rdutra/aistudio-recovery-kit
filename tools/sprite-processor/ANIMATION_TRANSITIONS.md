# Registered animation production contract

For full-frame illustrated sprites, use Phosphene H3 keyframes where the artwork and motion warrant them. Use cutout rigs for suitable modular or mechanical animation. The project chooses the art direction and canonical cells; keep source revisions immutable.

## 1. Source and shared coordinates
Use approved full-resolution character art. Define a single native cell, anchor, camera/direction, palette version and prop ownership for each character/scene family. Do not fit individual poses or frames to their bounding box. H3 first/last conditioning inputs for different poses must be RGBA cells of the same registered size: the processor copies their union into one shared render canvas at native scale. For different output raster sizes, map the prepared content canvas to the decoded content canvas after verified letterbox removal; apply the inverse uniform delivery scale. Reject unexplained aspect changes. Chroma matte is screen-aware, removes strongly screen-colored enclosed gaps and edge spill while retaining interior green clothing; bright green costume colors that overlap the actual key still need a different capture/mask strategy.

## 2. Author state graphs, not independent GIFs
Define canonical pose IDs (e.g. character/right/neutral, character/right/contact_A, character/seated/rest), native RGBA files, hashes, anchor, orientation, prop ownership. Generate reusable idle/typing/dialogue loops and explicit enter/exit/turn/sit/stand transitions. H3 conditioning is not an endpoint guarantee: compare actual decoded registered poses with canonical art. Require pixel-exact exported handoffs; never disguise incompatible body geometry by crossfade or palette recoloring. Small compatible RGB differences can use the existing bounded endpoint reconciliation, retaining diagnostics, then visual review.

Walking: neutral -> walk_start -> walk_loop -> walk_stop -> neutral. Use phase-tagged exits (contact_A/B if needed), ensure at least one planted foot and measured stride-speed matching in Godot, and request a stop at the next valid exit rather than interrupting arbitrary poses. An interactive adventure can tolerate a short controlled exit delay; author additional exit phases if necessary. A turning transition should lead to the matching destination orientation, and walking should resume in phase. Keep props in consistent layers; chair motion and seated pose contacts are explicit, not arbitrary anchor changes.

## 3. Extract and review
Render with handles before/after an interior full cycle, not repeated start/stop. The loop-selection pass ranks registered pose differences, outgoing velocity and seam change relative to adjacent motion, with duration bounds and motion rejection. Rank is a review aid, not a semantic gait classifier. Inspect both contact phases and actual playback. Range uses sampled positions [start,end_exclusive]; retain terminal as a virtual endpoint, never export a duplicate closing pose. Bounded tail trimming is permitted only for same-pose returns, with compatible canonical endpoints and a fresh playback review. Use split_cycle_family.py for a reviewed full-source walking sequence: the enter/loop/exit are derived from one registration; exit starts on the loop entry and ends at the neutral pose, with gated color reconciliation only when compatible. Separate new generations should use exact registered source cells and explicit transition review. Transition manifest must carry endpoint hashes, provenance and phase metadata. No automatic approval.

## 4. Runtime
Use discrete frame tracks / AnimatedSprite2D with authored transition clips. Godot's AnimationTree state machine supports At End and loop-end breaking where appropriate; use explicit phase scheduling when required. Do not crossfade two full-body sprites (double silhouettes). Display shared boundary pose only once: after enter's last frame, start loop at frame 1; on wrap/exit show entry pose once. Keep movement in scene coordinates and sprite motion synchronized with authored foot displacement. Runtime playback, perspective/occlusion, phase switches and walk speed must be visually tested; technical validation is insufficient.
Godot references:
https://docs.godotengine.org/en/stable/tutorials/animation/animation_tree.html
https://docs.godotengine.org/en/stable/classes/class_animationnodestatemachinetransition.html

## 5. CLI
- Sprite config anchor.source_image_px and source_image_size_px are in the prepared image canvas. Explicit scale is prepared-pixel to native-cell scale; mapping compensates for delivery upscaling. Without prepared coordinates, scale stays decoded-pixel based.
- loop_selection.mode: rank (no trim), range (manual sample indices), auto (score threshold; review required). Period bounds in seconds. Full source retained.
- matte.method: screen_v2 (default for new processor runs); legacy opt-out. Palette swatches must be reviewed against true artwork, not contaminated edges.
- split_cycle_family.py FULL_ASSET OUTPUT --start 8 --end-exclusive 23 (example only).

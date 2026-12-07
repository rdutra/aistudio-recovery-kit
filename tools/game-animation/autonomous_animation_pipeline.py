#!/usr/bin/env python3
"""Run bounded generate → technical QC → semantic QC → corrective generation rounds."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(ROOT / "tools" / "vision-validator"))
import generate_game_animation as game_animation
import vision_validator


class PipelineError(RuntimeError):
    pass


def _retry_instructions(report: dict) -> list[str]:
    instructions = []
    for check in report.get("checks", []):
        if check.get("status") in ("FAIL", "WARN"):
            instruction = str(check.get("corrective_generation_instructions", "")).strip()
            if instruction and instruction not in instructions:
                instructions.append(instruction)
    if not instructions and report.get("corrective_prompt"):
        instructions.append(str(report["corrective_prompt"]).strip())
    return instructions


def _revision_number(value: str) -> int:
    match = re.fullmatch(r"r(\d+)", value)
    if not match:
        raise PipelineError("Autonomous revisions must use rNNN names")
    return int(match.group(1))


def _visual_request(spec: dict, base: Path, result: dict, destination: Path) -> Path:
    refs = []
    for ref in spec.get("character_references", []):
        if ref.get("role") not in {"identity_reference", "turnaround", "source_sprite_sheet"}:
            continue
        path = game_animation._resolve(base, ref["path"])
        if path.is_file():
            refs.append({"path": str(path), "role": ref.get("role", "character_reference"),
                         "label": ref.get("notes", ref.get("role", "character reference")), "pixel_art": True})
    for key, role, label in (("starting_image", "exact_start_pose", "Supplied animation start pose"),
                             ("end_image", "designated_end_pose", "Supplied intended end pose")):
        if spec.get(key):
            path = game_animation._resolve(base, spec[key])
            if path.is_file():
                refs.append({"path": str(path), "role": role, "label": label, "pixel_art": True})
    if not refs:
        raise PipelineError("Semantic animation QA needs at least one available character reference")
    sprite_dir = Path(result["sprites"])
    video_path = Path(result["video"])
    visual_spec = {
        "schema_version": "1.0", "asset_id": f"{spec['character']}-{spec['id']}-{spec.get('revision', 'r001')}",
        "task_type": "video", "references": refs,
        "assets": [
            {"path": str(sprite_dir / "contact_sheet.png"), "role": "processed_sprite_contact_sheet",
             "label": f"Ordered sprite poses; playback at {spec['output_requirements'].get('playback_fps', spec['output_requirements']['target_fps'])} FPS", "pixel_art": True},
            {"path": str(video_path), "role": "video", "label": "Generated source video; evaluated from timestamped still samples"},
        ],
        "specification": {
            "character": spec["character"], "action": spec["action"], "orientation": spec["orientation"],
            "camera": spec["camera"], "prop_ownership": spec["prop_ownership"],
            "intended_endpoint": spec["intended_endpoint"], "motion_notes": spec.get("motion_notes", ""),
            "loop_behavior": spec["loop_behavior"], "palette": spec["palette"].get("description", spec["palette"].get("version")),
        },
        "additional_checks": spec.get("generation", {}).get("semantic_checks", []),
        "reference_maturity": "approved",
        "video_sampling": {"representative_count": 12, "individual_frame_attachments": 8},
    }
    profile=os.environ.get("AISTUDIO_ART_PROFILE")
    if profile:
        from project_context import contextualize
        visual_spec=contextualize(visual_spec,Path(profile),spec["character"])
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise PipelineError(f"Refusing to overwrite visual validation request: {destination}")
    destination.write_text(json.dumps(visual_spec, indent=2, ensure_ascii=False) + "\n")
    return destination


def _stage_sprite_fallback(spec: dict, base: Path, output_root: Path,
                           candidates: list[dict], reason: str) -> dict | None:
    config = spec.get("generation", {}).get("sprite_fallback")
    if not isinstance(config, dict):
        return None
    source = game_animation._resolve(base, str(config.get("path", "")))
    qa_path = game_animation._resolve(base, str(config.get("qa_report_path", "")))
    if not source.is_file() or not qa_path.is_file():
        raise PipelineError("Configured sprite fallback or its QA report is missing")
    qa = json.loads(qa_path.read_text())
    if qa.get("technical_status") != "PASS":
        raise PipelineError("Configured sprite fallback does not have passing technical QA")

    frame_size = config.get("frame_size")
    columns, rows = config.get("columns"), config.get("rows")
    frames, fps = config.get("frames"), config.get("fps")
    if (not isinstance(frame_size, list) or len(frame_size) != 2
            or not all(type(value) is int and value > 0 for value in frame_size)
            or type(columns) is not int or columns < 1
            or type(rows) is not int or rows < 1
            or type(frames) is not int or frames < 1 or frames > columns * rows
            or not isinstance(fps, (int, float)) or fps <= 0
            or not isinstance(config.get("loop"), bool)):
        raise PipelineError("Configured sprite fallback has invalid frame metadata")
    png_header = source.read_bytes()[:24]
    if len(png_header) != 24 or png_header[:8] != b"\x89PNG\r\n\x1a\n":
        raise PipelineError("Configured sprite fallback is not a valid PNG")
    width, height = struct.unpack(">II", png_header[16:24])
    expected_size = (frame_size[0] * columns, frame_size[1] * rows)
    if (width, height) != expected_size:
        raise PipelineError(f"Configured sprite fallback is {width}x{height}; expected {expected_size[0]}x{expected_size[1]}")
    if qa.get("frame_count") != frames or qa.get("fps") != fps:
        raise PipelineError("Configured fallback metadata does not match its deterministic QA report")

    character_root = output_root / spec["character"] / spec["id"]
    used = [int(path.name[1:]) for path in character_root.glob("r[0-9]*")
            if path.is_dir() and re.fullmatch(r"r\d+", path.name)] if character_root.exists() else []
    fallback_revision = max([_revision_number(spec.get("revision", "r001")), *used]) + 1
    revision_name = f"r{fallback_revision:03d}"
    target = character_root / revision_name
    source_dir, sprite_dir = target / "source", target / "sprites"
    source_dir.mkdir(parents=True, exist_ok=False)
    sprite_dir.mkdir(parents=True, exist_ok=False)
    staged_source = source_dir / "fallback-source.png"
    staged_qa = source_dir / "fallback-qa-report.json"
    staged_sprite = sprite_dir / source.name
    shutil.copy2(source, staged_source)
    shutil.copy2(qa_path, staged_qa)
    shutil.copy2(source, staged_sprite)
    if config.get("spec_path"):
        spec_source = game_animation._resolve(base, str(config["spec_path"]))
        if spec_source.is_file():
            shutil.copy2(spec_source, source_dir / "animation-spec.json")

    manifest = {
        "schema_version": "1.0",
        "candidate_type": "owner_approved_sprite_fallback",
        "asset_id": f"{spec['character']}-{spec['id']}-{revision_name}",
        "revision": revision_name,
        "source_asset": str(source),
        "source_sha256": game_animation._sha(source),
        "sprite_sheet": str(staged_sprite),
        "sprite_sheet_sha256": game_animation._sha(staged_sprite),
        "frame_size": frame_size,
        "columns": columns,
        "rows": rows,
        "frames": frames,
        "fps": fps,
        "loop": config["loop"],
        "owner_status": config.get("status", "review_required"),
        "technical_qa_report": str(staged_qa),
        "technical_qa_status": qa["technical_status"],
        "production_approval": qa.get("production_approval", "BLOCKED"),
        "generated_candidate_review_reason": reason,
        "semantic_review": "Not rerun: this is the configured, owner-approved fallback asset.",
    }
    (target / "fallback-manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    record = {
        "revision": revision_name,
        "output_revision": str(target),
        "candidate_type": "owner_approved_sprite_fallback",
        "fallback_asset": str(staged_sprite),
        "fallback_manifest": str(target / "fallback-manifest.json"),
        "technical_qa_status": qa["technical_status"],
        "production_approval": qa.get("production_approval", "BLOCKED"),
        "semantic_outcome": "OWNER_APPROVED_FALLBACK",
        "review_reason": reason,
    }
    (target / "autonomous-run.json").write_text(json.dumps(record, indent=2) + "\n")
    candidates.append(record)
    return record


def _review_required_result(spec: dict, base: Path, output_root: Path,
                            candidates: list[dict], reason: str) -> dict:
    fallback = _stage_sprite_fallback(spec, base, output_root, candidates, reason)
    if fallback:
        return {"status": "fallback_available",
                "stop_reason": f"{reason}; owner-approved sprite fallback staged at {fallback['fallback_asset']}",
                "candidates": candidates}
    return {"status": "review_required", "stop_reason": reason, "candidates": candidates}


def _apply_corrections(spec: dict, instructions: list[str], next_revision: str) -> dict:
    corrected = json.loads(json.dumps(spec))
    corrected["revision"] = next_revision
    note = "AUTOMATED VISUAL-QA CORRECTIONS (follow all constraints): " + " ".join(instructions)
    corrected["motion_notes"] = (str(corrected.get("motion_notes", "")).rstrip() + "\n\n" + note).strip()
    # Give timing-related H3 corrections a longer model window, when the live
    # tier later confirms it is available. This spreads motion over more frames.
    feedback = " ".join(instructions).lower()
    generation = corrected["generation"]
    if generation.get("engine") == "h3" and generation.get("h3_length", "3s") == "3s" and any(
        term in feedback for term in ("abrupt", "gradual", "too fast", "timing", "tempo", "short interval", "spread the action")
    ):
        generation["h3_length"] = "5s"
        corrected["duration_seconds"] = 5.0
        corrected["motion_notes"] += " Spread the entire action progressively through the full five-second clip; avoid long opening or ending holds."
    return corrected


def _absolute_input_paths(spec: dict, base: Path) -> dict:
    prepared = json.loads(json.dumps(spec))
    for key in ("starting_image", "previous_endpoint", "end_image"):
        if prepared.get(key):
            prepared[key] = str(game_animation._resolve(base, prepared[key]))
    if prepared.get("palette", {}).get("path"):
        prepared["palette"]["path"] = str(game_animation._resolve(base, prepared["palette"]["path"]))
    for ref in prepared.get("character_references", []):
        if ref.get("path"):
            ref["path"] = str(game_animation._resolve(base, ref["path"]))
    handoff = prepared.get("output_requirements", {}).get("handoff", {})
    if handoff.get("previous_endpoint"):
        handoff["previous_endpoint"] = str(game_animation._resolve(base, handoff["previous_endpoint"]))
    return prepared


def run(spec_path: Path, output_root: Path, *, max_retries: int = 2,
        provider: str = "codex_cli", model: str = "gpt-6.1-terra",
        timeout: int = 600, seed_report: Path | None = None,
        status_provider=None, command_runner=None) -> dict:
    if max_retries < 0 or max_retries > 3:
        raise PipelineError("max_retries must be between 0 and 3")
    original, base = game_animation.load_spec(spec_path)
    revision = _revision_number(original.get("revision", "r001"))
    root = output_root.expanduser().resolve()
    existing_root = root / original["character"] / original["id"]
    used_revisions = [int(p.name[1:]) for p in existing_root.glob("r[0-9]*") if p.is_dir() and re.fullmatch(r"r\d+", p.name)] if existing_root.exists() else []
    revision = max([revision, *used_revisions])
    candidates = []
    feedback = None
    retries_used = 0
    if seed_report:
        feedback = json.loads(seed_report.expanduser().resolve().read_text())
        report_revision = re.search(r"-r(\d+)$", str(feedback.get("asset_id", "")))
        if report_revision:
            revision = max(revision, int(report_revision.group(1)))
        candidates.append({"revision": f"r{report_revision.group(1)}" if report_revision else feedback.get("asset_id"), "seed_report": str(seed_report),
                           "semantic_outcome": feedback.get("outcome"), "output_revision": None})
        if feedback.get("outcome") in ("PASS", "WARN"):
            return {"status": "complete", "stop_reason": "seed report is acceptable", "candidates": candidates}
        corrections = _retry_instructions(feedback)
        if feedback.get("outcome") == "FAIL" and corrections:
            if max_retries == 0:
                return _review_required_result(original, base, root, candidates,
                                               "retry cap is zero; seeded failure cannot be corrected")
            revision += 1
            original = _apply_corrections(original, corrections, f"r{revision:03d}")
            retries_used = 1
        else:
            return _review_required_result(original, base, root, candidates,
                                           "seed report has no bounded corrective action")
    elif f"r{revision:03d}" in {f"r{x:03d}" for x in used_revisions}:
        revision += 1
        original["revision"] = f"r{revision:03d}"

    while True:
        current_revision = original.get("revision", f"r{revision:03d}")
        candidate_spec = root / ".autonomous-specs" / f"{original['id']}-{current_revision}.json"
        candidate_spec.parent.mkdir(parents=True, exist_ok=True)
        if candidate_spec.exists():
            raise PipelineError(f"Candidate specification already exists: {candidate_spec}")
        candidate_spec.write_text(json.dumps(_absolute_input_paths(original, base), indent=2, ensure_ascii=False) + "\n")
        generated = game_animation.execute(candidate_spec, root, status_provider=status_provider,
                                           command_runner=command_runner or __import__("subprocess").run)
        target = Path(generated["output_revision"])
        # execute() copied the spec before generating; avoid a redundant nested source spec.
        visual_request_path = target / "source" / "visual-validation-request.json"
        visual_request = _visual_request(original, base, generated, visual_request_path)
        visual_dir = target / "visual-validation"
        report = vision_validator.run(visual_request, visual_dir, provider_name=provider, model=model, timeout=timeout)
        run_record = {"revision": current_revision, "output_revision": str(target),
                      "video": generated["video"], "sprites": generated["sprites"],
                      "technical_qa_report": generated["qa_report"], "technical_qa_status": generated["qa_status"],
                      "production_approval": generated["production_approval"],
                      "semantic_report": str(visual_dir / "visual-validation-report.json"),
                      "semantic_outcome": report["outcome"]}
        (target / "autonomous-run.json").write_text(json.dumps(run_record, indent=2) + "\n")
        candidates.append(run_record)
        if report["outcome"] in ("PASS", "WARN"):
            return {"status": "complete_with_review", "stop_reason": "semantic checks returned PASS/WARN; deterministic and owner approval states are reported separately", "candidates": candidates}
        corrections = _retry_instructions(report)
        if report["outcome"] != "FAIL" or not corrections or retries_used >= max_retries:
            return _review_required_result(original, base, root, candidates,
                                           "remaining result is uncertain, has no actionable correction, or reached the retry cap")
        retries_used += 1
        revision += 1
        original = _apply_corrections(original, corrections, f"r{revision:03d}")
    return _review_required_result(original, base, root, candidates, "retry cap reached")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("spec", type=Path)
    p.add_argument("--output-root", type=Path, default=ROOT / "outputs" / "animations")
    p.add_argument("--max-retries", type=int, default=2, help="Maximum extra generations after a failed semantic review; hard cap 3")
    p.add_argument("--seed-report", type=Path, help="A prior FAIL report to drive the first corrected generation")
    p.add_argument("--provider", choices=["codex_cli", "ollama"], default="codex_cli")
    p.add_argument("--model", default="gpt-6.1-terra")
    p.add_argument("--timeout", type=int, default=600)
    args = p.parse_args(argv)
    try:
        result = run(args.spec, args.output_root, max_retries=args.max_retries,
                     provider=args.provider, model=args.model, timeout=args.timeout, seed_report=args.seed_report)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result["status"] in ("complete_with_review", "fallback_available") else 1
    except (PipelineError, game_animation.AnimationError, vision_validator.ValidationError,
            OSError, ValueError) as exc:
        print(f"autonomous-animation: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

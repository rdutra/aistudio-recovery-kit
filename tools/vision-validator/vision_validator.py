#!/usr/bin/env python3
"""Semantic visual review for generated game art; independent of deterministic technical QA."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = Path(__file__).with_name("provider-response.schema.json")
TASK_CHECKS = {
    "starting_image": ["character_identity", "adult_anatomical_proportions", "facial_structure", "hairstyle_and_accessories", "clothing_and_distinguishing_graphics", "view_direction", "camera_perspective", "starting_pose_and_action_compatibility", "missing_or_deformed_limbs", "unexpected_props", "narrative_compliance"],
    "scene_art": ["narrative_compliance", "composition_requirements", "camera_perspective", "unexpected_props", "art_direction_consistency"],
    "video": ["character_identity", "adult_anatomical_proportions", "facial_structure", "hairstyle_and_accessories", "clothing_and_distinguishing_graphics", "view_direction", "camera_perspective", "intended_action_and_motion", "pixel_art_and_style_consistency", "palette_and_shading_consistency", "missing_or_deformed_limbs", "unexpected_props", "character_and_prop_continuity", "unwanted_camera_movement_or_morphing", "narrative_compliance", "loop_playback_and_seam"],
    "sprite": ["character_identity", "adult_anatomical_proportions", "facial_structure", "hairstyle_and_accessories", "clothing_and_distinguishing_graphics", "view_direction", "intended_action", "pixel_art_consistency", "palette_and_shading", "missing_or_deformed_limbs", "unexpected_props", "narrative_compliance"],
    "handoff": ["character_identity", "character_and_prop_continuity", "view_direction", "camera_perspective", "animation_state_handoff", "loop_playback_and_seam"]
}
VALID_OUTCOMES = {"PASS", "WARN", "FAIL", "REVIEW_REQUIRED"}
DEFAULT_CODEX_MODEL = "gpt-6.1-terra"


class ValidationError(RuntimeError):
    pass


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def read_spec(path: Path) -> dict:
    try:
        spec = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError(f"Cannot read validation spec {path}: {exc}") from exc
    if spec.get("schema_version") != "1.0":
        raise ValidationError("validation spec schema_version must be '1.0'")
    if spec.get("task_type") not in TASK_CHECKS:
        raise ValidationError(f"task_type must be one of {', '.join(TASK_CHECKS)}")
    if not spec.get("asset_id") or not isinstance(spec.get("specification", {}), dict):
        raise ValidationError("asset_id and specification object are required")
    if not isinstance(spec.get("references"), list) or not spec["references"]:
        raise ValidationError("at least one reference image is required")
    if not isinstance(spec.get("assets"), list) or not spec["assets"]:
        raise ValidationError("at least one candidate asset is required")
    if not isinstance(spec.get("additional_checks", []), list) or not all(isinstance(name, str) for name in spec.get("additional_checks", [])):
        raise ValidationError("additional_checks must be a list of strings")
    if not isinstance(spec.get("video_sampling", {}), dict):
        raise ValidationError("video_sampling must be an object")
    return spec


def resolve_inputs(spec: dict, spec_path: Path) -> tuple[list[dict], list[Path]]:
    entries = []
    for key in ("references", "assets"):
        values = spec.get(key, [])
        if not isinstance(values, list):
            raise ValidationError(f"{key} must be a list")
        for item in values:
            if not isinstance(item, dict) or not item.get("path"):
                raise ValidationError(f"each {key} entry must have a path")
            entry = dict(item)
            p = Path(entry["path"]).expanduser()
            if not p.is_absolute():
                p = spec_path.parent / p
            p = p.resolve()
            if not p.is_file():
                raise ValidationError(f"input file not found: {p}")
            if entry.get("role") != "video":
                try:
                    with Image.open(p) as im:
                        im.verify()
                except (OSError, ValueError) as exc:
                    raise ValidationError(f"image input is unreadable: {p}: {exc}") from exc
            entry["path"] = str(p)
            entry["sha256"] = sha256(p)
            entries.append(entry)
    if not spec.get("references"):
        raise ValidationError("at least one approved reference is required")
    return entries, [Path(e["path"]) for e in entries]


def _probe_duration(video: Path) -> float:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise ValidationError("ffprobe is required for video validation")
    cmd = [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(video)]
    try:
        data = json.loads(subprocess.run(cmd, capture_output=True, text=True, check=True).stdout)
        return float(data["format"]["duration"])
    except (subprocess.CalledProcessError, KeyError, ValueError, json.JSONDecodeError) as exc:
        raise ValidationError(f"video is unreadable: {video}: {exc}") from exc


def _probe_frame_timestamps(video: Path) -> list[float]:
    """Read best-effort presentation timestamps so VFR seeks are reported accurately."""
    ffprobe = shutil.which("ffprobe")
    cmd = [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_frames", "-show_entries", "frame=best_effort_timestamp_time", "-of", "csv=p=0", str(video)]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        values = sorted({float(line.strip().split(",")[0]) for line in result.stdout.splitlines() if line.strip() and line.strip().split(",")[0] not in {"N/A", ""}})
        if not values:
            raise ValidationError(f"video has no readable frame timestamps: {video}")
        return values
    except (subprocess.CalledProcessError, ValueError) as exc:
        raise ValidationError(f"could not inspect video frame timestamps for {video}: {exc}") from exc


def sample_video(video: Path, config: dict, output_dir: Path) -> tuple[list[dict], Path]:
    """Create ordered, timestamp-labeled samples; this is not continuous playback inspection."""
    duration = _probe_duration(video)
    frame_timestamps = _probe_frame_timestamps(video)
    times: set[float] = set()
    explicit = config.get("timestamps_seconds", [])
    for t in explicit:
        times.add(float(t))
    count = max(2, int(config.get("representative_count", 8)))
    times.update(duration * i / (count - 1) for i in range(count))
    for region in config.get("transition_windows_seconds", []):
        center = float(region["center"])
        radius = float(region.get("radius", 0.25))
        steps = max(2, int(region.get("samples", 5)))
        times.update(center - radius + 2 * radius * i / (steps - 1) for i in range(steps))
    for boundary in config.get("loop_boundaries_seconds", []):
        center = float(boundary)
        radius = float(config.get("boundary_window_seconds", 0.4))
        times.update([center - radius, center - radius / 2, center, center + radius / 2, center + radius])
        if center <= radius or center >= duration - radius:
            # A cycle seam wraps across the clip boundary. Include both the final
            # decodable moment and the samples just after the first frame.
            times.update([0.0, min(radius / 2, max(0.0, duration - 0.001)), min(radius, max(0.0, duration - 0.001)), frame_timestamps[-1]])
    if len(times) > 160:
        raise ValidationError(f"video sampling requested {len(times)} frames; maximum is 160")
    requested_times = sorted({round(t, 3) for t in times if 0 <= t <= duration})
    if not requested_times:
        raise ValidationError("video sampling selected no valid timestamps")
    actual_to_requested: dict[float, list[float]] = {}
    for requested in requested_times:
        actual = min(frame_timestamps, key=lambda value: abs(value - requested))
        actual_to_requested.setdefault(actual, []).append(requested)
    times = sorted(actual_to_requested)
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValidationError("ffmpeg is required for video validation")
    samples_dir = output_dir / "video-samples"
    samples_dir.mkdir(parents=True, exist_ok=True)
    frames = []
    for i, t in enumerate(times):
        target = samples_dir / f"sample-{i:03d}-{t:08.3f}s.png"
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1", "-vf", "scale='min(640,iw)':-2", "-y", str(target)]
        subprocess.run(cmd, check=True, capture_output=True)
        frames.append({"path": target, "timestamp_seconds": t, "requested_timestamps_seconds": actual_to_requested[t], "kind": "video_sample"})
    sheet = output_dir / "ordered-video-contact-sheet.png"
    make_contact_sheet(frames, sheet, columns=4, title="Ordered timestamp samples — sampled frames, not continuous playback")
    return frames, sheet


def make_contact_sheet(entries: list[dict], destination: Path, columns: int = 4, title: str = "Visual review inputs") -> None:
    if not entries:
        return
    cell_w, cell_h, label_h = 256, 256, 28
    rows = (len(entries) + columns - 1) // columns
    canvas = Image.new("RGB", (columns * cell_w, rows * (cell_h + label_h) + 38), "#252525")
    draw = ImageDraw.Draw(canvas)
    draw.text((8, 8), title, fill="white")
    for i, item in enumerate(entries):
        im = Image.open(item["path"])
        im.load()
        im = ImageOps.contain(im.convert("RGBA"), (cell_w - 8, cell_h - 8), Image.Resampling.NEAREST if item.get("pixel_art") else Image.Resampling.LANCZOS)
        x, y = (i % columns) * cell_w, 38 + (i // columns) * (cell_h + label_h)
        bg = Image.new("RGBA", (cell_w, cell_h), "#555555")
        bg.alpha_composite(im, ((cell_w - im.width) // 2, (cell_h - im.height) // 2))
        canvas.paste(bg.convert("RGB"), (x, y))
        label = item.get("label") or item.get("timestamp_seconds")
        if isinstance(label, (float, int)):
            label = f"t={label:.3f}s"
        draw.text((x + 5, y + cell_h + 4), f"{i:03d} {label or Path(item['path']).name}", fill="white")
    destination.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(destination)


def build_inputs(spec: dict, entries: list[dict], output_dir: Path) -> tuple[list[dict], list[dict], list[str]]:
    assets = [e for e in entries if e.get("role") != "video"]
    videos = [e for e in entries if e.get("role") == "video"]
    sampled_frames: list[dict] = []
    video_sheets: list[dict] = []
    limitations = []
    for video_entry in videos:
        frames, sheet = sample_video(Path(video_entry["path"]), spec.get("video_sampling", {}), output_dir)
        sampled_frames.extend(frames)
        video_sheets.append({"path": str(sheet), "role": "ordered_video_contact_sheet", "label": "Timestamped sampled frames"})
        limitations.append("Video was evaluated from timestamped still samples and contact sheets; the model did not inspect continuous playback.")
    ordered = []
    for e in entries:
        if e.get("role") == "video":
            continue
        ordered.append({"path": e["path"], "role": e.get("role", "asset"), "label": e.get("label", Path(e["path"]).name), "pixel_art": e.get("pixel_art", False)})
    ordered.extend(video_sheets)
    if len(sampled_frames) > 1:
        # A small set of separately attached frames makes timestamps individually inspectable;
        # the sheet preserves the complete ordered sequence if CLI image count is limited.
        limit = int(spec.get("video_sampling", {}).get("individual_frame_attachments", 4))
        n=max(1,min(limit,len(sampled_frames)))
        chosen=sorted({round(i*(len(sampled_frames)-1)/max(1,n-1)) for i in range(n)})
        ordered.extend({"path": str(sampled_frames[i]["path"]), "role": "timestamped_frame", "label": f"t={sampled_frames[i]['timestamp_seconds']:.3f}s"} for i in chosen)
    if not assets and not videos:
        raise ValidationError("at least one asset is required")
    if any(e.get("role")=="ordered_sprite_frames" for e in entries):
        limitations.append("All exported frames are provided in order with measured frame differences; the model did not inspect continuous playback.")
    return ordered, sampled_frames, limitations


def requested_prompt(spec: dict, checks: list[str], inputs: list[dict], corrective: bool, retry_limit: int, correction_attempt: int = 0) -> str:
    requirements = json.dumps(spec.get("specification", {}), ensure_ascii=False, sort_keys=True)
    frame_note = "For videos, inspect only the supplied ordered timestamp samples and contact sheet. Never claim continuous playback inspection. Use timestamps in evidence." if any(i["role"] in {"ordered_video_contact_sheet", "timestamped_frame", "ordered_sprite_frames"} for i in inputs) else ""
    severity_note = "For severity-aware video QA: distinguish actual structural/identity/action/continuity defects from localized cosmetic imperfections. A slight local accessory color, trim, texture or shading inconsistency should be WARN, not FAIL, if identity, pose, anatomy, action, silhouette and continuity are intact. For a cosmetic WARN, name the exact local defect in detected_issues and preserve evidence; major costume changes, exposed forbidden props, material style drift, wrong orientation/action, anatomical defects and unexplained continuity remain FAIL. For critical checks, PASS means the supplied chronological visual evidence supports the requirement, not proof of continuous playback. Do not return REVIEW_REQUIRED merely because continuous video is unavailable if the provided frames independently support that particular check. Retain REVIEW_REQUIRED when evidence genuinely cannot resolve the check; never claim naturalness or seamless timing from insufficient evidence. Loop playback remains REVIEW_REQUIRED until actual playback is reviewed." if spec.get('task_type')=='video' and spec.get('specification',{}).get('severity_aware_qa') else ""
    action_note = ""
    if spec.get('task_type')=='video' and spec.get('specification',{}).get('action_specific_qa'):
        action=spec['specification'].get('action')
        if action=='idle':action_note="Idle-specific gate: tiny motion is intentional. If stationary pose, planted contacts, anatomy, view and continuity are visibly sound, do not demand obvious breathing or a blink in a short clip. Lack of visible breathing or blink alone is not a failure; PASS the visible idle action and describe subtle-motion uncertainty separately. Mark genuine squats, steps, turns, deformation or unintended changes FAIL. Never infer smooth playback from stills."
        elif action in ('walking','running'):action_note="Gait-specific gate: validate visible alternating phases, intended direction, contact, anatomy and stride continuity. Do not demand static feet across gait phases; natural timing and weight transfer remain playback judgments."
        else:action_note="Action-specific gate: demand the actual requested gesture and prop ownership, not exaggerated movement; distinguish observed defects from subjective timing uncertainty."
    labels = json.dumps([{"attachment":i+1,"role":v.get("role"),"label":v.get("label")} for i,v in enumerate(inputs)],ensure_ascii=False)
    return f'''You are performing semantic visual quality review of game art. This supplements deterministic technical QC and never replaces it. Evaluate only the provided images and written requirements. Be conservative: uncertain identity, anatomy, motion, or style is REVIEW_REQUIRED. Do not infer correctness from one matching image. Do not claim that you inspected continuous video playback. {frame_note}

{severity_note}
{action_note}

Reference images are labelled by role. Asset images are labelled separately. Compare identity, adult proportions, face, hair/accessories, clothing/graphics, view direction, perspective, action, requested illustration style (not necessarily pixel art), palette/shading, missing/deformed limbs, unexpected props, continuity, camera movement/morphing, and narrative compliance where relevant.

Attachment order (1-based; use roles to distinguish approved reference from candidate): {labels}

Task type: {spec['task_type']}
Asset: {spec['asset_id']}
Reference maturity: {spec.get('reference_maturity', 'unspecified')}
Written specification: {requirements}
Checks to return individually: {json.dumps(checks)}
Legacy check names containing pixel_art mean fidelity to the explicitly requested art direction. Do NOT prefer pixel art when the specification calls for flat illustration. For stills, secondary motion and phase compatibility are limited to visible evidence; unresolved playback stays REVIEW_REQUIRED.

Return strict JSON matching the required output schema. Every check must include name, status (PASS/WARN/FAIL/REVIEW_REQUIRED), evidence (specific visible observations, with frame timestamps when applicable), confidence 0..1, detected_issues, severity (INFO/LOW/MEDIUM/HIGH/BLOCKER), recommended_action, corrective_generation_instructions. Do not treat model confidence as a guarantee. Any uncertainty is REVIEW_REQUIRED. Do not infer adult age or anatomy from simplified, featureless test art. Similar first and last stills alone do not establish a valid loop. Use REVIEW_REQUIRED for loop playback unless actual continuous playback was examined. Summary must clearly say sampled stills are not playback. When corrective_prompt is requested, consolidate the actual FAIL checks into a single actionable generation instruction of at most 100 words, prioritizing incorrect movement, orientation, anatomy and endpoint continuity. Preserve the original intended action, character, camera, props and reference poses. Describe desired visual behavior, not timestamped observations; do not repeat unchanged constraints or add generic warnings. If there are no FAIL checks, target only actionable uncertainty, not inherent limits of sampled video. Otherwise corrective_prompt is null. Set provider and asset_id to the supplied values if those fields are available; do not invent measurements.

Corrective prompt requested: {str(corrective and correction_attempt < retry_limit).lower()}. Correction round {correction_attempt} of {retry_limit}. Do not create or modify any image.'''


class Provider:
    provider_id = "abstract"
    def available(self) -> tuple[bool, str]:
        return False, "not implemented"
    def evaluate(self, prompt: str, images: list[Path], schema_path: Path, timeout: int, model: str | None = None) -> tuple[dict, str]:
        raise NotImplementedError


# Optional production-scoped reservation callback; CLI standalone use is unchanged.
from contextvars import ContextVar
TERRA_RESERVATION=ContextVar('terra_reservation',default=None)

class CodexCLIProvider(Provider):
    provider_id = "codex_cli"
    def available(self, model: str = DEFAULT_CODEX_MODEL):
        exe = shutil.which("codex")
        if not exe:
            return False, "Codex CLI executable not found"
        try:
            p = subprocess.run([exe, "login", "status"], capture_output=True, text=True, timeout=10)
            if p.returncode == 0:
                catalog = subprocess.run([exe, "debug", "models"], capture_output=True, text=True, timeout=20)
                if catalog.returncode:
                    return False, "Could not inspect Codex CLI model catalog"
                entries = json.loads(catalog.stdout).get("models", [])
                selected = next((item for item in entries if item.get("slug") == model), None)
                if selected:
                    return True, f"Authenticated Codex CLI; {model} is listed in the local model catalog and uses signed-in account limits"
                return False, f"Codex model {model!r} is not in the current CLI model catalog"
            return False, (p.stderr or p.stdout).strip()[:500] or "Codex CLI is not authenticated"
        except (subprocess.SubprocessError, OSError, json.JSONDecodeError) as exc:
            return False, f"Codex CLI status failed: {exc}"
    def version(self):
        exe = shutil.which("codex")
        if not exe:
            return None
        try:
            result = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=10)
            return (result.stdout or result.stderr).strip() or None
        except (subprocess.SubprocessError, OSError):
            return None
    def evaluate(self, prompt: str, images: list[Path], schema_path: Path, timeout: int, model: str | None = None):
        exe = shutil.which("codex")
        with tempfile.TemporaryDirectory(prefix="aistudio-vision-") as td:
            out = Path(td) / "response.json"
            cmd = [exe, "exec", "--ephemeral", "--skip-git-repo-check", "--ignore-user-config", "--sandbox", "read-only", "-c", 'approval_policy="never"', "-c", 'model_reasoning_effort="medium"', "--json", "--model", model or DEFAULT_CODEX_MODEL, "--output-schema", str(schema_path), "--output-last-message", str(out), prompt]
            for image in images:
                cmd.extend(["--image", str(image)])
            reserve=TERRA_RESERVATION.get()
            if reserve is not None:reserve()
            try:
                proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout, cwd=td)
            except subprocess.TimeoutExpired as exc:
                raise ValidationError(f"Codex provider timed out after {timeout}s; event tail: {str(exc.stdout or b'')[-2000:]}; stderr tail: {str(exc.stderr or b'')[-1000:]}") from exc
            if proc.returncode:
                events=[]
                for line in proc.stdout.splitlines():
                    try:event=json.loads(line)
                    except (ValueError,TypeError):continue
                    if event.get('type') in ('error','turn.failed'):
                        events.append(str(event.get('error') or event.get('message') or '')[:1500])
                detail=' | '.join(events[-4:]) or proc.stdout[-2500:]
                raise ValidationError(f"Codex CLI failed ({proc.returncode}): event errors: {detail}; stderr: {proc.stderr[-1000:]}")
            raw = out.read_text() if out.exists() else proc.stdout
            try:
                return json.loads(raw), proc.stdout[-12000:] + "\nSTDERR:\n" + proc.stderr[-2000:]
            except json.JSONDecodeError as exc:
                raise ValidationError(f"Codex did not return schema-conforming JSON: {exc}; output: {raw[-1000:]}") from exc


class OllamaProvider(Provider):
    provider_id = "ollama"
    def __init__(self, model: str, base_url: str = "http://127.0.0.1:11434"):
        self.model, self.base_url = model, base_url.rstrip("/")
    def available(self):
        try:
            with urllib.request.urlopen(self.base_url + "/api/tags", timeout=2) as response:
                data = json.loads(response.read())
            names = [m.get("name") for m in data.get("models", [])]
            if self.model in names:
                return True, f"Ollama local model available: {self.model}"
            return False, f"Ollama reachable; requested model not present. Installed: {', '.join(names) or '(none)'}"
        except Exception as exc:
            return False, f"Ollama server unavailable at {self.base_url}: {exc}"
    def evaluate(self, prompt: str, images: list[Path], schema_path: Path, timeout: int):
        payload = {"model": self.model, "stream": False, "format": "json", "keep_alive": 0, "messages": [{"role": "user", "content": prompt, "images": [base64.b64encode(p.read_bytes()).decode("ascii") for p in images]}], "options": {"temperature": 0}}
        req = urllib.request.Request(self.base_url + "/api/chat", data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                result = json.loads(response.read())
            return json.loads(result["message"]["content"]), json.dumps({"done": result.get("done"), "eval_count": result.get("eval_count")})
        except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
            raise ValidationError(f"Ollama inference failed: {exc}") from exc


def provider_status(provider_name: str, model: str | None):
    providers = {"codex_cli": CodexCLIProvider(), "ollama": OllamaProvider(model or "")}
    if provider_name == "auto":
        selected_model = model or DEFAULT_CODEX_MODEL
        available, note = providers["codex_cli"].available(selected_model)
        return ("codex_cli", selected_model if available else None, note) if available else ("none", None, note)
    if provider_name == "ollama" and not model:
        return (provider_name, None, "Ollama requires --model")
    if provider_name == "codex_cli":
        available, note = providers[provider_name].available(model or DEFAULT_CODEX_MODEL)
    else:
        available, note = providers[provider_name].available()
    return (provider_name, (model or (DEFAULT_CODEX_MODEL if provider_name=="codex_cli" else "account-default")) if available else None, note)


def validate_report(raw: dict, spec: dict, checks: list[str], provider_id: str, model: str, entries: list[dict], limitations: list[str], corrective: bool, retry_limit: int, provider_version: str | None = None, capability_check: str | None = None, correction_attempt: int = 0) -> dict:
    raw_checks = raw.get("checks") if isinstance(raw, dict) else None
    by_name = {c.get("name"): c for c in raw_checks or [] if isinstance(c, dict)}
    normalized = []
    for name in checks:
        check = by_name.get(name)
        if not check or check.get("status") not in VALID_OUTCOMES:
            normalized.append({"name": name, "status": "REVIEW_REQUIRED", "evidence": ["Provider omitted this required check or returned an invalid status."], "confidence": 0, "detected_issues": ["Missing structured evaluation"], "severity": "HIGH", "recommended_action": "Review manually.", "corrective_generation_instructions": ""})
            continue
        confidence = check.get("confidence")
        if not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
            confidence = 0
        status = check["status"]
        if confidence < 0.6 and status == "PASS":
            status = "REVIEW_REQUIRED"
        if name == "loop_playback_and_seam" and status == "PASS":
            if spec.get("specification", {}).get("loop_behavior") in ("one_shot", "non_looping"):
                status = "PASS"
                evidence = list(check.get("evidence", [])) if isinstance(check.get("evidence"), list) else []
                evidence.append("Loop seam is not applicable to this explicitly non-looping transition.")
                check = {**check, "evidence": evidence, "severity": "INFO", "recommended_action": "No loop seam requirement for this one-shot transition."}
            else:
                status = "REVIEW_REQUIRED"
        normalized.append({"name": name, "status": status, "evidence": check.get("evidence") if isinstance(check.get("evidence"), list) else [], "confidence": float(confidence), "detected_issues": check.get("detected_issues") if isinstance(check.get("detected_issues"), list) else [], "severity": check.get("severity") if check.get("severity") in {"INFO", "LOW", "MEDIUM", "HIGH", "BLOCKER"} else "MEDIUM", "recommended_action": str(check.get("recommended_action", "Review manually.")), "corrective_generation_instructions": str(check.get("corrective_generation_instructions", ""))})
    statuses = {c["status"] for c in normalized}
    outcome = "FAIL" if "FAIL" in statuses else "REVIEW_REQUIRED" if "REVIEW_REQUIRED" in statuses else "WARN" if "WARN" in statuses else "PASS"
    prompt = raw.get("corrective_prompt") if corrective and correction_attempt < retry_limit and isinstance(raw.get("corrective_prompt"), str) else None
    if corrective and correction_attempt < retry_limit and not prompt:
        instructions = [c["corrective_generation_instructions"] for c in normalized if c["corrective_generation_instructions"]]
        prompt = "\n".join(instructions) or None
    summary = str(raw.get("summary", "Semantic visual review completed from supplied images."))
    if any("did not inspect continuous playback" in item for item in limitations) and "sampled still" not in summary.lower():
        summary += " This review used timestamped sampled stills and did not inspect continuous playback."
    return {"schema_version": "1.0", "provider": {"id": provider_id, "model": model, "version": provider_version, "capability_check": capability_check}, "asset_id": spec["asset_id"], "outcome": outcome, "checks": normalized, "inputs": {"files": [{"path": e["path"], "role": e.get("role", "asset"), "sha256": e["sha256"]} for e in entries]}, "summary": summary, "corrective_prompt": prompt, "corrective_attempt": correction_attempt, "corrective_round_limit": retry_limit, "limitations": limitations + ["Semantic visual model output is advisory and does not guarantee artistic correctness.", "Deterministic technical QC is independent and must be run separately."]}


def run(spec_path: Path, output: Path, provider_name: str = "auto", model: str | None = None, timeout: int = 600, dry_run: bool = False, corrective: bool = False, retry_limit: int = 0, scheduler_wait: int = 3600, correction_attempt: int = 0) -> dict:
    if retry_limit < 0 or retry_limit > 3 or correction_attempt < 0 or correction_attempt > retry_limit:
        raise ValidationError("--correction-attempt must be between 0 and --max-corrective-retries (which is capped at 3)")
    spec_path=spec_path.resolve(); output=output.resolve()
    spec = read_spec(spec_path)
    entries, _ = resolve_inputs(spec, spec_path)
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValidationError(f"output directory is not empty; refusing to overwrite: {output}")
    provider_name, provider_model, availability = provider_status(provider_name, model)
    if provider_name == "none" or provider_model is None:
        raise ValidationError(f"No usable provider: {availability}")
    if provider_name == "ollama":
        provider = OllamaProvider(model or "")
    else:
        provider = CodexCLIProvider()
        provider_model = model or provider_model or DEFAULT_CODEX_MODEL
    checks = TASK_CHECKS[spec["task_type"]] + list(spec.get("additional_checks", []))
    if dry_run:
        planned = [{"path": e["path"], "role": e.get("role", "asset"), "label": e.get("label", Path(e["path"]).name)} for e in entries]
        if any(e.get("role") == "video" for e in entries):
            planned.append({"path": "<generated ordered-video-contact-sheet.png>", "role": "ordered_video_contact_sheet", "label": "Timestamped samples plus transition and loop boundary samples"})
        return {"dry_run": True, "provider": provider_name, "model": provider_model, "provider_status": availability, "asset_id": spec["asset_id"], "task_type": spec["task_type"], "checks": checks, "input_images": planned, "prompt": requested_prompt(spec, checks, planned, corrective, retry_limit, correction_attempt), "output": str(output), "note": "No files were written and no model inference was invoked."}
    output.mkdir(parents=True, exist_ok=True)
    request_path = output / "validation-request.json"
    request_path.write_bytes(spec_path.read_bytes())
    prepared_inputs, frames, limitations = build_inputs(spec, entries, output)
    # Attach all references and assets; video contact sheet plus representative timestamped frames.
    images = [Path(i["path"]) for i in prepared_inputs]
    prompt = requested_prompt(spec, checks, prepared_inputs, corrective, retry_limit, correction_attempt)
    (output / "prompt.txt").write_text(prompt + "\n")
    if provider_name == "ollama":
        scheduler = ROOT / "tools/gpu-job-scheduler/gpu_job_scheduler.py"
        worker = ROOT / "tools/vision-validator/_ollama_worker.py"
        # Worker owns the supported local Ollama API call while the shared lock is held.
        raw_path = output / "provider-response.json"
        cmd = [sys.executable, str(scheduler), "--wait-timeout", str(scheduler_wait), "--", sys.executable, str(worker), "--model", model or "", "--base-url", os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434"), "--prompt-file", str(output / "prompt.txt"), "--output", str(raw_path), "--timeout", str(timeout), *map(str, images)]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + scheduler_wait + 30)
        except subprocess.TimeoutExpired as exc:
            raise ValidationError("Ollama validation timed out while scheduled") from exc
        if proc.returncode:
            raise ValidationError(f"Scheduled Ollama worker failed: {proc.stderr[-2000:]}")
        raw, trace = json.loads(raw_path.read_text()), (proc.stdout or proc.stderr)[-2000:]
    else:
        raw, trace = provider.evaluate(prompt, images, SCHEMA, timeout, provider_model)
    version = provider.version() if provider_name == "codex_cli" else None
    report = validate_report(raw, spec, checks, provider_name, provider_model or "unknown", entries, limitations, corrective, retry_limit, version, availability, correction_attempt)
    report["request"] = {"path": str(request_path), "sha256": sha256(request_path), "prompt_path": str(output / "prompt.txt")}
    report["created_at_utc"] = datetime.now(timezone.utc).isoformat()
    report["sampling"] = [{"path": str(f["path"]), "timestamp_seconds": f["timestamp_seconds"], "requested_timestamps_seconds": f["requested_timestamps_seconds"], "sha256": sha256(Path(f["path"]))} for f in frames]
    (output / "provider-response.json").write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n")
    (output / "provider-trace.txt").write_text(trace + "\n")
    (output / "visual-validation-report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return report


def cli() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("spec", type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--provider", choices=["auto", "codex_cli", "ollama"], default="auto")
    p.add_argument("--model", help=f"Required for Ollama; Codex defaults to {DEFAULT_CODEX_MODEL}")
    p.add_argument("--timeout", type=int, default=600)
    p.add_argument("--scheduler-wait", type=int, default=3600)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--corrective-prompt", action="store_true")
    p.add_argument("--max-corrective-retries", type=int, default=0)
    p.add_argument("--correction-attempt", type=int, default=0, help="Zero-based correction round already completed")
    args = p.parse_args()
    try:
        report = run(args.spec, args.output, args.provider, args.model, args.timeout, args.dry_run, args.corrective_prompt, args.max_corrective_retries, args.scheduler_wait, args.correction_attempt)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if args.dry_run or report.get("outcome") in {"PASS", "WARN"} else 2
    except (ValidationError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"vision-validator: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(cli())

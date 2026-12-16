"""Project animation routing: explicit rig authoring, never silent video fallback."""
def rigged_enabled(manifest):
    return manifest.get("retry_policy", {}).get("rigged_animation_enabled") is True

def is_character_animation(job):
    return job.get("kind") not in ("ambient", "existing_family", "native_mirror", "character_design", "pose") and not job.get("id", "").endswith("_pose") and (
        job.get("generation_engine") in ("ltx", "h3") or "spec" in job or "from_pose" in job or job.get("kind") in ("animation_spec", "animation_transition"))

def requires_rig_authoring(manifest, job, row):
    if not rigged_enabled(manifest) or not is_character_animation(job):
        return False
    if row.get("group") not in ("Queued", "Owner actions", "Resource wait", "Validation backlog"):
        return False
    if row.get("status") in ("APPROVAL_PENDING", "VALIDATION_PROBE", "TERA_HEALTH_PROBE"):
        return False
    retry = row.get("auto_retry") or {}
    if retry.get("engine") == "cpu" or retry.get("review_only") or retry.get("validation_probe") or retry.get("historical_recovery") or retry.get("evidence"):
        return False
    if row.get("planned_engine") == "cpu":
        return False
    return True

def require_video_allowed(manifest):
    if rigged_enabled(manifest):
        raise RuntimeError("Rigged animation mode: author a rigged candidate; automatic LTX/H3 generation is disabled")

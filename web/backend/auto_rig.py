"""Front-facing rig proposals from approved or explicitly reviewed flat artwork."""
import base64
import binascii
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from studio_jobs import conflict, invalid


def run(store, args):
    python = store.root / "tools/sprite-processor/.venv/bin/python"
    tool = store.root / "tools/rig-animation/auto_rig_front.py"
    try:
        result = subprocess.run([str(python), str(tool), *map(str, args)],
                                capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        invalid("Rig proposal timed out")
    if result.returncode:
        invalid((result.stderr or "Rig proposal failed")[-700:])
    return json.loads(result.stdout)


def source_for(store, job, project):
    if project is None:
        invalid("Select a project first")
    with store.tx() as c:
        store.allowed_roots(c, project)
    source = store.approved_image(job)
    if source["project_id"] not in (None, project):
        conflict("Reference belongs to another project")
    return source


def imported_source(store, name, project):
    if project is None:
        invalid("Select a project first")
    with store.tx() as c:
        store.allowed_roots(c, project)
    if not re.fullmatch(r"[0-9a-f]{32}\.(png|jpg|jpeg|webp)", name):
        invalid("Invalid imported image ID")
    folder = (store.root / "outputs/reference-imports").resolve()
    path = folder / name
    if path.is_symlink() or not path.is_file() or path.resolve().parent != folder:
        invalid("Imported image not found")
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "project_id": project, "title": name, "authority": "user_reviewed_import"}


@contextmanager
def mask_file(mask_png):
    if mask_png is None:
        yield None
        return
    if len(mask_png) > 24 * 1024 * 1024:
        invalid("Mask exceeds size limit")
    try:
        data = base64.b64decode(mask_png, validate=True)
    except (ValueError, binascii.Error):
        invalid("Invalid mask encoding")
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        invalid("Expected a PNG mask")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "mask.png"
        path.write_bytes(data)
        yield path


def analyze_source(store, source):
    return {**run(store, ["analyze", source["path"], "--mask-preview"]), "source": source}


def analyze(store, job, project):
    return analyze_source(store, source_for(store, job, project))


def build_source(store, source, project, character, garment, landmarks, mask_png=None):
    output = store.root / "outputs/auto-rigs" / uuid.uuid4().hex
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory() as tmp, mask_file(mask_png) as mask:
            points = Path(tmp) / "landmarks.json"
            points.write_text(json.dumps(landmarks, allow_nan=False))
            args = ["build", source["path"], "--output", output, "--character", character,
                    "--garment", garment, "--landmarks", points]
            if mask:
                args += ["--mask", mask]
            result = run(store, args)
            if mask:
                shutil.copy2(mask, output / "artist-mask.png")
        python = store.root / "tools/sprite-processor/.venv/bin/python"
        renderer = store.root / "tools/rig-animation/render_rig_animation.py"
        check = subprocess.run([str(python), str(renderer), result["clip"], "--dry-run"],
                               capture_output=True, text=True, timeout=120)
        if check.returncode:
            invalid((check.stderr or "Rig preflight failed")[-700:])
        (output / "provenance.json").write_text(json.dumps({
            "source": source, "project_id": project, "status": "REVIEW_REQUIRED",
            "preflight": json.loads(check.stdout)}, indent=2))
        return {**result, "preflight": json.loads(check.stdout)}
    except BaseException:
        shutil.rmtree(output, ignore_errors=True)
        raise


def build(store, job, project, character, garment, landmarks, mask_png=None):
    return build_source(store, source_for(store, job, project), project, character,
                        garment, landmarks, mask_png)

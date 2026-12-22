"""Preview and save reproducible, project-scoped sprite correction passes."""
import hashlib
import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

from animation_editor import resolve_input


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def project_root(store, project_id):
    with store.tx() as c:
        _, project = store.allowed_roots(c, project_id)
    return Path(project["root"]).resolve()


def catalogs(store, project_id):
    root = project_root(store, project_id)
    base = root / "assets/art/characters"
    items = []
    if base.is_dir():
        for p in sorted(base.glob("*/consistency_profile.json")):
            if p.is_symlink() or not p.resolve().is_relative_to(root):
                continue
            try:
                d = json.loads(p.read_text())
                items.append({"path": str(p), "name": d.get("name", p.parent.name),
                              "entries": len(d["entries"])})
            except (OSError, ValueError, KeyError):
                continue
    return items


def profile_path(store, project_id, path):
    p = resolve_input(store, project_id, path, {".json"})
    if str(p) not in {x["path"] for x in catalogs(store, project_id)}:
        raise ValueError("Select a project character correction profile")
    return p


def load(store, project_id, path):
    p = profile_path(store, project_id, path)
    return {"path": str(p), "sha256": sha(p), "profile": json.loads(p.read_text())}


def folder(store, project_id, run_id):
    if not isinstance(run_id, str) or len(run_id) != 32 or any(c not in "0123456789abcdef" for c in run_id):
        raise ValueError("Invalid correction run")
    return store.state / "sprite-corrections" / str(project_id) / run_id


def preview(store, project_id, path, digest, overrides):
    p = profile_path(store, project_id, path)
    if sha(p) != digest:
        raise ValueError("Profile changed. Reload before previewing.")
    d = json.loads(p.read_text())
    entries = {e["path"]: e for e in d["entries"]}
    if len(entries) != len(d["entries"]) or set(overrides) - set(entries):
        raise ValueError("Invalid correction entries")
    for name, changes in overrides.items():
        if set(changes) - {"start", "end"}:
            raise ValueError("Only scale and offset can be edited")
        for key, value in changes.items():
            if not isinstance(value, dict) or set(value) - {"scale", "dx", "dy"}:
                raise ValueError("Invalid transform")
            entries[name][key] = value
    run_id = uuid.uuid4().hex
    work = folder(store, project_id, run_id)
    work.mkdir(parents=True)
    try:
        spec = work / "input.json"
        spec.write_text(json.dumps(d, indent=2) + "\n")
        python = store.root / "tools/sprite-processor/.venv/bin/python"
        script = store.root / "tools/sprite-processor/normalize_character.py"
        proc = subprocess.run([str(python), str(script), str(spec), str(work / "result"),
                               "--root", str(p.parent)], capture_output=True, text=True, timeout=300)
        if proc.returncode:
            raise ValueError("Correction failed. " + proc.stderr[-700:])
        report = json.loads((work / "result/report.json").read_text())
        meta = {"profile": str(p), "profile_sha256": digest, "status": "preview"}
        (work / "run.json").write_text(json.dumps(meta))
        return {"id": run_id, "report": report}
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise


def save(store, project_id, run_id):
    work = folder(store, project_id, run_id)
    meta = json.loads((work / "run.json").read_text())
    if meta["status"] != "preview":
        raise ValueError("This correction was already saved")
    p = profile_path(store, project_id, meta["profile"])
    if sha(p) != meta["profile_sha256"]:
        raise ValueError("Profile changed. Create a new preview.")
    result = work / "result"
    report = json.loads((result / "report.json").read_text())
    d = json.loads((result / "profile.json").read_text())
    base = p.parent.resolve()
    def scoped(relative):
        q = (base / relative).resolve()
        if Path(relative).is_absolute() or not q.is_relative_to(base):
            raise ValueError("Unsafe profile path")
        return q
    if sha(scoped(d["palette"])) != report["palette_sha256"]:
        raise ValueError("Palette changed. Create a new preview.")
    for entry in report["entries"]:
        src = (scoped(d["source_root"]) / entry["path"]).resolve()
        out = (result / entry["path"]).resolve()
        if not src.is_relative_to(base) or not out.is_relative_to(result.resolve()):
            raise ValueError("Unsafe correction path")
        if sha(src) != entry["source_sha256"] or sha(out) != entry["output_sha256"]:
            raise ValueError("Source or preview changed. Create a new preview.")
    dest = store.root / "outputs/sprite-corrections" / str(project_id) / run_id
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        raise ValueError("Correction output already exists")
    os.rename(result, dest)
    meta.update(status="saved", output=str(dest))
    (work / "run.json").write_text(json.dumps(meta))
    return {"output": str(dest)}


def contact_sheet(store, project_id, run_id):
    work = folder(store, project_id, run_id)
    meta = json.loads((work / "run.json").read_text())
    base = Path(meta["output"]) if meta["status"] == "saved" else work / "result"
    return base / "contact_sheet.png"


def motions(store, project_id, path):
    p = profile_path(store, project_id, path)
    catalog = json.loads((p.parent / "motion_catalog.json").read_text())
    manifest = json.loads((p.parent / "manifest.json").read_text())
    items = dict(catalog["motions"])
    for view, image in catalog.get("stills", {}).items():
        items["still_" + view] = {"path": image, "frames": 1, "fps": 1,
            "loop": False, "reverse": False, "sha256": manifest["files_sha256"][image]}
    for key, item in items.items():
        image = (p.parent / item["path"]).resolve()
        if Path(item["path"]).is_absolute() or not image.is_relative_to(p.parent.resolve()):
            raise ValueError("Unsafe motion path")
        if not image.is_file() or image.suffix.lower() != ".png":
            raise ValueError("Missing motion sheet")
    return {"cell": catalog["cell"], "columns": catalog["columns"], "motions": items}


def motion_media(store, project_id, path, key):
    p = profile_path(store, project_id, path)
    item = motions(store, project_id, path)["motions"].get(key)
    if not item:
        raise ValueError("Unknown motion")
    image = (p.parent / item["path"]).resolve()
    if sha(image) != item["sha256"]:
        raise ValueError("Motion sheet changed. Update the game motion catalog.")
    return image

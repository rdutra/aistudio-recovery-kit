"""Read the Studio image guidance for standalone FLUX jobs without modifying Studio."""
import hashlib
import json
import os
import sqlite3
from pathlib import Path


def load(project_id, root=None, state=None):
    root = Path(root or Path(__file__).resolve().parents[2]).resolve()
    state = Path(state or os.environ.get("AISTUDIO_STATE_DIR", root / ".studio")).resolve()
    db = state / "studio.sqlite3"
    if not db.is_file():
        raise ValueError("Studio database not found")
    with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as c:
        project = c.execute("SELECT root FROM projects WHERE id=?", (project_id,)).fetchone()
        if not project:
            raise ValueError("Project not registered")
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "image_art_direction" not in tables:
            return None
        row = c.execute("SELECT style_id,revision,digest FROM image_art_direction WHERE project_root=?",
                        (project[0],)).fetchone()
        if not row:
            return None
        item = c.execute("""SELECT definition,digest FROM library_revisions
            WHERE project_root=? AND kind='style' AND id=? AND revision=?""",
            (project[0], row[0], row[1])).fetchone()
    if not item or item[1] != row[2]:
        raise ValueError("Selected style revision is missing or changed")
    style = json.loads(item[0])
    encoded = json.dumps(style, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    if hashlib.sha256(encoded).hexdigest() != row[2]:
        raise ValueError("Style revision integrity failed")
    for ref in (style.get("reference"), style.get("palette")):
        if ref:
            p = Path(ref["path"]).resolve(strict=True)
            if not p.is_relative_to(root / "outputs/character-library") or hashlib.sha256(p.read_bytes()).hexdigest() != ref["sha256"]:
                raise ValueError("Style reference integrity failed")
    return {k: style.get(k) for k in ("id", "revision", "name", "description", "reference")} | {"digest": row[2]}

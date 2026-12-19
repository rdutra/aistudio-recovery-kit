"""Project default for future image generation, pinned to an immutable style revision."""
import hashlib
import json
import re
from pathlib import Path

import character_library as library


def schema(c):
    c.execute("""CREATE TABLE IF NOT EXISTS image_art_direction(
        project_root TEXT PRIMARY KEY, style_id TEXT NOT NULL,
        revision TEXT NOT NULL, digest TEXT NOT NULL)""")


def selection(c, store, project):
    if not project:
        return None
    schema(c)
    row = c.execute("SELECT * FROM image_art_direction WHERE project_root=?",
                    (project["root"],)).fetchone()
    if not row:
        return None
    style = library.read(c, project["root"], "style", row["style_id"], row["revision"])
    if style["digest"] != row["digest"] or not library.health(store, project, style):
        raise ValueError("Image art direction integrity failed; select a healthy style revision")
    return {"id": style["id"], "revision": style["revision"], "digest": style["digest"],
            "name": style["name"], "description": style["description"],
            "reference": style.get("reference")}


def select(store, project, choice):
    with store.tx() as c:
        schema(c)
        if choice is None:
            c.execute("DELETE FROM image_art_direction WHERE project_root=?", (project["root"],))
            return None
        style = library.read(c, project["root"], "style", choice["id"], choice["revision"])
        if style["digest"] != choice["digest"] or not library.health(store, project, style):
            raise ValueError("Style revision changed or reference integrity failed")
        c.execute("""INSERT INTO image_art_direction VALUES(?,?,?,?)
          ON CONFLICT(project_root) DO UPDATE SET style_id=excluded.style_id,
          revision=excluded.revision,digest=excluded.digest""",
          (project["root"], style["id"], style["revision"], style["digest"]))
        return selection(c, store, project)


def clean_image_correction(base, direction):
    """Remove legacy appended reviews before submitting a new image attempt."""
    base = re.split(r"\n\s*Correction requested:", base, maxsplit=1, flags=re.I)[0].strip()
    # Older wizard drafts used this wording alongside the project style.
    if direction:
        base = re.sub(r"2D graphic novel (?:game )?character art", "character art", base, flags=re.I)
        base = re.split(r"\n\s*Project art direction \(", base, maxsplit=1, flags=re.I)[0].strip()
    return base


def prompt(base, direction, style_reference=False, render_finish="project"):
    if render_finish == "clean_edges":
        text = base + ("\nRendering finish: clean flat 2D illustration with crisp, smooth contours and continuous edges. "
            "Use broad solid colors and restrained, simple shading. Preserve the reference's proportions and muted palette. "
            "Avoid visible pixel blocks, stair-step edges, texture, gradients and fine clothing details.")
        if direction:
            description = direction["description"]
            description = re.sub(r"low-resolution pixel art", "clean flat 2D illustration", description, flags=re.I)
            description = re.sub(r"blocky pixel-defined silhouettes", "simple readable silhouettes", description, flags=re.I)
            text += "\nProject style guidance, with smooth contours:\n" + description
        if style_reference:
            text += "\nUse the sample for proportions and color relationships. Render edges smoothly."
        return text
    if not direction:
        return base
    text = base + "\n\nProject art direction (" + direction["name"] + " · " + direction["revision"] + "):\n" + direction["description"]
    if style_reference:
        text += "\nUse the reference as the guide for rendering style, shape simplicity, edge treatment and shading. Follow the requested character identity and clothing."
    return text


def attach(store, c, project, params, inputs, job_id):
    """Called after normal input snapshotting. Preserve user identity reference priority."""
    direction = selection(c, store, project)
    if not direction:
        return
    ref = direction.get("reference")
    if ref:
        # Snapshot into the same immutable job input directory as other inputs.
        # The style library already verifies the source hash.
        import shutil
        folder = store.state / "job-inputs" / job_id
        source = Path(ref["path"])
        dest = folder / ("art-direction" + source.suffix.lower())
        shutil.copyfile(source, dest)
        if library.sha(dest) != ref["sha256"]:
            raise ValueError("Art direction reference changed during snapshot")
        inputs.append({"name": source.name, "path": str(dest), "sha256": ref["sha256"]})
        direction = {**direction, "reference": {"path": str(dest), "sha256": ref["sha256"]}}
    params["art_direction"] = direction

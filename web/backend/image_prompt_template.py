"""Project defaults for composing image prompts. Job snapshots remain immutable."""
import hashlib
import json

DEFAULT_TEMPLATE = ("Create the following game artwork:\n{subject}\n"
                    "Keep shapes readable at game scale and maintain consistent proportions.")
FINISHES = ("project", "clean_edges")


def schema(c):
    c.execute("""CREATE TABLE IF NOT EXISTS image_prompt_templates(
        project_root TEXT PRIMARY KEY, template TEXT NOT NULL, finish TEXT NOT NULL)""")


def validate(template, finish):
    if not isinstance(template, str) or not 1 <= len(template) <= 4000 or template.count("{subject}") != 1:
        raise ValueError("Template must contain exactly one {subject} placeholder and be at most 4000 characters.")
    if finish not in FINISHES:
        raise ValueError("Unknown rendering finish.")


def read(c, project):
    schema(c)
    row = c.execute("SELECT template,finish FROM image_prompt_templates WHERE project_root=?",
                    (project["root"],)).fetchone() if project else None
    template, finish = (row["template"], row["finish"]) if row else (DEFAULT_TEMPLATE, "project")
    validate(template, finish)
    digest = hashlib.sha256(json.dumps([template, finish], ensure_ascii=False).encode()).hexdigest()
    return {"template": template, "finish": finish, "digest": digest}


def save(store, project, template, finish):
    validate(template, finish)
    with store.tx() as c:
        schema(c)
        c.execute("""INSERT INTO image_prompt_templates VALUES(?,?,?)
            ON CONFLICT(project_root) DO UPDATE SET template=excluded.template,finish=excluded.finish""",
            (project["root"], template, finish))
        return read(c, project)


def attach(c, project, params):
    settings = read(c, project)
    params["prompt_template"] = {"template": settings["template"], "digest": settings["digest"]}
    params["render_finish"] = params.get("render_finish") or settings["finish"]


def compose(subject, snapshot):
    return snapshot["template"].replace("{subject}", subject, 1) if snapshot else subject

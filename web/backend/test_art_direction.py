import json
import sys
import tempfile
import unittest
from pathlib import Path

import base64
from studio_jobs import Store, Submit
import character_library as library
import art_direction
import image_prompt_template as templates
from studio_worker import build_command


class ArtDirectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.project_root = self.root / "game"
        self.project_root.mkdir()
        self.store = Store(self.root, self.root / "state")
        with self.store.tx() as c:
            c.execute("INSERT INTO projects VALUES(1,'Game',?,NULL,'godot')", (str(self.project_root),))
            c.execute("INSERT INTO projects VALUES(2,'Other',?,NULL,'godot')", (str(self.root),))
            self.project = c.execute("SELECT * FROM projects WHERE id=1").fetchone()
        self.ref = self.project_root / "style.png"
        self.ref.write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="))
        self.style = library.create(self.store, self.project, "style", library.StyleInput(
            id="ink", revision="r001", name="Ink", authority="Owner supplied",
            description="Flat shading, restrained colors", reference={"path": str(self.ref)}))
        art_direction.select(self.store, self.project, self.style)

    def submit(self, project=1, reference=None):
        return self.store.submit(Submit(title="HR lady", kind="image", project_id=project,
            params={"prompt": "HR lady standing", "reference": reference}))

    def test_pinned_guidance_and_identity_priority(self):
        j = self.submit(reference=str(self.ref))
        p = j["params"]
        self.assertEqual(p["preset"], "flux3_base_q4")
        self.assertEqual(p["art_direction"]["digest"], self.style["digest"])
        self.assertNotEqual(p["art_direction"]["reference"]["path"], str(self.ref))
        out = self.root / "out"; out.mkdir()
        with self.store.tx() as c:
            row = self.store.row(c, j["id"])
        cmd, env = build_command(self.store, row, out)
        self.assertIn("Flat shading", (out / "prompt.txt").read_text())
        self.assertIn("Use the reference as the guide for rendering style", (out / "prompt.txt").read_text())
        self.assertEqual(cmd[cmd.index("--reference")+1], p["reference"])
        self.assertNotIn("AISTUDIO_ART_DIRECTION", env)
        art_direction.select(self.store, self.project, None)
        self.assertNotIn("art_direction", self.submit()["params"])
        self.assertEqual(p["art_direction"]["digest"], self.style["digest"])

    def test_scope_and_reference_fallback(self):
        self.assertNotIn("art_direction", self.submit(2)["params"])
        j = self.submit()
        out = self.root / "out"; out.mkdir()
        with self.store.tx() as c:
            row = self.store.row(c, j["id"])
        cmd, _ = build_command(self.store, row, out)
        self.assertEqual(cmd[cmd.index("--reference")+1], j["params"]["art_direction"]["reference"]["path"])
        self.assertIn("Use the reference as the guide for rendering style", (out / "prompt.txt").read_text())

    def test_explicit_distilled_model_is_preserved(self):
        j = self.store.submit(Submit(title="Fast", kind="image", project_id=1,
            params={"prompt":"HR lady", "preset":"flux3_distilled_q4"}))
        out=self.root/"out";out.mkdir()
        with self.store.tx() as c:
            cmd,_=build_command(self.store,self.store.row(c,j["id"]),out)
        self.assertEqual(cmd[cmd.index("--preset")+1],"flux3_distilled_q4")

    def test_clean_edges_finish_avoids_pixel_grid_instruction(self):
        text=art_direction.prompt("HR lady, plain clothes", {"name":"Pixel art","revision":"r001",
            "description":"Blocky pixel-defined silhouettes"}, True, "clean_edges")
        self.assertIn("smooth contours",text)
        self.assertNotIn("Blocky pixel-defined silhouettes",text)

    def test_project_template_is_pinned_and_finish_can_be_overridden(self):
        templates.save(self.store,self.project,"Asset: {subject}\nPlain shapes","clean_edges")
        j=self.submit()
        self.assertEqual(j["params"]["render_finish"],"clean_edges")
        templates.save(self.store,self.project,"New: {subject}","project")
        self.assertEqual(templates.compose(j["params"]["prompt"],j["params"]["prompt_template"]),
                         "Asset: HR lady standing\nPlain shapes")
        out=self.root/"out";out.mkdir()
        with self.store.tx() as c:
            row=self.store.row(c,j["id"])
            build_command(self.store,row,out)
        text=(out/"prompt.txt").read_text()
        self.assertIn("Asset: HR lady standing",text)
        self.assertIn("Flat shading, restrained colors",text)
        override=self.store.submit(Submit(title="Override",kind="image",project_id=1,
            params={"prompt":"test","render_finish":"clean_edges"}))
        self.assertEqual(override["params"]["render_finish"],"clean_edges")
        with self.store.tx() as c:
            other=c.execute("SELECT * FROM projects WHERE id=2").fetchone()
            self.assertEqual(templates.read(c,other)["finish"],"project")

    def test_template_validation(self):
        for value in ("missing","{subject} {subject}",""):
            with self.assertRaises(ValueError):
                templates.save(self.store,self.project,value,"project")
        with self.assertRaises(ValueError):
            templates.save(self.store,self.project,"{subject}","unknown")

    def test_legacy_correction_cleanup(self):
        base = "HR woman in 2D graphic novel game character art.\nCorrection requested: too detailed\nCorrection requested: plain"
        self.assertEqual(art_direction.clean_image_correction(base, self.style), "HR woman in character art.")
        self.assertIn("graphic novel", art_direction.clean_image_correction(base, None))

    def test_standalone_reader_matches_studio(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/phosphene-client"))
        try:
            import project_art_direction
            d = project_art_direction.load(1, self.root, self.store.state)
            self.assertEqual(d["digest"], self.style["digest"])
            self.assertEqual(d["description"], "Flat shading, restrained colors")
            self.assertIsNone(project_art_direction.load(2, self.root, self.store.state))
        finally:
            sys.path.pop(0)

    def test_changed_style_reference_blocks_new_jobs(self):
        with self.store.tx() as c:
            style = library.read(c, self.project["root"], "style", "ink", "r001")
        Path(style["reference"]["path"]).write_bytes(b"changed")
        with self.assertRaises(Exception):
            self.submit()


if __name__ == "__main__":
    unittest.main()

import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("install_skills", Path(__file__).with_name("install-skills.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class SkillInstallerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.src = self.root / "repo/.agents/skills"
        self.dest = self.root / "global"
        self.backup = self.root / "backup"
        self.dest.mkdir()
        self.skill = self.src / "example"
        self.skill.mkdir(parents=True)
        (self.skill / "SKILL.md").write_text("canonical")
        self.target = self.dest / "example"

    def run_install(self, **opts):
        return mod.install(self.src, self.dest, self.backup, **opts)

    def test_fresh_idempotent_and_unrelated(self):
        unrelated = self.dest / "unrelated"
        unrelated.mkdir()
        self.assertEqual(self.run_install(dry_run=True), 0)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.run_install(check=True), 1)
        self.assertEqual(self.run_install(), 0)
        self.assertEqual(self.run_install(), 0)
        self.assertEqual(self.run_install(check=True), 0)
        self.assertEqual(self.target.resolve(), self.skill.resolve())
        self.assertTrue(unrelated.is_dir())
        self.assertFalse(self.backup.exists())

    def test_identical_copy_backed_up(self):
        self.target.mkdir()
        (self.target / "SKILL.md").write_text("canonical")
        self.assertEqual(self.run_install(), 0)
        self.assertTrue(self.target.is_symlink())
        self.assertEqual(next(self.backup.glob("*/example/SKILL.md")).read_text(), "canonical")

    def test_conflict_preserved_unless_explicit(self):
        self.target.mkdir()
        (self.target / "SKILL.md").write_text("local edits")
        self.assertEqual(self.run_install(), 1)
        self.assertFalse(self.target.is_symlink())
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.run_install(backup_conflicts=True), 0)
        self.assertEqual(next(self.backup.glob("*/example/SKILL.md")).read_text(), "local edits")

    def test_broken_link(self):
        self.target.symlink_to(self.root / "missing")
        self.assertEqual(self.run_install(), 1)
        self.assertEqual(self.run_install(backup_conflicts=True), 0)
        self.assertTrue((next(self.backup.iterdir()) / "example").is_symlink())
        self.assertEqual(self.run_install(check=True), 0)

    def test_selective_install_is_additive(self):
        other=self.src/"other";other.mkdir();(other/"SKILL.md").write_text("other")
        self.assertEqual(self.run_install(names={"example"}),0)
        self.assertTrue(self.target.is_symlink())
        self.assertFalse((self.dest/"other").exists())
        self.assertEqual(self.run_install(names={"other"}),0)
        self.assertTrue(self.target.is_symlink())
        self.assertTrue((self.dest/"other").is_symlink())

    def test_versioned_pack_selection(self):
        import sys
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        from skill_catalog import load,selected_names
        doc=load(mod.ROOT)
        self.assertEqual(len(selected_names(doc)),39)
        self.assertEqual(len(selected_names(doc,"generic")),24)
        self.assertEqual(len(selected_names(doc,"godot")),39)
        self.assertEqual(len(selected_names(doc,packs=["core"])),6)
        self.assertEqual(len(selected_names(doc,packs=["godot"])),15)
        self.assertFalse(any(s.startswith("godot-") for s in selected_names(doc,"unity")))
        with self.assertRaises(ValueError):selected_names(doc,"bad")
        with self.assertRaises(ValueError):selected_names(doc,packs=["bad"])

    def test_preflight_no_partial_install(self):
        other = self.src / "aaa"
        other.mkdir()
        (other / "SKILL.md").write_text("other")
        self.target.write_text("collision")
        self.assertEqual(self.run_install(), 1)
        self.assertFalse((self.dest / "aaa").exists())


if __name__ == "__main__":
    unittest.main()

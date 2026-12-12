import fcntl
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
import app as studio


class ControlCenterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.outputs = self.root / "outputs"
        self.outputs.mkdir()
        self.skills = self.root / "skills"
        self.skills.mkdir()
        self.project = self.root / "game"
        self.project.mkdir()
        self.patch = patch.multiple(studio, ROOT=self.root, STATE=self.root / "state",
                                    OUTPUTS=self.outputs, SKILLS=self.skills)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.client = TestClient(studio.app, base_url="http://localhost")
        self.addCleanup(self.client.close)
        self.headers = {"X-AIStudio": "1"}

    def register(self, **kwargs):
        payload = {"name": "Example project", "root": str(self.project), **kwargs}
        return self.client.post("/api/projects", json=payload, headers=self.headers)

    def test_project_persistence_and_safe_removal(self):
        asset = self.project / "assets"
        asset.mkdir()
        r = self.register(asset_root=str(asset))
        self.assertEqual(r.status_code, 201)
        project_id = r.json()["id"]
        with TestClient(studio.app, base_url="http://localhost") as second:
            self.assertEqual(second.get("/api/projects").json()[0]["id"], project_id)
        self.assertEqual(self.register().status_code, 409)
        self.assertEqual(self.client.delete(f"/api/projects/{project_id}", headers=self.headers).status_code, 200)
        self.assertTrue(asset.is_dir())
        self.assertEqual(self.client.get("/api/projects").json(), [])

    def test_engine_profiles_and_edit(self):
        self.assertEqual(self.register(engine="not-an-engine").status_code,422)
        p=self.register(engine="unity").json()
        self.assertEqual(p["engine"],"unity")
        self.assertEqual(self.client.get("/api/projects").json()[0]["engine"],"unity")
        url=f"/api/projects/{p['id']}/engine"
        self.assertEqual(self.client.post(url,json={"engine":"godot"}).status_code,403)
        r=self.client.post(url,json={"engine":"godot"},headers=self.headers)
        self.assertEqual(r.json()["engine"],"godot")
        self.assertEqual(r.json()["root"],p["root"])
        self.assertEqual(self.client.post(url,json={"engine":"bad"},headers=self.headers).status_code,422)
        self.assertEqual(self.client.post("/api/projects/999/engine",json={"engine":"generic"},headers=self.headers).status_code,404)
        self.assertEqual(list(self.project.iterdir()),[])

    def test_legacy_project_migration_preserves_ids_and_queue(self):
        from studio_jobs import Store
        store=Store(self.root,self.root/"state")
        with store.tx() as c:
            c.execute("INSERT INTO projects(id,name,root,created_at) VALUES(42,'Legacy',?,'2026-01-01')",(str(self.project),))
            c.execute("UPDATE studio_queue SET paused=0 WHERE id=1")
        r=self.client.get("/api/projects").json()[0]
        self.assertEqual((r["id"],r["engine"],r["root"]),(42,"generic",str(self.project)))
        self.assertEqual(self.client.get("/api/projects").json()[0],r)
        with store.tx() as c:self.assertEqual(c.execute("SELECT paused FROM studio_queue").fetchone()[0],0)

    def test_pack_catalog_and_skill_membership(self):
        catalog=Path(studio.__file__).resolve().parents[2]/".agents/skill-packs.json"
        (self.root/".agents").mkdir();(self.root/".agents/skill-packs.json").write_bytes(catalog.read_bytes())
        r=self.client.get("/api/skill-packs").json()
        self.assertEqual(sum(len(p["skills"]) for p in r["packs"]),39)
        self.assertEqual({e["id"] for e in r["engines"]},set(studio.Engine.__args__))
        p=self.skills/"generate-game-art";p.mkdir();(p/"SKILL.md").write_text("# Art")
        self.assertEqual(self.client.get("/api/skills").json()[0]["pack"],"core")

    def test_project_requires_existing_root_and_scoped_assets(self):
        self.assertEqual(self.register(root="relative").status_code, 422)
        self.assertEqual(self.register(asset_root=str(self.root)).status_code, 422)
        self.assertEqual(self.register(name=" ").status_code, 422)

    def test_mutations_require_header_and_same_origin(self):
        payload = {"name":"Example","root":str(self.project)}
        self.assertEqual(self.client.post("/api/projects",json=payload).status_code,403)
        self.assertEqual(self.client.post("/api/projects",json=payload,headers={**self.headers,"Origin":"https://untrusted.example"}).status_code,403)
        self.assertEqual(self.client.get("/api/projects",headers={"Host":"evil.example"}).status_code,400)

    def test_asset_browse_and_path_containment(self):
        media = self.outputs / "sample.png"
        media.write_bytes(b"test")
        secret = self.root / "outside.png"
        secret.write_bytes(b"outside")
        (self.outputs / "escape.png").symlink_to(secret)
        (self.outputs / "manifest.json").write_text(json.dumps({"status":"PASS","api_key":"secret"}))
        self.assertEqual(self.client.get("/api/assets").json()["matched"],1)
        self.assertEqual(self.client.get("/api/assets",params={"q":"absent"}).json()["matched"],0)
        self.assertEqual(self.client.get("/api/assets/media",params={"path":"sample.png"}).content,b"test")
        for path in ("../outside.png","escape.png",str(secret),"manifest.json"):
            self.assertEqual(self.client.get("/api/assets/media",params={"path":path}).status_code,404)
        report = self.client.get("/api/assets/detail",params={"path":"sample.png"}).json()["reports"][0]["fields"]
        self.assertEqual(report,{"status":"PASS"})

    def test_project_asset_scope(self):
        p = self.project / "assets"; p.mkdir()
        (p/"example.wav").write_bytes(b"audio")
        project_id=self.register(asset_root=str(p)).json()["id"]
        self.assertEqual(self.client.get("/api/assets",params={"project_id":project_id,"media_type":"audio"}).json()["matched"],1)
        self.assertEqual(self.client.get("/api/assets").json()["matched"],0)

    def test_implicit_assets_are_project_scoped(self):
        a=self.project/'assets';a.mkdir();(a/'only-game.png').write_bytes(b'game')
        (self.outputs/'other-project.png').write_bytes(b'other')
        p=self.register().json();params={'project_id':p['id']}
        response=self.client.get('/api/assets',params=params).json()
        self.assertEqual(response['root'],str(a.resolve()));self.assertEqual([x['path'] for x in response['items']],['only-game.png'])
        self.assertEqual(self.client.get('/api/assets/media',params={**params,'path':'only-game.png'}).content,b'game')
        self.assertEqual(self.client.get('/api/assets/media',params={**params,'path':'other-project.png'}).status_code,404)
        self.assertEqual(self.client.get('/api/assets/detail',params={**params,'path':'other-project.png'}).status_code,404)
        self.assertEqual(self.client.get('/api/assets',params={'project_id':999}).status_code,404)
        (a/'only-game.png').unlink();a.rmdir();result=self.client.get('/api/assets',params=params).json();self.assertEqual(result['matched'],0);self.assertFalse(result['directory_exists'])
        a.symlink_to(self.outputs,target_is_directory=True);self.assertEqual(self.client.get('/api/assets',params=params).status_code,403)

    def test_cannot_register_entire_shared_outputs_as_project_assets(self):
        self.assertEqual(self.register(asset_root=str(self.outputs)).status_code,422)

    def test_status_uses_allowlisted_fields_and_offline_states(self):
        ph = {"gpu":{"busy":True},"memory":{"total_gb":24},"current":{"id":"j1","status":"running","command":"secret","progress":{"pct":20,"preview_url":"private"}}}
        with patch.object(studio,"probe",side_effect=lambda url:ph if url==studio.PHOSPHENE else None):
            result=self.client.get("/api/status").json()
        self.assertTrue(result["phosphene"]["reachable"])
        self.assertFalse(result["ace_step"]["reachable"])
        self.assertEqual(result["jobs"][0]["progress"],{"pct":20})
        self.assertNotIn("command",result["jobs"][0])
        self.assertEqual(result["scheduler"],"not_initialized")

    def test_scheduler_held_observation_does_not_release_owner(self):
        lock=self.root/"tools/.gpu-job-scheduler.lock"
        lock.parent.mkdir(); lock.touch()
        self.assertEqual(studio.scheduler_state(),"free")
        with lock.open("rb") as f:
            fcntl.flock(f,fcntl.LOCK_EX)
            self.assertEqual(studio.scheduler_state(),"held")
            self.assertEqual(studio.scheduler_state(),"held")
        self.assertEqual(studio.scheduler_state(),"free")

    def test_skill_inspector(self):
        p=self.skills/"example";p.mkdir()
        (p/"SKILL.md").write_text("---\nname: example\ndescription: >\n  Example description.\n---\n# Example\n")
        self.assertEqual(self.client.get("/api/skills").json()[0]["description"],"Example description.")
        self.assertIn("# Example",self.client.get("/api/skills/example").json()["markdown"])
        self.assertEqual(self.client.get("/api/skills/missing").status_code,404)


if __name__ == "__main__":
    unittest.main()

import json,hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from fastapi.testclient import TestClient
import app
from coverage_registry import Requirement,inspect,report
from studio_jobs import Store

class CoverageTests(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.state=self.root/"state";self.game=self.root/"game";self.game.mkdir()
        self.outputs=self.root/"outputs";self.outputs.mkdir()
        p=patch.multiple(app,ROOT=self.root,STATE=self.state,OUTPUTS=self.outputs);p.start();self.addCleanup(p.stop)
        self.client=TestClient(app.app,base_url="http://localhost");self.addCleanup(self.client.close)
        self.headers={"X-AIStudio":"1"}
        self.project=self.client.post("/api/projects",json={"name":"Fixture","root":str(self.game)},headers=self.headers).json()
        self.url=f"/api/projects/{self.project['id']}/coverage"
        self.req=Requirement(id="walk",title="Walk",priority="P0",manifests=["walk/manifest.json"],probes=[{"path":"player.txt","contains":"play(walk)"}])
    def save(self,req=None):
        return self.client.post(self.url+"/requirements",json=(req or self.req).model_dump(),headers=self.headers)
    def row(self):return self.client.get(self.url).json()["rows"][0]
    def install(self,review_hash="a"*64):
        folder=self.game/"walk";folder.mkdir(exist_ok=True)
        atlas=folder/"sheet_rgba.png";atlas.write_bytes(b"atlas")
        (folder/"manifest.json").write_text(json.dumps({"animation":{"frame_count":4},"source_atlas_sha256":hashlib.sha256(atlas.read_bytes()).hexdigest(),"review":{"manifest_sha256":review_hash}}))
        (self.game/"player.txt").write_text("play(walk)")
    def test_missing_installed_and_binding(self):
        self.assertEqual(self.save().status_code,200);self.assertEqual(self.row()["status"],"missing")
        self.install();self.assertEqual(self.row()["status"],"binding_evidence")
        self.assertEqual(self.row()["files"][0]["integrity"],"verified")
        (self.game/"player.txt").write_text("idle()");self.assertEqual(self.row()["status"],"installed_unbound")
        (self.game/"walk/sheet_rgba.png").write_bytes(b"changed");self.assertEqual(self.row()["status"],"invalid_evidence")
    def test_playtest_is_explicit_and_stale_on_change(self):
        self.save();self.install();r=self.row();payload={"id":"walk","digest":r["digest"],"note":"Observed a walk in the running fixture scene"}
        self.assertFalse(r["playtested"])
        self.assertEqual(self.client.post(self.url+"/playtest",json=payload).status_code,403)
        self.assertEqual(self.client.post(self.url+"/playtest",json=payload,headers=self.headers).status_code,200)
        self.assertTrue(self.row()["playtested"])
        (self.game/"player.txt").write_text("play(walk)\nchanged")
        r=self.row();self.assertFalse(r["playtested"]);self.assertTrue(r["playtest_stale"])
        self.assertEqual(self.client.post(self.url+"/playtest",json=payload,headers=self.headers).status_code,409)
    def test_revision_conflict_and_obsolete_queue(self):
        self.install();r=inspect(self.game,self.req,{"decision":"VISUAL_REJECTED","review_hash":"a"*64},[],{})
        self.assertEqual(r["status"],"revision_conflict")
        r=inspect(self.game,self.req,{"decision":"VISUAL_APPROVED","review_hash":"b"*64},[],{})
        self.assertEqual(r["status"],"revision_conflict")
        req=self.req.model_copy(update={"disposition":"obsolete"})
        r=inspect(self.game,req,{},[{"id":"job","title":"Walk","status":"queued"}],{})
        self.assertEqual(r["status"],"obsolete");self.assertTrue(any("obsolete" in f for f in r["flags"]))
    def test_project_isolation_and_path_escape(self):
        self.assertEqual(self.save(self.req.model_copy(update={"manifests":["../outside.json"]})).status_code,422)
        self.save();other=self.root/"other";other.mkdir()
        p=self.client.post("/api/projects",json={"name":"Other","root":str(other)},headers=self.headers).json()
        self.assertEqual(self.client.get(f"/api/projects/{p['id']}/coverage").json()["rows"],[])
        self.assertEqual(self.client.get("/api/projects/999/coverage").status_code,404)
    def test_direct_lineage_and_queue(self):
        from studio_jobs import Submit
        store=Store(self.root,self.state)
        j=store.submit(Submit(title="walk concept",kind="image",project_id=self.project["id"],params={"prompt":"character"}))
        req=self.req.model_copy(update={"studio_lineage":j["lineage"]})
        self.save(req);r=self.row();self.assertEqual(r["status"],"in_progress");self.assertEqual(r["queue"][0]["id"],j["id"])
        store.cancel(j["id"]);self.assertEqual(self.row()["status"],"missing")

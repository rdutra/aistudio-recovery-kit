import json,shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from fastapi.testclient import TestClient
import app
from studio_jobs import Store

REPO=Path(__file__).resolve().parents[2]
class AnimationEditorTests(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve();self.state=self.root/"state";self.game=self.root/"game";self.game.mkdir()
        self.outputs=self.root/"outputs";self.outputs.mkdir();(self.root/"tools").symlink_to(REPO/"tools",target_is_directory=True)
        self.start=self.game/"start.png";shutil.copy2(REPO/"tools/game-animation/tests/fixtures/designated-smoke-character.png",self.start)
        self.palette=self.game/"palette.json";shutil.copy2(REPO/"tools/sprite-processor/examples/shared_palette_128.json",self.palette)
        p=patch.multiple(app,ROOT=self.root,STATE=self.state,OUTPUTS=self.outputs);p.start();self.addCleanup(p.stop)
        self.client=TestClient(app.app,base_url="http://localhost");self.addCleanup(self.client.close)
        self.headers={"X-AIStudio":"1"}
        self.project=self.client.post("/api/projects",json={"name":"Fixture","root":str(self.game)},headers=self.headers).json()
        self.spec=json.loads((REPO/"tools/game-animation/examples/smoke-test.json").read_text())
        self.spec["starting_image"]=str(self.start);self.spec["palette"]["path"]=str(self.palette)
        self.payload={"project_id":self.project["id"],"spec":self.spec}
    def post(self,op,payload=None,headers=None):
        return self.client.post("/api/animation-editor/"+op,json=self.payload if payload is None else payload,headers=self.headers if headers is None else headers)
    def test_validate_and_submit_immutable(self):
        r=self.post("validate");self.assertEqual(r.status_code,200,r.text);d=r.json();self.assertEqual(d["preflight"]["engine"],"ltx")
        s=Store(self.root,self.state);self.assertEqual(s.listing()["jobs"],[])
        self.assertEqual(list(self.outputs.iterdir()),[])
        r=self.post("submit",{**self.payload,"title":"Smoke","digest":d["digest"]})
        self.assertEqual(r.status_code,201,r.text)
        job=r.json();self.assertEqual(job["status"],"queued")
        snapshot=json.loads(Path(job["params"]["spec_path"]).read_text())
        self.assertEqual(Path(snapshot["starting_image"]).read_bytes(),self.start.read_bytes())
        self.assertTrue(Path(snapshot["palette"]["path"]).is_file())
        self.assertEqual(s.listing()["queue"]["paused"],1)
        self.start.write_bytes(b"changed")
        self.assertNotEqual(Path(snapshot["starting_image"]).read_bytes(),self.start.read_bytes())
        self.assertEqual(list(self.outputs.iterdir()),[])
    def test_changed_input_and_digest_rejected(self):
        d=self.post("validate").json()
        self.palette.write_text(self.palette.read_text()+"\n")
        r=self.post("submit",{**self.payload,"title":"Changed","digest":d["digest"]})
        self.assertEqual(r.status_code,409,r.text)
        self.assertEqual(Store(self.root,self.state).listing()["jobs"],[])
    def test_scope_and_anchor(self):
        p={"project_id":self.project["id"],"scope":"project","kind":"image"}
        r=self.client.get("/api/animation-editor/files",params=p)
        self.assertEqual([a["name"] for a in r.json()["items"]],["start.png"])
        self.assertEqual(self.client.get("/api/animation-editor/image",params={"project_id":self.project["id"],"path":str(self.start)}).status_code,200)
        self.assertEqual(self.client.get("/api/animation-editor/image",params={"path":str(self.start)}).status_code,409)
        self.assertEqual(self.client.get("/api/animation-editor/files",params={**p,"directory":"../"}).status_code,409)
        self.spec["output_requirements"]["anchor"]["px"]=[-1,0]
        self.assertEqual(self.post("validate").status_code,409)
    def test_h3_loop_requires_same_end(self):
        self.spec["generation"]={"engine":"h3","mode":"keyframe","h3_length":"3s","h3_quality":"draft"}
        self.spec["duration_seconds"]=3
        self.spec["end_image"]=str(self.start)
        r=self.post("validate");self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["preflight"]["engine"],"h3")
        self.spec["duration_seconds"]=5
        self.assertEqual(self.post("validate").status_code,409)
        self.spec["duration_seconds"]=3;self.spec.pop("end_image")
        self.assertEqual(self.post("validate").status_code,409)
    def test_invalid_palette_and_mutation_guard(self):
        self.assertEqual(self.post("validate",headers={}).status_code,403)
        self.palette.write_text('{"colors":[]}')
        self.assertEqual(self.post("validate").status_code,409)

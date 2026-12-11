import json,hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from fastapi.testclient import TestClient
import app
import godot_publishing as g
from studio_jobs import Store,Submit,Review

class GodotPublishingTests(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.state=self.root/"state";self.game=self.root/"game";self.game.mkdir()
        (self.game/"project.godot").write_text("config_version=5\n")
        self.outputs=self.root/"outputs";self.outputs.mkdir()
        p=patch.multiple(app,ROOT=self.root,STATE=self.state,OUTPUTS=self.outputs);p.start();self.addCleanup(p.stop)
        self.client=TestClient(app.app,base_url="http://localhost");self.addCleanup(self.client.close)
        self.headers={"X-AIStudio":"1"}
        self.project=self.client.post("/api/projects",json={"name":"Fixture","root":str(self.game),"engine":"godot"},headers=self.headers).json()
        self.url=f"/api/projects/{self.project['id']}/publishing"
        self.store=Store(self.root,self.state)
        j=self.store.submit(Submit(title="Image",kind="image",project_id=self.project["id"],params={"prompt":"test"}))
        self.item=j["id"];self.store.resume();self.store.claim(self.item)
        folder=self.store.output_dir(self.item);folder.mkdir(parents=True,exist_ok=True);(folder/"candidate.png").write_bytes(b"fixture")
        self.artifacts,self.digest=self.store.inventory(self.item)
        self.store.finish(self.item,"review","candidate",self.artifacts,self.digest,"PASS")
        self.payload={"source":"studio","item":self.item,"digest":self.digest}
    def post(self,op,p=None,headers=None):
        return self.client.post(self.url+"/"+op,json=p or self.payload,headers=self.headers if headers is None else headers)
    def approve(self):
        self.store.review(self.item,Review(decision="approve",artifact_digest=self.digest,notes=""))
    def test_gate_and_publish_idempotent(self):
        self.assertEqual(self.post("preview").status_code,409)
        self.approve()
        self.assertEqual(self.post("preview",headers={}).status_code,403)
        p=self.post("preview").json();self.assertEqual(len(p["files"]),2)
        self.assertFalse((self.game/"assets").exists())
        data={**self.payload,"plan_digest":p["plan_digest"]}
        r=self.post("apply",data);self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["status"],"published")
        self.assertEqual((self.game/"assets/aistudio/studio"/self.item/"candidate.png").read_bytes(),b"fixture")
        p=self.post("preview").json();self.assertEqual(p["files"],[])
        self.assertTrue(p["details"]["already_published"])
        self.client.post(f"/api/projects/{self.project['id']}/engine",json={"engine":"unity"},headers=self.headers)
        self.assertEqual(self.post("preview").status_code,409)
        self.assertEqual(self.post("apply",data).status_code,409)
    def test_stale_plan_and_source_changes(self):
        self.approve();p=self.post("preview").json()
        self.assertEqual(self.post("apply",{**self.payload,"plan_digest":"0"*64}).status_code,409)
        (self.store.output_dir(self.item)/"candidate.png").write_bytes(b"modified")
        self.assertEqual(self.post("apply",{**self.payload,"plan_digest":p["plan_digest"]}).status_code,409)
        self.assertFalse((self.game/"assets").exists())
    def test_refuse_overwrite_and_escape(self):
        self.approve();p=self.post("preview").json()
        dest=self.game/p["files"][0]["path"];dest.parent.mkdir(parents=True);dest.write_bytes(b"unrelated")
        self.assertEqual(self.post("apply",{**self.payload,"plan_digest":p["plan_digest"]}).status_code,409)
        self.assertEqual(dest.read_bytes(),b"unrelated")
        with self.assertRaises(ValueError):g.path_in(self.game,"../outside")
        with self.assertRaises(ValueError):g.path_in(self.game,".git/config")
    def test_spriteframes_preserve_existing(self):
        c={"frame_count":2,"columns":2,"rows":1,"cell_size":[8,8],"fps":12,"loop":True}
        a=g.spriteframes([("right_loop","assets/right.png",c)]).decode()
        b=g.spriteframes([("left_loop","assets/left.png",c)],a).decode()
        self.assertIn('&"right_loop"',b);self.assertIn('&"left_loop"',b)
        self.assertIn('Rect2(8, 0, 8, 8)',b)
        with self.assertRaises(ValueError):g.spriteframes([("right_loop","assets/right.png",c)],b)
    def test_rollback_on_second_write(self):
        self.approve();p=self.post("preview").json()
        original=g.atomic
        def fail(path,data):
            if path.resolve()==(self.game/p["files"][1]["path"]).resolve():raise OSError("simulated write failure")
            return original(path,data)
        with patch.object(g,"atomic",side_effect=fail):
            r=self.post("apply",{**self.payload,"plan_digest":p["plan_digest"]})
        self.assertEqual(r.status_code,409)
        self.assertFalse((self.game/p["files"][0]["path"]).exists())
        self.assertEqual(json.loads(next((self.state/"publications").glob("*/*/receipt.json")).read_text())["status"],"rolled_back")

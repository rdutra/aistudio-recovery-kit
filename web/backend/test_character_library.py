import json,shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from fastapi.testclient import TestClient
import app
from studio_jobs import Store

REPO=Path(__file__).resolve().parents[2]
class CharacterLibraryTests(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve();self.state=self.root/"state";self.game=self.root/"game";self.game.mkdir()
        self.outputs=self.root/"outputs";self.outputs.mkdir();(self.root/"tools").symlink_to(REPO/"tools",target_is_directory=True)
        self.start=self.game/"start.png";shutil.copy2(REPO/"tools/game-animation/tests/fixtures/designated-smoke-character.png",self.start)
        self.palette=self.game/"palette.json";shutil.copy2(REPO/"tools/sprite-processor/examples/shared_palette_128.json",self.palette)
        p=patch.multiple(app,ROOT=self.root,STATE=self.state,OUTPUTS=self.outputs);p.start();self.addCleanup(p.stop)
        self.client=TestClient(app.app,base_url="http://localhost");self.addCleanup(self.client.close)
        self.h={"X-AIStudio":"1"}
        self.project=self.client.post("/api/projects",json={"name":"Fixture","root":str(self.game)},headers=self.h).json()
        self.url=f"/api/projects/{self.project['id']}/library"
        self.reg={"width":128,"height":128,"x":64,"y":124,"columns":3,"fps":12}
        self.style={"id":"flat","revision":"v001","name":"Flat","description":"Clean shapes","authority":"Owner selected style","palette":{"path":str(self.palette),"maturity":"reference_derived","note":"Derived fixed colors"},"activate":True}
        self.pose={"id":"standing_front","label":"Front","direction":"front","path":str(self.start),"status":"approved","evidence":"Owner designated exact reference","registration":self.reg}
        self.character={"id":"figure","revision":"r001","name":"Figure","authority":"Owner designated design","style_id":"flat","style_revision":"v001","poses":[self.pose],"activate":True}
    def post(self,path,data,headers=None):
        return self.client.post(self.url+path,json=data,headers=self.h if headers is None else headers)
    def catalog(self):return self.client.get(self.url).json()
    def setup_records(self):
        r=self.post("/styles",self.style);self.assertEqual(r.status_code,201,r.text)
        r=self.post("/characters",self.character);self.assertEqual(r.status_code,201,r.text)
        return self.catalog()["characters"][0]
    def spec(self,c):
        s=json.loads((REPO/"tools/game-animation/examples/smoke-test.json").read_text())
        s.update(character=c["id"],starting_image=c["poses"][0]["path"],orientation="front",character_library={"id":c["id"],"revision":c["revision"],"digest":c["digest"],"start_pose":"standing_front"})
        pal=self.catalog()["styles"][0]["palette"];s["palette"]={"path":pal["path"],"version":pal["version"]}
        return s
    def editor(self,action,data):
        return self.client.post("/api/animation-editor/"+action,json=data,headers=self.h)
    def test_revision_immutable_and_activation(self):
        c=self.setup_records();self.assertTrue(c["active"] and c["healthy"])
        self.assertEqual(self.post("/characters",self.character).status_code,409)
        r=self.post("/characters",{**self.character,"revision":"r002","activate":False});self.assertEqual(r.status_code,201,r.text)
        d=next(x for x in self.catalog()["characters"] if x["revision"]=="r002")
        payload={"kind":"character","id":"figure","revision":"r002","digest":d["digest"],"expected_current":"r001"}
        self.assertEqual(self.post("/activate",payload).status_code,200)
        self.assertEqual(self.post("/activate",payload).status_code,409)
        self.assertEqual([x["revision"] for x in self.catalog()["characters"] if x["active"]],["r002"])
        self.start.write_bytes(b"changed original")
        self.assertTrue(all(x["healthy"] for x in self.catalog()["characters"]))
    def test_editor_pins_and_keeps_existing_snapshot(self):
        c=self.setup_records();s=self.spec(c);p={"project_id":self.project["id"],"spec":s}
        r=self.editor("validate",p);self.assertEqual(r.status_code,200,r.text)
        d=r.json();r=self.editor("submit",{**p,"title":"Figure idle","digest":d["digest"]});self.assertEqual(r.status_code,201,r.text)
        j=r.json();saved=json.loads(Path(j["params"]["spec_path"]).read_text())
        self.assertEqual(saved["character_library"],s["character_library"])
        self.assertEqual(Path(saved["starting_image"]).read_bytes(),self.start.read_bytes())
        self.assertEqual(self.post("/characters",{**self.character,"revision":"r002"}).status_code,201)
        self.assertEqual(self.editor("submit",{**p,"title":"Stale selection","digest":d["digest"]}).status_code,409)
        self.assertEqual(len(Store(self.root,self.state).listing()["jobs"]),1)
        self.assertEqual(Path(saved["starting_image"]).read_bytes(),self.start.read_bytes())
    def test_provisional_pose_and_integrity(self):
        self.assertEqual(self.post("/styles",self.style).status_code,201)
        provisional={**self.pose,"status":"provisional"}
        self.assertEqual(self.post("/characters",{**self.character,"poses":[provisional]}).status_code,409)
        self.assertEqual(self.post("/characters",{**self.character,"poses":[provisional],"activate":False}).status_code,201)
        c=self.catalog()["characters"][0]
        self.assertFalse(c["active"])
        self.assertEqual(self.post("/activate",{"kind":"character","id":"figure","revision":"r001","digest":c["digest"],"expected_current":None}).status_code,409)
        self.assertEqual(self.post("/characters",{**self.character,"revision":"r002","poses":[self.pose,{**provisional,"id":"other"}]}).status_code,201)
        c=next(x for x in self.catalog()["characters"] if x["active"]);s=self.spec(c);s["character_library"]["start_pose"]="other"
        self.assertEqual(self.editor("validate",{"project_id":self.project["id"],"spec":s}).status_code,409)
        Path(c["poses"][0]["path"]).write_bytes(b"corrupted")
        self.assertFalse(next(x for x in self.catalog()["characters"] if x["active"])["healthy"])
    def test_scope_and_guard(self):
        self.assertEqual(self.post("/styles",self.style,headers={}).status_code,403)
        c=self.setup_records();other=self.root/"other";other.mkdir()
        p=self.client.post("/api/projects",json={"name":"Other","root":str(other)},headers=self.h).json()
        self.assertEqual(self.client.get(f"/api/projects/{p['id']}/library").json(),{"characters":[],"styles":[]})
        self.assertEqual(self.editor("validate",{"project_id":p["id"],"spec":self.spec(c)}).status_code,404)
        bad={**self.pose,"sha256":"0"*64}
        self.assertEqual(self.post("/characters",{**self.character,"revision":"r003","poses":[bad]}).status_code,409)
    def test_coverage_association_is_not_provenance(self):
        c=self.setup_records()
        url=f"/api/projects/{self.project['id']}/coverage"
        r=self.client.post(url+"/requirements",json={"id":"idle","title":"Idle","character":"figure"},headers=self.h)
        self.assertEqual(r.status_code,200,r.text)
        row=self.client.get(url).json()["rows"][0]
        self.assertEqual(row["library_character"]["revision"],c["revision"])
        self.assertEqual(row["provenance"],"unknown")
        self.assertFalse(row["playtested"])
    def test_raw_queue_refuses_forged_provenance(self):
        c=self.setup_records();s=self.spec(c);s["character_library"]["digest"]="0"*64
        path=self.game/"spec.json";path.write_text(json.dumps(s))
        r=self.client.post("/api/queue/submit",json={"title":"Forged","kind":"animation","project_id":self.project["id"],"params":{"spec_path":str(path)}},headers=self.h)
        self.assertEqual(r.status_code,422,r.text)
        self.assertEqual(Store(self.root,self.state).listing()["jobs"],[])

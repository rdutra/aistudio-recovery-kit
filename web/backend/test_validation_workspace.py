import json,hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from fastapi.testclient import TestClient
import app
import validation_workspace as v

class ValidationTests(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.state=self.root/"state";self.outputs=self.root/"outputs";self.outputs.mkdir()
        (self.state/"adapters").mkdir(parents=True)
        self.adapter=self.state/"adapters"/"example.py"
        self.row={"id":"fixture","title":"Fixture","kind":"animation","group":"Review / validation","status":"FAMILY_CANDIDATE","reviewable":True,"has_evidence":True}
        self.png=self.outputs/"preview.png";self.png.write_bytes(b"fixture")
        self.report=self.outputs/"report.json";self.report.write_text('{"status":"PASS","secret":"private"}')
        self.item={**self.row,"digest":"a"*64,"review_mode":"playback","assets":[{"path":"preview.png","role":"playback","label":"Preview","sha256":hashlib.sha256(self.png.read_bytes()).hexdigest()},{"path":"report.json","role":"report","label":"QC","sha256":hashlib.sha256(self.report.read_bytes()).hexdigest()}]}
        self.write_adapter()
        (self.state/"external-queues.json").write_text(json.dumps([{"id":"fixture","validation_adapter":"example.py"}]))
        p=patch.multiple(app,ROOT=self.root,STATE=self.state,OUTPUTS=self.outputs);p.start();self.addCleanup(p.stop)
        self.client=TestClient(app.app,base_url="http://localhost");self.addCleanup(self.client.close)
    def write_adapter(self):
        script="import sys,json\np=json.load(sys.stdin)\na=p['action']\nif a=='catalog':r={'ok':True,'items':"+repr([self.row])+"}\nelif a=='detail':r={'ok':True,'item':"+repr(self.item)+"}\nelif a=='decision':r={'ok':p['digest']=='"+self.item["digest"]+"','message':'recorded','error':'invalid or stale decision'}\nelse:r={'ok':True,'operations':{'logs_authorized':True,'logs':{'controller':['redacted diagnostic']}}}\nprint(json.dumps(r))\n"
        self.adapter.write_text(script)
    def test_catalog_detail_and_report(self):
        self.assertEqual(self.client.get("/api/validation/sources").json(),[{"id":"fixture","name":"fixture"}])
        self.assertEqual(self.client.get("/api/validation/fixture/catalog").json()["items"][0]["id"],"fixture")
        detail=self.client.get("/api/validation/fixture/detail",params={"item":"fixture"}).json()
        self.assertEqual(detail["digest"],"a"*64);self.assertEqual(len(detail["assets"]),2)
        r=self.client.get("/api/validation/fixture/report",params={"item":"fixture","path":"report.json","digest":"a"*64})
        self.assertEqual(r.status_code,200);self.assertNotIn("private",r.text);self.assertIn("[redacted]",r.text)
        self.assertEqual(self.client.get("/api/validation/fixture/report",params={"item":"fixture","path":"report.json","digest":"b"*64}).status_code,409)
        self.assertEqual(self.client.get("/api/validation/fixture/report",params={"item":"fixture","path":"preview.png","digest":"a"*64}).status_code,404)
    def test_rejection_flags_and_source_project_filter(self):
        self.row.update(has_rejection=True,rejection_count=3);self.write_adapter()
        (self.state/'external-queues.json').write_text(json.dumps([{'id':'fixture','validation_adapter':'example.py','project_id':1}]))
        self.assertEqual(len(self.client.get('/api/validation/sources',params={'project_id':1}).json()),1)
        self.assertEqual(self.client.get('/api/validation/sources',params={'project_id':2}).json(),[])
        r=self.client.get('/api/validation/fixture/catalog').json()['items'][0]
        self.assertTrue(r['has_rejection']);self.assertEqual(r['rejection_count'],3)

    def test_verified_media_rejects_modified_bytes(self):
        p={"path":"preview.png","sha256":self.item["assets"][0]["sha256"]}
        self.assertEqual(self.client.get("/api/validation-media",params=p).content,b"fixture")
        self.png.write_bytes(b"changed")
        self.assertEqual(self.client.get("/api/validation-media",params=p).status_code,409)
    def test_decision_protection_and_stale_digest(self):
        p={"id":"fixture","digest":"a"*64,"decision":"approve","notes":""};url="/api/validation/fixture/decision"
        self.assertEqual(self.client.post(url,json=p).status_code,403)
        h={"X-AIStudio":"1"}
        self.assertEqual(self.client.post(url,json=p,headers={**h,"Origin":"http://untrusted.example"}).status_code,403)
        self.assertEqual(self.client.post(url,json={**p,"pin":"obsolete"},headers=h).status_code,422)
        self.assertEqual(self.client.post(url,json={**p,"digest":"b"*64},headers=h).status_code,409)
        self.assertEqual(self.client.post(url,json=p,headers=h).json()["message"],"recorded")
    def test_local_diagnostics_need_no_pin(self):
        r=self.client.get("/api/validation/fixture/operations")
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()["logs"]["controller"],["redacted diagnostic"])
        self.assertEqual(self.client.post("/api/validation/fixture/operations",json={},headers={"X-AIStudio":"1"}).status_code,405)

    def test_path_escape_and_unregistered_source(self):
        self.item["assets"][0]["path"]="../outside.png";self.write_adapter()
        self.assertEqual(self.client.get("/api/validation/fixture/detail",params={"item":"fixture"}).status_code,409)
        self.assertEqual(self.client.get("/api/validation/other/catalog").status_code,404)
        (self.state/"external-queues.json").write_text(json.dumps([{"id":"fixture","validation_adapter":"../outside.py"}]))
        self.assertEqual(self.client.get("/api/validation/fixture/catalog").status_code,409)

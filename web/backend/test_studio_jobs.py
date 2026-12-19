import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
import app
from studio_jobs import Store
import studio_worker as worker

class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.state=self.root/"state";self.outputs=self.root/"outputs";self.outputs.mkdir()
        self.store=Store(self.root,self.state)
        p=patch.multiple(app,ROOT=self.root,STATE=self.state,OUTPUTS=self.outputs);p.start();self.addCleanup(p.stop)
        self.client=TestClient(app.app,base_url="http://localhost");self.addCleanup(self.client.close)
        self.headers={"X-AIStudio":"1"}
    def post(self,path,body=None):
        return self.client.post("/api/queue"+path,json=body or {},headers=self.headers)
    def submit(self,title="Example",kind="image",params=None):
        r=self.post("/submit",{"title":title,"kind":kind,"params":params if params is not None else {"prompt":"pixel art"}})
        self.assertEqual(r.status_code,201,r.text);return r.json()
    def test_persistence_and_reorder_conflict(self):
        a,b,c=[self.submit(x) for x in ("A","B","C")]
        self.assertTrue(self.store.listing()["queue"]["paused"])
        self.assertEqual(self.post("/reorder",{"ids":[c["id"],a["id"],b["id"]]}).status_code,200)
        self.assertEqual([j["id"] for j in Store(self.root,self.state).listing()["jobs"]],[c["id"],a["id"],b["id"]])
        self.assertEqual(self.post("/reorder",{"ids":[a["id"],a["id"],b["id"]]}).status_code,409)
        self.post("/resume")
        self.assertIsNone(self.store.claim(a["id"]))
        self.assertIsNotNone(self.store.claim(c["id"]))
        self.assertEqual(self.post("/reorder",{"ids":[c["id"],a["id"],b["id"]]}).status_code,409)
        self.assertEqual(self.post("/reorder",{"ids":[b["id"],a["id"]]}).status_code,200)
        self.assertIsNone(self.store.claim(b["id"]))
    def test_cancel_and_retry_immutable_history(self):
        a=self.submit()
        j=a["id"];self.assertEqual(self.post(f"/{j}/cancel").json()["status"],"cancelled")
        b=self.post(f"/{j}/retry").json()
        self.assertNotEqual(j,b["id"]);self.assertEqual(b["attempt"],2);self.assertEqual(b["parent_id"],j)
        self.assertEqual(b["lineage"],j);self.assertEqual(self.post(f"/{j}/retry").status_code,409)
        self.assertEqual(self.store.get(j)["status"],"cancelled")
    def test_running_cancel_remains_pending_until_exit(self):
        a=self.submit();j=a["id"];self.post("/resume");self.store.claim(j)
        self.assertEqual(self.post(f"/{j}/cancel").json()["status"],"cancel_requested")
        self.assertEqual(self.post(f"/{j}/retry").status_code,409)
        self.store.finish(j,"review","completed")
        self.assertEqual(self.store.get(j)["status"],"cancelled")
    def ready(self,qa=None):
        a=self.submit();j=a["id"];self.post("/resume");self.store.claim(j)
        folder=self.store.output_dir(j);folder.mkdir(parents=True)
        (folder/"candidate.png").write_bytes(b"image")
        items,digest=self.store.inventory(j)
        self.store.finish(j,"review","ready",items,digest,qa)
        return j,digest,folder
    def test_approval_is_digest_bound_and_immutable(self):
        j,digest,folder=self.ready()
        self.assertEqual(self.post(f"/{j}/review",{"decision":"approve","artifact_digest":"0"*64}).status_code,409)
        (folder/"candidate.png").write_bytes(b"changed")
        self.assertEqual(self.post(f"/{j}/review",{"decision":"approve","artifact_digest":digest}).status_code,409)
        (folder/"candidate.png").write_bytes(b"image")
        result=self.post(f"/{j}/review",{"decision":"approve","artifact_digest":digest,"notes":"Looks good"})
        self.assertEqual(result.status_code,200,result.text);self.assertEqual(result.json()["status"],"approved")
        self.assertEqual(self.post(f"/{j}/review",{"decision":"reject","artifact_digest":digest}).status_code,409)
        self.assertEqual(self.client.get(f"/api/queue/{j}/media",params={"path":"candidate.png"}).content,b"image")
        self.assertEqual(self.client.get(f"/api/queue/{j}/media",params={"path":"../secret.png"}).status_code,404)
    def test_qc_block_and_reject_retry(self):
        j,digest,_=self.ready("FAIL")
        self.assertEqual(self.post(f"/{j}/review",{"decision":"approve","artifact_digest":digest}).status_code,409)
        self.assertEqual(self.post(f"/{j}/review",{"decision":"reject","artifact_digest":digest}).json()["status"],"rejected")
        self.assertEqual(self.post(f"/{j}/retry").json()["attempt"],2)
    def test_wizard_image_correction_preserves_reference_and_history(self):
        f=self.outputs/"style.png";f.write_bytes(b"style")
        job=self.submit(params={"prompt":"first","reference":str(f),"seed":42})
        j=job["id"];self.post("/resume");self.store.claim(j)
        out=self.store.output_dir(j);out.mkdir(parents=True)
        (out/"candidate.png").write_bytes(b"candidate")
        items,digest=self.store.inventory(j)
        self.store.finish(j,"review","ready",items,digest)
        self.post(f"/{j}/review",{"decision":"reject","artifact_digest":digest,"notes":"Use a skirt"})
        self.assertEqual(self.post(f"/{j}/image-correction",{"prompt":" ","seed":43}).status_code,422)
        result=self.post(f"/{j}/image-correction",{"prompt":"front with skirt","seed":43})
        self.assertEqual(result.status_code,201,result.text)
        new=result.json()
        self.assertEqual((new["lineage"],new["parent_id"],new["attempt"]),(j,j,2))
        self.assertEqual(new["params"]["prompt"],"front with skirt")
        self.assertEqual(Path(new["params"]["reference"]).read_bytes(),b"style")
        self.assertNotEqual(new["params"]["reference"],job["params"]["reference"])
        self.assertEqual(self.store.get(j)["review_notes"],"Use a skirt")
        self.assertEqual(self.post(f"/{j}/image-correction",{"prompt":"again","seed":1}).status_code,409)
        self.assertEqual(self.client.get(f"/api/queue/{new['id']}/approved-image").status_code,409)

    def test_correct_retried_image_with_inherited_snapshot(self):
        f=self.outputs/"style.png";f.write_bytes(b"style")
        first=self.submit(params={"prompt":"first","reference":str(f)})
        j=first["id"];self.post("/resume");self.store.claim(j)
        out=self.store.output_dir(j);out.mkdir(parents=True)
        (out/"candidate.png").write_bytes(b"image")
        items,digest=self.store.inventory(j);self.store.finish(j,"review","ready",items,digest)
        self.post(f"/{j}/review",{"decision":"reject","artifact_digest":digest})
        retry=self.post(f"/{j}/retry").json();k=retry["id"];self.store.claim(k)
        out=self.store.output_dir(k);out.mkdir(parents=True)
        (out/"candidate.png").write_bytes(b"image2")
        items,digest=self.store.inventory(k);self.store.finish(k,"review","ready",items,digest)
        self.post(f"/{k}/review",{"decision":"reject","artifact_digest":digest})
        result=self.post(f"/{k}/media-correction",{"prompt":"plain clothing","seed":43})
        self.assertEqual(result.status_code,201,result.text)
        self.assertEqual(Path(result.json()["params"]["reference"]).read_bytes(),b"style")

    def test_legacy_image_correction_refreshes_reused_seed(self):
        j,digest,_=self.ready()
        self.post(f"/{j}/review",{"decision":"reject","artifact_digest":digest})
        result=self.post(f"/{j}/media-correction",{"prompt":"HR woman\nCorrection requested: too detailed","seed":42})
        self.assertEqual(result.status_code,201,result.text)
        params=result.json()["params"]
        self.assertEqual(params["prompt"],"HR woman")
        self.assertNotEqual(params["seed"],42)

    def test_wizard_approved_image_checks_digest(self):
        j,digest,folder=self.ready()
        self.post(f"/{j}/review",{"decision":"approve","artifact_digest":digest})
        r=self.client.get(f"/api/queue/{j}/approved-image")
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(Path(r.json()["path"]).read_bytes(),b"image")
        (folder/"candidate.png").write_bytes(b"changed")
        self.assertEqual(self.client.get(f"/api/queue/{j}/approved-image").status_code,409)

    def test_crash_recovery_hold(self):
        j=self.submit()["id"];self.post("/resume");self.store.claim(j);self.store.recover()
        self.assertEqual(self.store.get(j)["status"],"interrupted")
        self.assertTrue(self.store.listing()["queue"]["hold"])
        self.assertEqual(self.post("/resume").status_code,409)
        self.assertEqual(self.post("/resume",{"reconciled":True}).status_code,200)
    def test_typed_input_and_snapshot(self):
        outside=self.root/"secret.png";outside.write_bytes(b"secret")
        self.assertEqual(self.post("/submit",{"title":"Bad","kind":"image","params":{"prompt":"x","command":"rm"}}).status_code,422)
        self.assertEqual(self.post("/submit",{"title":"Bad","kind":"image","params":{"prompt":"x","reference":str(outside)}}).status_code,422)
        f=self.outputs/"reference.png";f.write_bytes(b"original")
        j=self.submit(params={"prompt":"x","reference":str(f)})
        snapshot=Path(j["params"]["reference"]);f.write_bytes(b"changed")
        self.assertEqual(snapshot.read_bytes(),b"original")
        self.assertEqual(self.post(f"/{j['id']}/cancel").status_code,200)
        retry=self.post(f"/{j['id']}/retry").json()
        self.assertEqual(retry["params"]["reference"],str(snapshot))
    def test_no_cross_origin_mutations(self):
        r=self.client.post("/api/queue/submit",json={"title":"x","kind":"image","params":{"prompt":"x"}})
        self.assertEqual(r.status_code,403)
    def test_worker_adapter_commands_are_allowlisted(self):
        for kind,params in [("image",{"prompt":"--untrusted shell ; echo"}),("video",{"prompt":"test"}),("music",{"prompt":"test"}),("sfx",{"prompt":"test"})]:
            j=self.submit(kind=kind,params=params)["id"]
            with self.store.tx() as c:row=self.store.row(c,j)
            out=self.store.output_dir(j);out.mkdir(parents=True)
            cmd,env=worker.build_command(self.store,row,out)
            self.assertIsInstance(cmd,list);self.assertTrue(cmd[0].startswith(str(self.store.root/"tools")))
            self.assertEqual(env["PHOSPHENE_OUTPUT_DIR"],str(out))
            self.assertEqual(sum("gpu_job_scheduler.py" in a for a in cmd),0 if kind=="sfx" else 1)
    def test_exact_provider_cancellation(self):
        status={"current":{"id":"other"},"queue":[{"id":"owned"}],"history":[]}
        with patch.object(worker,"ph_state",return_value=status),patch.object(worker,"request") as req:
            self.assertEqual(worker.cancel_provider("owned"),"queued")
            self.assertIn("/queue/remove",req.call_args.args[0]);self.assertEqual(req.call_args.args[1],b"id=owned")
            req.reset_mock();self.assertEqual(worker.cancel_provider("missing"),"unknown");req.assert_not_called()
        with patch.object(worker,"ph_state",return_value={"current":{"id":"owned"}}),patch.object(worker,"request") as req:
            self.assertEqual(worker.cancel_provider("owned"),"current");self.assertIn("/stop?id=owned",req.call_args.args[0]);self.assertEqual(req.call_args.args[1],b"")
    def test_worker_success_and_ambiguous_failure(self):
        a=self.submit();j=a["id"];self.post("/resume");row=self.store.claim(j)
        out=self.store.output_dir(j);out.mkdir(parents=True);(out/"candidate.png").write_bytes(b"image")
        worker.safe_result(self.store,row,out,0)
        self.assertEqual(self.store.get(j)["status"],"review")
        b=self.submit();row=self.store.claim(b["id"]);out=self.store.output_dir(b["id"]);out.mkdir()
        worker.safe_result(self.store,row,out,2)
        self.assertEqual(self.store.get(b["id"])["status"],"interrupted");self.assertTrue(self.store.listing()["queue"]["paused"])
    def test_cancel_confirmed_remote_failure(self):
        j=self.submit()["id"];self.post("/resume");row=self.store.claim(j)
        out=self.store.output_dir(j);out.mkdir(parents=True)
        (out/"phosphene-job.json").write_text(json.dumps({"job_id":"owned"}))
        self.store.cancel(j)
        with patch.object(worker,"ph_state",return_value={"history":[{"id":"owned","status":"stopped"}]}):
            worker.safe_result(self.store,row,out,2)
        self.assertEqual(self.store.get(j)["status"],"cancelled")
    def test_animation_snapshot_and_adapter(self):
        source=Path(__file__).resolve().parents[2]
        schema=self.root/"tools/game-animation/animation.schema.json"
        schema.parent.mkdir(parents=True);schema.write_bytes((source/"tools/game-animation/animation.schema.json").read_bytes())
        spec=json.loads((source/"tools/game-animation/examples/smoke-test.json").read_text())
        (self.outputs/"start.png").write_bytes(b"start")
        (self.outputs/"palette.json").write_text("{}")
        spec["starting_image"]="start.png";spec["palette"]["path"]="palette.json"
        path=self.outputs/"animation.json";path.write_text(json.dumps(spec))
        j=self.submit(kind="animation",params={"spec_path":str(path)})
        snap=json.loads(Path(j["params"]["spec_path"]).read_text())
        self.assertEqual(Path(snap["starting_image"]).read_bytes(),b"start")
        self.assertNotEqual(snap["starting_image"],str(self.outputs/"start.png"))
        with self.store.tx() as c:row=self.store.row(c,j["id"])
        out=self.store.output_dir(j["id"]);out.mkdir(parents=True)
        cmd,_=worker.build_command(self.store,row,out)
        self.assertTrue(cmd[1].endswith("generate_game_animation.py"));self.assertNotIn("gpu_job_scheduler.py",cmd)
    def test_wizard_video_correction_and_animation_draft(self):
        j=self.submit(kind="video",params={"prompt":"walk","mode":"t2v"})["id"]
        self.post("/resume");self.store.claim(j)
        out=self.store.output_dir(j);out.mkdir(parents=True)
        (out/"candidate.mp4").write_bytes(b"video")
        items,digest=self.store.inventory(j);self.store.finish(j,"review","ready",items,digest)
        self.post(f"/{j}/review",{"decision":"reject","artifact_digest":digest,"notes":"Slow down"})
        result=self.post(f"/{j}/image-correction",{"prompt":"slow walk","seed":7})
        self.assertEqual(result.status_code,201,result.text)
        self.assertEqual(result.json()["kind"],"video")
        self.assertEqual(result.json()["params"]["mode"],"t2v")
        self.store.cancel(result.json()["id"])
        source=Path(__file__).resolve().parents[2]
        schema=self.root/"tools/game-animation/animation.schema.json"
        schema.parent.mkdir(parents=True);schema.write_bytes((source/"tools/game-animation/animation.schema.json").read_bytes())
        spec=json.loads((source/"tools/game-animation/examples/smoke-test.json").read_text())
        (self.outputs/"start.png").write_bytes(b"start")
        (self.outputs/"palette.json").write_text("{}")
        spec["starting_image"]="start.png";spec["palette"]["path"]="palette.json"
        path=self.outputs/"animation.json";path.write_text(json.dumps(spec))
        a=self.submit(kind="animation",params={"spec_path":str(path)})["id"]
        self.store.claim(a)
        out=self.store.output_dir(a);out.mkdir(parents=True)
        (out/"sheet.png").write_bytes(b"sheet")
        items,digest=self.store.inventory(a);self.store.finish(a,"review","ready",items,digest)
        self.post(f"/{a}/review",{"decision":"reject","artifact_digest":digest,"notes":"Fix timing"})
        result=self.post(f"/{a}/animation-correction-draft")
        self.assertEqual(result.status_code,200,result.text)
        draft=result.json()
        self.assertEqual(draft["notes"],"Fix timing")
        self.assertEqual(Path(draft["spec"]["starting_image"]).read_bytes(),b"start")
        self.assertTrue(Path(draft["spec"]["starting_image"]).is_relative_to(self.outputs.resolve()))
        from studio_jobs import Submit
        fixed=self.store.submit(Submit(title="Corrected",kind="animation",params={"spec_path":str(path)}),correction_of=a)
        self.assertEqual((fixed["lineage"],fixed["parent_id"],fixed["attempt"]),(a,a,2))
        with self.assertRaises(Exception):
            self.store.submit(Submit(title="Duplicate",kind="animation",params={"spec_path":str(path)}),correction_of=a)


    def test_worker_runs_real_subprocess_without_gpu(self):
        import sys
        j=self.submit()["id"];self.post("/resume");row=self.store.claim(j)
        out=self.store.output_dir(j)
        cmd=[sys.executable,"-c","from pathlib import Path; Path(r'"+str(out/"candidate.png")+"').write_bytes(b'fake')"]
        with (self.state/"mock.lock").open("a+") as lock, patch.object(worker,"build_command",return_value=(cmd,dict(__import__("os").environ))):
            worker.run_attempt(self.store,row,lock.fileno())
        self.assertEqual(self.store.get(j)["status"],"review")
        self.assertTrue((out/"attempt.log").is_file())
    def test_worker_relaxed_memory_gate(self):
        j=self.submit()["id"];self.post("/resume");row=self.store.peek()
        with patch.object(worker,"scheduler_free",return_value=True),patch.object(worker,"dispatch_hold",return_value=None),patch.object(worker,"ace_state",return_value=None),patch.object(worker.shutil,"disk_usage",return_value=type("Disk",(),{"free":100*2**30})()),patch.object(worker,"ph_state") as probe:
            for pct,level,allowed in [(94,1,True),(95,1,False),(90,2,False),(70,3,False),(70,4,False)]:
                probe.return_value={"memory":{"pressure_pct":pct,"pressure_level":level}}
                self.assertEqual(worker.gate(self.store,row) is None,allowed)

    def test_worker_gate_waits_for_other_work(self):
        j=self.submit()["id"];self.post("/resume");row=self.store.peek()
        with patch.object(worker,"scheduler_free",return_value=False),patch.object(worker,"ph_state") as probe:
            # Test machines may have less than the disk reserve; mock the disk too.
            with patch.object(worker.shutil,"disk_usage",return_value=type("Disk",(),{"free":100*2**30})()):
                self.assertIn("scheduler",worker.gate(self.store,row));probe.assert_not_called()

if __name__=="__main__":unittest.main()

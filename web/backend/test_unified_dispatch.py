import json,fcntl
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from studio_jobs import Store,Submit
import production_dispatch as pd
import engine_services as es

class UnifiedTests(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.state=self.root/".studio";self.state.mkdir()
        self.store=Store(self.root,self.state)
        (self.state/"adapters").mkdir()
        self.adapter=self.state/"adapters"/"fixture.py"
        self.doc={"mode":"PAUSED","running":False,"rows":[{"id":"pose","group":"Queued","status":"QUEUED","work_key":"a"*64},{"id":"correction","group":"Owner actions","status":"CORRECTION_PENDING","work_key":"b"*64}]}
        (self.state/"external-queues.json").write_text(json.dumps([{"id":"fixture","name":"Fixture","adapter":"fixture.py","unified":True}]))
        self.write()
    def write(self):
        self.adapter.write_text("print("+repr(json.dumps(self.doc))+")")
    def test_import_idempotent_cancel_and_global_reorder(self):
        pd.sync(self.store)
        a,b=self.store.listing()["jobs"]
        music=self.store.submit(Submit(title="Cue",kind="music",params={"prompt":"ambient synth","duration":15}))
        self.store.reorder([music["id"],b["id"],a["id"]])
        pd.sync(self.store)
        self.assertEqual([j["id"] for j in self.store.listing()["jobs"]],[music["id"],b["id"],a["id"]])
        self.store.cancel(a["id"]);pd.sync(self.store)
        self.assertEqual(sum(j["status"]=="queued" for j in self.store.listing()["jobs"]),2)
        retry=self.store.retry(a["id"]);self.assertEqual(retry["attempt"],2)
        pd.sync(self.store);self.assertEqual(len(self.store.listing()["jobs"]),4)
    def test_owner_approval_priority_preserves_running_and_other_order(self):
        pd.sync(self.store);self.store.resume();first=self.store.claim(self.store.peek()['id'])
        music=self.store.submit(Submit(title='Cue',kind='music',params={'prompt':'ambient synth','duration':15}))
        self.doc['running']=True
        self.doc['rows'].extend([{'id':'approved_pose','group':'Owner actions','status':'APPROVAL_PENDING','work_key':'d'*64},{'id':'approved_animation','group':'Owner actions','status':'APPROVAL_PENDING','work_key':'e'*64}]);self.write();pd.sync(self.store)
        jobs=self.store.listing()['jobs'];self.assertEqual(self.store.get(first['id'])['status'],'running')
        self.assertEqual([j['title'] for j in jobs if j['status']=='queued'],['approved pose','approved animation','correction','Cue'])
        self.doc['rows']=[r for r in self.doc['rows'] if r['id']!='approved_pose'];self.write();pd.sync(self.store)
        self.assertEqual([j['title'] for j in self.store.listing()['jobs'] if j['status']=='queued'][0],'approved animation')
        self.store.pause();self.assertIsNone(self.store.peek())

    def test_new_revision_supersedes_pending(self):
        pd.sync(self.store);old=self.store.listing()["jobs"][0]
        self.doc["rows"][0]["work_key"]="c"*64;self.write();pd.sync(self.store)
        self.assertEqual(self.store.get(old["id"])["status"],"superseded")
        self.assertEqual(sum(j["status"]=="queued" for j in self.store.listing()["jobs"]),2)
    def test_production_result_and_recovery(self):
        pd.sync(self.store);self.store.resume();j=self.store.peek()["id"];row=self.store.claim(j)
        out=self.store.output_dir(j);out.mkdir(parents=True)
        cmd=pd.command(self.store,row,out);self.assertEqual(cmd[2],"execute")
        self.assertEqual(json.loads((out/"production-request.json").read_text())["job_id"],"pose")
        (out/"production-result.json").write_text('{"status":"completed","message":"ready for review"}')
        pd.result(self.store,row,out,0);self.assertEqual(self.store.get(j)["status"],"completed")
        pd.sync(self.store);other=self.store.claim(self.store.peek()["id"])
        out=self.store.output_dir(other["id"]);out.mkdir()
        pd.result(self.store,other,out,1);self.assertTrue(self.store.listing()["queue"]["hold"])
    def test_disabled_engine_prevents_claim(self):
        j=self.store.submit(Submit(title="Cue",kind="sfx",params={"prompt":"door","duration":2}))
        es.action(self.store,"sfx","stop");self.store.resume()
        self.assertFalse(es.enabled(self.store,"sfx"));self.assertIsNone(self.store.claim(j["id"]))
        es.action(self.store,"sfx","start");self.assertIsNotNone(self.store.claim(j["id"]))
    def test_music_stop_requires_ownership_and_idle(self):
        with patch.object(es,"owned",return_value=123),patch.object(es,"ace_stats",return_value={"data":{"jobs":{"queued":0,"running":1},"queue_size":0}}),patch.object(es.os,"kill") as kill:
            with self.assertRaises(ValueError):es.action(self.store,"music","stop")
            kill.assert_not_called()
        with patch.object(es,"owned",return_value=None),patch.object(es,"port_open",return_value=True),patch.object(es.os,"kill") as kill:
            with self.assertRaises(ValueError):es.action(self.store,"music","stop")
            kill.assert_not_called()
        with patch.object(es,"owned",return_value=123),patch.object(es,"ace_stats",return_value={"data":{"jobs":{"queued":0,"running":0},"queue_size":0}}),patch.object(es.os,"kill") as kill:
            es.action(self.store,"music","stop");kill.assert_called_once();self.assertFalse(es.enabled(self.store,"music"))

    def test_mac_framework_reexec_preserves_ownership(self):
        exe=str(es.executable(self.store));start="Fri Dec 11 14:35:54 2026 "
        args=exe+" --host 127.0.0.1 --port 8001 --no-init"
        (self.state/"ace-service.json").write_text(json.dumps({"pid":123,"identity":start+" python "+args}))
        with patch.object(es,"process_identity",return_value=start+" Frameworks/Python "+args):self.assertEqual(es.owned(self.store),123)
        with patch.object(es,"process_identity",return_value="Fri Dec 11 14:36:54 2026  Frameworks/Python "+args):self.assertIsNone(es.owned(self.store))

    def test_two_project_sources_same_job_id_are_isolated(self):
        other=self.state/'adapters'/'second.py'
        other.write_text('print('+repr(json.dumps(self.doc))+')')
        cfg=self.state/'external-queues.json';entries=json.loads(cfg.read_text());entries[0]['project_name']='Space';entries.append({'id':'second','name':'Forest','project_name':'Forest','adapter':'second.py','unified':True});cfg.write_text(json.dumps(entries))
        pd.sync(self.store);jobs=self.store.listing()['jobs'];self.assertEqual(len(jobs),4);self.assertEqual(len({j['id'] for j in jobs}),4);self.assertEqual({j['project_name'] for j in jobs},{'Space','Forest'})
        a=next(j for j in jobs if j['project_name']=='Space' and j['title']=='pose');self.store.cancel(a['id']);pd.sync(self.store);self.assertEqual(sum(j['status']=='queued' and j['project_name']=='Forest' for j in self.store.listing()['jobs']),2)

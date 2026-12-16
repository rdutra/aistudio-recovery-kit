import json,subprocess,sys,unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from studio_jobs import Store,Submit,Review
import studio_worker as worker
import production_dispatch as pd
ROOT=Path(__file__).resolve().parents[2]
PYTHON=ROOT/'tools/sprite-processor/.venv/bin/python'
class RigDispatchTests(unittest.TestCase):
 def setUp(self):
  self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.state=self.root/'.studio';self.state.mkdir();self.store=Store(self.root,self.state)
  self.demo=self.root/'outputs/demo'
  subprocess.run([str(PYTHON),str(ROOT/'tools/rig-animation/examples/create_synthetic_demo.py'),str(self.demo)],check=True,capture_output=True)
 def test_real_render_and_owner_review(self):
  job=self.store.submit(Submit(title='Fixture',kind='rig',params={'clip_path':str(self.demo/'clip.json')}))
  self.store.resume();row=self.store.claim(job['id']);out=self.store.output_dir(job['id']);out.mkdir(parents=True)
  with patch.object(worker,'dispatch_hold',return_value=None),patch.object(worker,'scheduler_free',return_value=True),patch.object(worker.shutil,'disk_usage',return_value=type('Disk',(),{'free':100*2**30})()),patch.object(worker.subprocess,'check_output',return_value='1'),patch.object(worker,'ph_state') as ph:
   self.assertIsNone(worker.gate(self.store,row));ph.assert_not_called()
  params=json.loads(row['params']);clip=Path(params['clip_path']);self.assertNotEqual(clip,self.demo/'clip.json')
  result=subprocess.run([str(PYTHON),str(ROOT/'tools/rig-animation/render_rig_animation.py'),str(clip),'--output-root',str(out)],capture_output=True,text=True)
  self.assertEqual(result.returncode,0,result.stderr)
  worker.safe_result(self.store,row,out,0);candidate=self.store.get(job['id']);self.assertEqual(candidate['status'],'review');self.assertEqual(candidate['qa_status'],'PASS')
  self.assertEqual(self.store.review(job['id'],Review(decision='approve',artifact_digest=candidate['artifact_digest']))['status'],'approved')
 def test_explicit_mapping_and_no_duplicate(self):
  manifest=self.root/'outputs/production-manifest.json';clip=json.loads((self.demo/'clip.json').read_text());rig=json.loads((self.demo/clip['rig']).read_text())
  job={'id':'fixture','character':rig['character'],'action':clip['action'],'from_pose':'standing','to_pose':'standing','one_shot':not clip['loop']}
  manifest.write_text(json.dumps({'jobs':[job],'retry_policy':{'rigged_animation_enabled':True},'rig_clips':{'fixture':{'clip_path':str(self.demo/'clip.json'),'direction':rig['direction'],'from_pose':'standing','to_pose':'standing'}}}))
  entry={'id':'fixture','name':'Fixture','project_id':1,'unified':True,'settings_manifest':'outputs/production-manifest.json'}
  (self.state/'external-queues.json').write_text(json.dumps([entry]))
  self.assertIsNotNone(pd.rig_plan(self.store,entry,'fixture'))
  snap={'sources':[{'id':'fixture','name':'Fixture','reachable':True,'running':False,'rows':[{'id':'fixture','group':'Rig authoring','status':'RIG_AUTHORING_REQUIRED'}]}]}
  with patch.object(pd,'snapshots',return_value=snap):
   pd.sync(self.store);pd.sync(self.store)
   jobs=self.store.listing()['jobs'];self.assertEqual(len(jobs),1);self.assertEqual(jobs[0]['kind'],'rig')
   m=json.loads(manifest.read_text());m['retry_policy']['rigged_animation_enabled']=False;manifest.write_text(json.dumps(m));pd.sync(self.store);self.assertEqual(self.store.get(jobs[0]['id'])['status'],'superseded')

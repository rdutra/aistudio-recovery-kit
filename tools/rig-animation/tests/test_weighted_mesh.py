import json,tempfile,unittest
from pathlib import Path
import numpy as np
from test_rig import fixture,save
from render_rig_animation import load_job,render,render_frame
class WeightedMeshTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.b=Path(self.tmp.name);self.clip,self.rig=fixture(self.b)
  self.rig['schema_version']='1.1'
  self.rig['parts'][0]['mesh']={'vertices':[{'xy':[x,y],'weights':w} for x,y,w in [(0,0,{'root':1}),(8,0,{'root':1}),(0,8,{'left':1}),(8,8,{'right':1})]],'triangles':[[0,1,2],[1,3,2]]}
  save(self.b/'rig.json',self.rig)
 def test_hybrid_mesh(self):
  self.clip['action']='idle';self.clip['contacts']=[];self.clip['keyframes'][1]['bones']['left']['offset']=[2,0];self.clip['keyframes'][1]['bones']['right']['offset']=[-2,0];save(self.b/'clip.json',self.clip)
  job=load_job(self.b/'clip.json');self.assertEqual(len(job['meshes']),1)
  a,_,_=render_frame(job,0);b,_,_=render_frame(job,2);self.assertFalse(np.array_equal(a,b))
  r=render(self.b/'clip.json',self.b/'out');self.assertEqual(r['status'],'PASS');self.assertEqual(json.loads((Path(r['output'])/'manifest.json').read_text())['pipeline'],'weighted-rig')
 def test_bad_weights(self):
  self.rig['parts'][0]['mesh']['vertices'][0]['weights']={'root':.5};save(self.b/'rig.json',self.rig)
  with self.assertRaisesRegex(ValueError,'weights'):load_job(self.b/'clip.json')
 def test_missing_coverage(self):
  self.rig['parts'][0]['mesh']['triangles']=[[0,1,2]];save(self.b/'rig.json',self.rig)
  with self.assertRaisesRegex(ValueError,'cover'):load_job(self.b/'clip.json')
 def test_foldover_fails_qc(self):
  self.clip['action']='idle';self.clip['contacts']=[];save(self.b/'clip.json',self.clip)
  r=render(self.b/'clip.json',self.b/'out');self.assertEqual(r['status'],'FAIL')
  qc=json.loads((Path(r['output'])/'qc_report.json').read_text());self.assertIn('mesh_fold',str(qc))

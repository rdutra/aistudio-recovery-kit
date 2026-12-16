import json,unittest,tempfile
from pathlib import Path
from test_rig import fixture,save
from render_rig_animation import render,RigError
class MotionQualityTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.b=Path(self.tmp.name);self.clip,self.rig=fixture(self.b)
  self.clip.update(schema_version='1.1',action='idle',contacts=[])
  self.rig['schema_version']='1.1';save(self.b/'rig.json',self.rig)
 def go(self,folder):
  save(self.b/'clip.json',self.clip);r=render(self.b/'clip.json',self.b/folder);return r,json.loads((Path(r['output'])/'qc_report.json').read_text())
 def test_visibility_and_protection(self):
  for i,k in enumerate(self.clip['keyframes']):k['bones']['left']['visible']=i!=1
  self.clip['motion_quality']={'display_scale':.5,'min_peak_changed_pixels':2,'protected_regions':[{'id':'empty','rect':[0,0,10,10]}],'visibility_tracks':[{'bone':'left','min_visible_frames':2,'min_hidden_frames':2}]}
  r,q=self.go('out');self.assertEqual(r['status'],'PASS');self.assertTrue((Path(r['output'])/'game_scale_preview.gif').exists());self.assertTrue(all(c['status']=='PASS' for c in q['checks']))
 def test_motion_floor_and_region_failure(self):
  self.clip['motion_quality']={'display_scale':.5,'min_peak_changed_pixels':2000,'protected_regions':[{'id':'whole','rect':[0,0,64,64]}]}
  r,q=self.go('out');self.assertEqual(r['status'],'FAIL');self.assertEqual({c['name'] for c in q['checks'] if c['status']=='FAIL'},{'display_scale_motion','protected_region:whole'})
 def test_loop_visibility_mismatch(self):
  self.clip['keyframes'][-1]['bones']['left']['visible']=False
  save(self.b/'clip.json',self.clip)
  with self.assertRaises(RigError):render(self.b/'clip.json',self.b/'out')
 def test_detached_pixels_detected(self):
  self.clip['motion_quality']={'max_detached_pixels':0}
  r,q=self.go('detached')
  self.assertEqual(r['status'],'FAIL')
  self.assertEqual(next(c for c in q['checks'] if c['name']=='detached_silhouette_pixels')['status'],'FAIL')

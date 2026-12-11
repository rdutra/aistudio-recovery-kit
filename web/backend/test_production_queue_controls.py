import tempfile,unittest,json
from pathlib import Path
from unittest.mock import Mock
from production_queue_controls import apply,overlay,ordered,held,owner_order
class BridgeTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.d=Path(self.tmp.name);(self.d/'unattended-v001').mkdir()
  self.jobs=[{'id':'a_pose'},{'id':'b_pose'},{'id':'c','spec':'x'},{'id':'d','spec':'y'},{'id':'e'},{'id':'f'}]
  self.ctl=Mock()
 def snapshot(self):
  rows=[{'id':j['id'],'group':'Queued','status':'QUEUED'} for j in self.jobs[:4]]
  rows.extend([{'id':'e','group':'Owner actions','status':'APPROVAL_PENDING'},{'id':'f','group':'Owner actions','status':'CORRECTION_PENDING'}])
  return overlay(self.d,{'rows':rows,'mode':'RUNNING','running':True},{'jobs':self.jobs})
 def act(self,action,job=None,target=None,token=None):
  return apply(self.d,{'action':action,'job_id':job,'target_id':target,'token':token or self.snapshot()['token']},self.snapshot,self.ctl)
 def test_reorder_preserves_phase_and_rejects_stale(self):
  old=self.snapshot()['token'];self.act('reorder','b_pose','a_pose');self.ctl.assert_called_once_with('reload')
  self.assertEqual([r['id'] for r in self.snapshot()['rows']][:2],['b_pose','a_pose'])
  self.assertEqual([j['id'] for j in ordered(self.d,self.jobs,'pose')][:2],['b_pose','a_pose'])
  with self.assertRaises(ValueError):self.act('reorder','a_pose','c')
  with self.assertRaises(ValueError):self.act('reorder','f','e')
  with self.assertRaises(ValueError):self.act('hold','a_pose',token=old)
 def test_hold_and_release(self):
  self.act('hold','a_pose');self.assertTrue(held(self.d,'a_pose'));self.assertEqual(self.snapshot()['counts']['Studio held'],1)
  self.act('release','a_pose');self.assertFalse(held(self.d,'a_pose'))
 def test_pause_and_resume(self):
  self.act('pause');self.ctl.assert_called_with('pause')
  self.act('resume');self.ctl.assert_called_with('resume')
if __name__=='__main__':unittest.main()

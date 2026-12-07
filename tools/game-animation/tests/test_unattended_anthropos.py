import sys,unittest,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import unattended_anthropos as u
class UnattendedTests(unittest.TestCase):
 def test_correction_does_not_change_art_or_endpoints(self):
  spec={'revision':'r001','starting_image':'a','end_image':'b','palette':{'version':'v1'},'camera':{'locked':True},'motion_notes':'original','generation':{'seed':5,'h3_quality':'high'}}
  before=copy.deepcopy(spec)
  report={'checks':[{'status':'FAIL','corrective_generation_instructions':'shorter stride'}]}
  new=u.retry_spec(spec,report,'r002')
  self.assertEqual(spec,before)
  for k in ['starting_image','end_image','palette','camera']:self.assertEqual(new[k],spec[k])
  self.assertEqual(new['generation']['h3_quality'],'high')
  self.assertIn('shorter stride',new['motion_notes']);self.assertNotEqual(new['generation']['seed'],spec['generation']['seed'])
 def test_fail_or_uncertainty_does_not_unlock_pose(self):
  self.assertFalse(u.gate_pose({'checks':[]}));self.assertFalse(u.gate_pose({'checks':[{'name':'character_identity','status':'FAIL','confidence':.99}]}))
 def test_cycle_gate(self):
  good={'start':6,'end_exclusive':24,'score':.15,'seam_ratio':1.04}
  self.assertTrue(u.plausible_cycle(good,37));self.assertFalse(u.plausible_cycle({**good,'score':1},37));self.assertFalse(u.plausible_cycle({**good,'end_exclusive':36},37))

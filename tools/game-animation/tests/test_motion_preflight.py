import sys,tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import motion_preflight as m
from production_controller import ProductionController
from tera_budget import snapshot

S={'action':'idle','loop_behavior':'loop','movement_mode':'in_place','starting_pose':'standing_front','motion_notes':'Subtle breathing, feet fixed.'}
def pose():
 a=np.zeros((120,80,4),np.uint8);a[12:70,30:50]=[80,90,100,255];a[70:110,30:38]=[40,50,60,255];a[70:110,42:50]=[40,50,60,255];return a
class MotionTests(unittest.TestCase):
 def test_still_and_subtle_movement_allowed(self):
  a=pose();frames=[a.copy() for _ in range(12)];frames[4][25:28,33:36,:3]=85;r=m.evaluate(frames,a,S,12);self.assertEqual(r['outcome'],'PASS_WITH_DIAGNOSTICS');self.assertTrue(r['standing_idle_contract'])
 def test_sustained_height_drop(self):
  a=pose();b=a.copy();b[:24]=0;r=m.evaluate([a]*4+[b]*5+[a]*4,a,S,12);self.assertIn('standing_height_collapse',[c['name'] for c in r['checks'] if c['status']=='FAIL']);self.assertEqual(r['outcome'],'FAIL')
 def test_one_frame_not_hard_fail(self):
  a=pose();b=a.copy();b[:24]=0;r=m.evaluate([a]*5+[b]+[a]*6,a,S,12);self.assertEqual(r['outcome'],'PASS_WITH_DIAGNOSTICS')
 def test_planted_contact_change(self):
  a=pose();b=a.copy();b[70:]=np.roll(b[70:],22,axis=1);r=m.evaluate([a]*3+[b]*5+[a]*3,a,S,12);self.assertIn('planted_contact_change',[c['name'] for c in r['checks'] if c['status']=='FAIL'])
 def test_action_specific_no_hard_reject(self):
  a=pose();b=np.roll(a,18,axis=1);r=m.evaluate([b]*12,a,{**S,'action':'walking'},12);self.assertEqual(r['outcome'],'PASS_WITH_DIAGNOSTICS');self.assertFalse(r['standing_idle_contract']);self.assertTrue(all(x['status']=='NOT_APPLICABLE' for x in r['checks']))
 def test_distinct_endpoints_no_idle_hard_reject(self):
  a=pose();b=np.roll(a,18,axis=1);r=m.evaluate([b]*12,a,S,12,end_ref=b);self.assertEqual(r['outcome'],'PASS_WITH_DIAGNOSTICS');self.assertFalse(r['standing_idle_contract'])
 def test_opt_in_preflight_before_provider_and_preserves_revision(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);rev=p/'r001';rev.mkdir();q=rev/'qa.json';q.write_text('{"checks":[{"name":"integrity","status":"PASS"}]}');(rev/'generation-manifest.json').write_text(json.dumps({'qa_report':str(q)}));c=ProductionController.__new__(ProductionController);c.manifest={'retry_policy':{'deterministic_motion_preflight':True}};c.run=p;c.state={'jobs':{'j':{}}};c._budget_job='j';c._studio_single=True;r={'outcome':'FAIL','checks':[{'name':'planted_contact_change','status':'FAIL','detail':'measured'}],'source':{'generation_manifest_sha256':'test'}}
   with patch.object(c,'update') as u,patch.object(m,'inspect',return_value=r),patch.object(c,'validator_call') as call,patch.object(c,'is_deferred',return_value=False),patch.object(c,'stop_requested',return_value=False):
    c.safe('j',lambda:c.semantic(rev,'test'));call.assert_not_called();self.assertEqual(u.call_args.kwargs['status'],'LOCAL_MOTION_FAIL');self.assertIsNone(u.call_args.kwargs['report']);self.assertTrue(Path(u.call_args.kwargs['motion_preflight_report']).is_file());self.assertFalse((p/'tera-budget.json').exists())
 def test_existing_technical_fail_skips_geometry(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);rev=p/'r001';rev.mkdir();q=rev/'qa.json';q.write_text('{"checks":[{"name":"binary_alpha","status":"FAIL"}]}');(rev/'generation-manifest.json').write_text(json.dumps({'qa_report':str(q)}));c=ProductionController.__new__(ProductionController);c.run=p
   with patch.object(m,'inspect') as inspect:
    with self.assertRaises(m.Rejected):c.motion_preflight(rev)
    inspect.assert_not_called()
if __name__=='__main__':unittest.main()

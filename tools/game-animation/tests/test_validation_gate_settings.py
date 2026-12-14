import sys,tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import validation_gate as gate,production_controller as pc
from production_controller import ProductionController
class GateTests(unittest.TestCase):
 def test_default_on_and_disabled_refuses_provider(self):
  self.assertTrue(gate.enabled({}));c=ProductionController.__new__(ProductionController);c.manifest={'retry_policy':{'tera_validation_gate':False}}
  with patch.object(pc.vv,'run') as run:
   with self.assertRaises(gate.Disabled):c.validator_call(run)
   run.assert_not_called()
 def test_disabled_semantic_keeps_cpu_and_explicit_receipt(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);(p/'generation-manifest.json').write_text('{}');c=ProductionController.__new__(ProductionController);c.manifest={'retry_policy':{'tera_validation_gate':False}};c.run=p
   with patch.object(c,'motion_preflight') as qc,patch.object(c,'validator_call') as provider:
    r,rp=c.semantic(p,'test');qc.assert_called_once_with(p,None);provider.assert_not_called();self.assertEqual(r['outcome'],'SKIPPED');self.assertTrue(gate.valid(c.manifest,p,r));self.assertFalse(gate.valid({},p,r));self.assertEqual(json.loads(Path(rp).read_text()),r)
    with self.assertRaises(gate.Disabled):c.semantic(p,'test_pose',True)
    (p/'generation-manifest.json').write_text('{"changed":true}');self.assertFalse(gate.valid(c.manifest,p,r))
 def test_local_failure_never_bypassed(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);(p/'generation-manifest.json').write_text('{}');c=ProductionController.__new__(ProductionController);c.manifest={'retry_policy':{'tera_validation_gate':False}};c.run=p
   with patch.object(c,'motion_preflight',side_effect=ValueError('local gate failed')),patch.object(c,'validator_call') as provider:
    with self.assertRaisesRegex(ValueError,'local gate failed'):c.semantic(p,'test')
    provider.assert_not_called();self.assertFalse((p/'semantic-bypasses').exists())
 def test_skipped_candidate_requires_owner_and_real_boundary_gate(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);q=p/'qa.json';q.write_text('{"checks":[]}');(p/'manifest.json').write_text('{}');(p/'generation-manifest.json').write_text(json.dumps({'sprite_revision':str(p),'qa_report':str(q)}));c=ProductionController.__new__(ProductionController);c.manifest={'retry_policy':{'tera_validation_gate':False,'severity_aware_qa':True,'autonomous_terra':True}};r=gate.receipt(p);s={'loop_behavior':'loop'}
   with patch.object(c,'update') as update,patch.object(pc.motion_finalizer,'finalize',return_value=p),patch.object(pc.motion_finalizer,'verify',return_value={'kind':'canonical_loop'}):
    c.finalize_motion('test',s,p,r,'receipt');self.assertEqual(update.call_args.kwargs['status'],'FAMILY_CANDIDATE');self.assertFalse(update.call_args.kwargs['owner_visual_approval']);self.assertTrue(any(x.kwargs.get('semantic_gate')=='SKIPPED' for x in update.call_args_list))
   with patch.object(c,'update') as update,patch.object(pc.motion_finalizer,'finalize',side_effect=ValueError('bad endpoints')):
    c.finalize_motion('test',s,p,r,'receipt');self.assertEqual(update.call_args.kwargs['status'],'LOOP_REVIEW_REQUIRED')
if __name__=='__main__':unittest.main()

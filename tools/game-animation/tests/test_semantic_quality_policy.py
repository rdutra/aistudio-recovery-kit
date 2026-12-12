import sys,unittest,tempfile,json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import semantic_quality_policy as q
from production_controller import ProductionController
import terra_retry


def report(*overrides):
 checks={n:{'name':n,'status':'PASS','severity':'INFO','detected_issues':[]} for n in q.CRITICAL}
 for n,status,severity,issues in overrides:checks[n]={'name':n,'status':status,'severity':severity,'detected_issues':issues}
 return {'checks':list(checks.values())}

class SeverityTests(unittest.TestCase):
 def test_cosmetic_duplicate_continuity_and_endpoint_classified(self):
  r=report(('clothing_and_distinguishing_graphics','FAIL','HIGH',['The required strap color is inconsistent.']),('character_and_prop_continuity','FAIL','HIGH',['The strap appearance varies.']),('pixel_art_and_style_consistency','FAIL','MEDIUM',['Speckled texture on jacket.']),('pose_phase_and_transition_compatibility','FAIL','HIGH',['The endpoint does not return to neutral.']))
  a=q.classify(r);self.assertEqual(len(a['cosmetic_warnings']),3);self.assertEqual(len(a['repairable']),1);self.assertFalse(a['blockers']);self.assertFalse(a['unresolved']);self.assertEqual(r['checks'][-1]['status'],'FAIL')
 def test_material_defects_never_downgraded(self):
  for n,issue in [('clothing_and_distinguishing_graphics','The shirt graphic is materially replaced.'),('character_and_prop_continuity','An extra hand appears beside a shoe.'),('unexpected_props','Visible bag appearance.'),('missing_or_deformed_limbs','Shoe color and missing foot.'),('intended_action_and_motion','The character turns sideways.'),('view_direction','Wrong orientation.')]:
   a=q.classify(report((n,'FAIL','HIGH',[issue])));self.assertTrue(a['blockers'],n)
 def test_critical_uncertainty_stays_unresolved(self):
  self.assertTrue(q.classify(report(('intended_action_and_motion','REVIEW_REQUIRED','MEDIUM',['Cannot establish gait.'])))['unresolved']);self.assertTrue(q.classify({'checks':[]})['unresolved']);self.assertTrue(q.classify(report(('character_specific_color_placement','FAIL','BLOCKER',['Shoe color differs.'])))['blockers'])
 def test_technical_and_finalizer_gates_preserved(self):
  with tempfile.TemporaryDirectory() as d:
   rev=Path(d);sprite=rev/'sprite';sprite.mkdir();(sprite/'manifest.json').write_text('{}');qa=rev/'qa.json';qa.write_text('{"checks":[{"name":"integrity","status":"PASS"}]}');(rev/'generation-manifest.json').write_text(json.dumps({'sprite_revision':str(sprite),'qa_report':str(qa)}));c=ProductionController.__new__(ProductionController);c.manifest={'retry_policy':{'severity_aware_qa':True,'autonomous_terra':True}};r=report(('character_specific_color_placement','FAIL','MEDIUM',['One shoe color differs.']));s={'loop_behavior':'loop'}
   with patch.object(c,'update') as update,patch('production_controller.motion_finalizer.finalize',return_value=rev/'family'),patch('production_controller.motion_finalizer.verify',return_value={'kind':'canonical_loop'}):
    c.finalize_motion('idle',s,rev,r,'report');self.assertEqual(update.call_args.kwargs['status'],'FAMILY_CANDIDATE');self.assertFalse(update.call_args.kwargs['owner_visual_approval']);self.assertIn('shoe color',update.call_args.kwargs['reason'])
   with patch.object(c,'update') as update,patch('production_controller.motion_finalizer.finalize',side_effect=ValueError('bad seam')):
    c.finalize_motion('idle',s,rev,r,'report');self.assertEqual(update.call_args.kwargs['status'],'LOOP_REVIEW_REQUIRED')
   qa.write_text('{"checks":[{"name":"integrity","status":"FAIL"}]}')
   with patch.object(c,'update') as update,patch('production_controller.motion_finalizer.finalize') as final:
    c.finalize_motion('idle',s,rev,r,'report');final.assert_not_called();self.assertEqual(update.call_args.kwargs['status'],'TECHNICAL_FAIL')
 def test_cosmetic_retry_uses_cpu_but_rejected_revision_does_not(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);spec=p/'spec.json';spec.write_text(json.dumps({'starting_image':'a','end_image':'a','action':'idle','generation':{'engine':'ltx'}}));r=p/'report.json';r.write_text(json.dumps(report(('character_specific_color_placement','FAIL','MEDIUM',['A shoe color differs.']))));qa=p/'qa.json';qa.write_text('{"checks":[{"status":"PASS"}]}');(p/'generation-manifest.json').write_text(json.dumps({'qa_report':str(qa)}));v={'status':'SEMANTIC_FAIL','spec':str(spec),'revision':d,'report':str(r)};m={'retry_policy':{'autonomous_terra':True,'severity_aware_qa':True}};j={'id':'idle'};self.assertEqual(terra_retry.plan(j,v,{},m)['engine'],'cpu');self.assertEqual(terra_retry.plan(j,v,{},m,{'decision':'VISUAL_REJECTED','artifact':d},{'result':'CORRECTION_RENDERED'})['engine'],'ltx')

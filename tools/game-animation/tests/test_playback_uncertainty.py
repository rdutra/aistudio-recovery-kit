import json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import semantic_quality_policy as q,terra_retry as t
from production_controller import ProductionController

def report():
    cs={n:{'name':n,'status':'PASS','severity':'INFO','detected_issues':[]} for n in q.CRITICAL}
    cs['intended_action_and_motion']={'name':'intended_action_and_motion','status':'REVIEW_REQUIRED','severity':'MEDIUM','detected_issues':['Natural timing and weight transfer through the pivot remain unresolved.'],'evidence':['The head, torso, legs and feet change orientation between 0.250s and 1.083s.','Ordered stills alone do not establish how natural weight transfer feels in playback.']}
    return {'checks':list(cs.values())}

class PlaybackTests(unittest.TestCase):
    def test_playback_only_eligible(self):
        a=q.playback_assessment(report());self.assertTrue(a);self.assertEqual(len(a['playback_warnings']),1);self.assertFalse(a['unresolved'])
    def test_visual_defects_or_other_critical_uncertainty_never_admitted(self):
        for name,status,issue in [('intended_action_and_motion','FAIL','Wrong movement'),('intended_action_and_motion','REVIEW_REQUIRED','Natural timing and missing foot remain unresolved.'),('missing_or_deformed_limbs','REVIEW_REQUIRED','Anatomy ambiguous'),('character_identity','FAIL','Wrong face'),('view_direction','FAIL','Turns around')]:
            r=report();c=next(x for x in r['checks'] if x['name']==name);c.update(status=status,detected_issues=[issue]);self.assertIsNone(q.playback_assessment(r),name)
        r=report();next(x for x in r['checks'] if x['name']=='intended_action_and_motion')['evidence'].append('The feet are merged in the still frames.');self.assertIsNone(q.playback_assessment(r))
    def test_admission_preserves_technical_and_exact_review_binding(self):
        with tempfile.TemporaryDirectory() as d:
            rev=Path(d);sprite=rev/'sprite';sprite.mkdir();(sprite/'manifest.json').write_text('{}');qa=rev/'qa.json';qa.write_text('{"checks":[{"name":"integrity","status":"PASS"}]}');(rev/'generation-manifest.json').write_text(json.dumps({'sprite_revision':str(sprite),'qa_report':str(qa)}));c=ProductionController.__new__(ProductionController);c.manifest={'retry_policy':{'severity_aware_qa':True,'autonomous_terra':True,'playback_uncertainty_owner_review':True}};s={'loop_behavior':'one_shot'}
            with patch.object(c,'update') as u,patch('production_controller.motion_finalizer.finalize',return_value=rev/'family') as f,patch('production_controller.motion_finalizer.verify',return_value={'kind':'one_shot'}),patch('production_controller.temporal_evidence.verify_review_binding',return_value={'verified':True}):
                c.finalize_motion('turn',s,rev,report(),'report',trim_holds=True);self.assertEqual(u.call_args.kwargs['status'],'FAMILY_CANDIDATE');self.assertFalse(u.call_args.kwargs['owner_visual_approval']);self.assertIn('owner playback review',u.call_args.kwargs['reason']);self.assertTrue(f.call_args.kwargs['trim_holds'])
            with patch.object(c,'update') as u,patch('production_controller.motion_finalizer.finalize',return_value=rev/'family'),patch('production_controller.motion_finalizer.verify',return_value={'kind':'one_shot'}),patch('production_controller.temporal_evidence.verify_review_binding',side_effect=ValueError('changed evidence')):
                c.finalize_motion('turn',s,rev,report(),'report');self.assertEqual(u.call_args.kwargs['status'],'REVIEW_REQUIRED')
            qa.write_text('{"checks":[{"name":"integrity","status":"FAIL"}]}')
            with patch.object(c,'update') as u,patch('production_controller.motion_finalizer.finalize') as f:
                c.finalize_motion('turn',s,rev,report(),'report');self.assertEqual(u.call_args.kwargs['status'],'TECHNICAL_FAIL');f.assert_not_called()
    def test_existing_trim_reuses_review_without_regeneration(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);rev=root/'r001';rev.mkdir();(rev/'source').mkdir();s={'starting_image':'a','end_image':'b','action':'turning','loop_behavior':'one_shot','generation':{'engine':'h3'}};spec=rev/'source/animation-spec.json';spec.write_text(json.dumps(s));qa=rev/'qa.json';qa.write_text('{"checks":[{"status":"PASS"}]}');(rev/'generation-manifest.json').write_text(json.dumps({'qa_report':str(qa)}));rp=root/'review'/'terra'/'visual-validation-report.json';rp.parent.mkdir(parents=True);rp.write_text(json.dumps(report()));(rp.parent.parent/'request.json').write_text(json.dumps({'specification':{'verified_repair':{'kind':'one_shot'},'temporal_trim':{'version':'test'},'temporal_evidence':{'all_exported_frames':True}}}));v={'status':'REVIEW_REQUIRED','revision':str(rev),'report':str(rp),'spec':str(spec)};m={'retry_policy':{'autonomous_terra':True,'severity_aware_qa':True,'playback_uncertainty_owner_review':True}};plan=t.plan({'id':'turn'},v,{},m);self.assertEqual(plan['engine'],'cpu');self.assertTrue(plan['evidence']['trim_holds']);self.assertTrue(plan['evidence']['admit_reviewed_playback']);c=ProductionController.__new__(ProductionController)
            with patch.object(c,'update'),patch.object(c,'finalize_motion') as f,patch.object(c,'semantic') as sem,patch.object(c,'generate') as gen:
                c.retry_animation('turn',v,plan,report());f.assert_called_once();self.assertTrue(f.call_args.kwargs['trim_holds']);sem.assert_not_called();gen.assert_not_called()

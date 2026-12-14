import json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import finalize_registered_motion as f
import idle_recovery as ir,recovery_first as rf,semantic_quality_policy as sq,terra_retry as tr
from production_controller import ProductionController

def idle_report():
    checks=[{'name':n,'status':'PASS','severity':'INFO','detected_issues':[]} for n in sq.CRITICAL]
    c=next(c for c in checks if c['name']=='intended_action_and_motion');c.update(status='REVIEW_REQUIRED',severity='MEDIUM',detected_issues=['The intended breathing and occasional blink cannot be confirmed from the supplied samples.'],evidence=['The ordered samples from 0.000s to 3.000s show a stationary standing pose with feet planted; subtle breathing and an occasional blink are not clearly established by these stills.'])
    return {'checks':checks}

class RecoveryFirstTests(unittest.TestCase):
 def test_action_specific_idle_not_general_waiver(self):
    r=idle_report();s={'action':'idle','loop_behavior':'loop'}
    self.assertIsNotNone(sq.playback_assessment(r,s,True));self.assertIsNone(sq.playback_assessment(r,{'action':'walking','loop_behavior':'loop'},True))
    self.assertIsNone(sq.playback_assessment(r,s,False));c=next(x for x in r['checks'] if x['name']=='intended_action_and_motion');c['evidence'].append('The figure squats in several frames.');self.assertIsNone(sq.playback_assessment(r,s,True))
 def test_unchanged_anatomy_gate(self):
    r=idle_report();next(x for x in r['checks'] if x['name']=='missing_or_deformed_limbs').update(status='REVIEW_REQUIRED',severity='MEDIUM',detected_issues=['Leg deformation is possible.']);self.assertIsNone(sq.playback_assessment(r,{'action':'idle','loop_behavior':'loop'},True))
 def test_historical_selection_and_owner_rejection(self):
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp);a=p/'r001';b=p/'r002';a.mkdir();b.mkdir();video=p/'source.mp4';video.write_bytes(b'test');g={'video_sha256':'abc','video_path':str(video)};rp=p/'report.json';rp.write_text(json.dumps(idle_report()));
        for r in (a,b):
            (r/'source').mkdir();(r/'source/animation-spec.json').write_text('{"action":"idle","loop_behavior":"loop"}');(r/'generation-manifest.json').write_text(json.dumps(g))
        v={'revision':str(b),'status':'REVIEW_REQUIRED'};idx={'abc':(rp,idle_report())}
        with patch.object(rf,'signature',side_effect=lambda rev:('same',) if rev in (a,b) else None):
            choices=rf.select({'id':'test'},v,{},None,idx);self.assertEqual(len(choices),2);self.assertEqual(Path(choices[0]['revision']),b)
            self.assertEqual(rf.select({'id':'test'},v,{}, {'decision':'VISUAL_REJECTED'},idx),[])
            self.assertEqual(len(rf.select({'id':'test'},v,{'historical_attempts':[choices[0]['key']]},None,idx)),0) # same immutable manifest and report checksum
            self.assertEqual(len(rf.select({'id':'test'},v,{},None,idx,[{'decision':'VISUAL_REJECTED','artifact':str(a)}])),1)
            video.unlink();self.assertEqual(rf.select({'id':'test'},v,{},None,idx),[])
 def test_generated_idle_crop_and_localization(self):
    start=np.zeros((80,48,4),dtype=np.uint8);start[10:70,14:34]=[50,60,70,255]
    frames=[start.copy() for _ in range(25)]
    for i in range(3,22):frames[i][20:25,19:24,:3]=[52+(i%4),63,72]
    # An unrelated terminal defect must be excluded by a contiguous crop.
    frames[-1]=np.roll(start,10,axis=1)
    fs,ids,meta=ir.select(frames,start,start,12);self.assertNotIn(24,ids);self.assertTrue(all(np.array_equal(f,frames[i]) for f,i in zip(fs,ids)));self.assertFalse(meta['localized'])
    # Upper pixels are generated; lower pixels are immutable artwork.
    altered=[x.copy() for x in frames[:-1]]
    for x in altered[3:22]:x[53:70]=np.roll(x[53:70],5,axis=1)
    fs,ids,meta=ir.select(altered,start,start,12,True);cut=meta['cut_y'];self.assertTrue(all(np.array_equal(f[cut:],start[cut:]) and np.array_equal(f[:cut],altered[i][:cut]) for f,i in zip(fs,ids)))
    with self.assertRaises(ValueError):ir.select([start]*25,start,start,12)
 def test_repeated_failure_changes_generation_strategy(self):
    sp={'action':'idle','motion_notes':'Approved design','generation':{'seed':1}}
    self.assertIsNone(rf.strategy_for(sp,{'lower_body_idle_drift':2},{}));self.assertEqual(rf.strategy_for(sp,{'lower_body_idle_drift':3},{}),'anchored_idle_h3');self.assertEqual(rf.strategy_for(sp,{'lower_body_idle_drift':3},{'last_strategy':'anchored_idle_h3'}),'positive_idle_ltx')
    corrected=tr.corrected(sp,{},'Do not change feet',4,'anchored_idle_h3');self.assertIn('Approved design',corrected['motion_notes']);self.assertIn('Do not change feet',corrected['motion_notes']);self.assertIn('Quiet held pose',corrected['motion_notes'])
 def test_retry_record_remembers_history(self):
    state={};plan={'count':1,'review_id':'x','ltx_failures':0,'engine':'cpu','limit':5,'delay':900,'historical_recovery':{'key':'abc'}};tr.begin(state,'j',plan);self.assertEqual(state['terra_auto_retries']['j']['historical_attempts'],['abc'])

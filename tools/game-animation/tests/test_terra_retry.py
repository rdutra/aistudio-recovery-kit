import datetime as dt,json,tempfile,unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import terra_retry as t
class RetryTests(unittest.TestCase):
 def test_engine_priority(self):
  s={'starting_image':'a','end_image':'a','action':'walking'}
  self.assertEqual(t.engine(s),'ltx');self.assertEqual(t.engine(s,1,1),'ltx');self.assertEqual(t.engine(s,2,2),'h3')
  self.assertEqual(t.engine({**s,'action':'idle'},2,2),'ltx');self.assertEqual(t.engine({**s,'end_image':'b'}),'h3')
 def test_feedback_preserves_identity(self):
  s={'starting_image':'a','end_image':'a','action':'walking','motion_notes':'base','generation':{'seed':2},'palette':{'version':'a'}}
  r={'checks':[{'name':'feet','status':'FAIL','evidence':['feet sliding'],'corrective_generation_instructions':''}]}
  new=t.corrected(s,r,'keep coat',1)
  self.assertIn('feet sliding',new['motion_notes']);self.assertIn('keep coat',new['motion_notes']);self.assertEqual(new['palette'],s['palette']);self.assertEqual(new['starting_image'],s['starting_image']);self.assertNotEqual(new['generation']['seed'],2)
  self.assertNotIn('feet sliding',t.corrected(new,{},'keep coat',2)['motion_notes'])
 def test_retry_wave_and_owner_holds(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'spec.json';p.write_text(json.dumps({'starting_image':'a','end_image':'a','action':'walking','generation':{'engine':'ltx'}}))
   j={'id':'walk'};v={'status':'SEMANTIC_FAIL','spec':str(p)};m={'retry_policy':{'autonomous_terra':True,'automatic_corrections_per_asset':5}};s={};r={'decision':'VISUAL_REJECTED','note':'fix'}
   self.assertIsNone(t.plan(j,v,s,m,r));a=t.plan(j,v,s,m,r,{'result':'CORRECTION_RENDERED'});self.assertEqual(a['engine'],'ltx');rec=t.begin(s,'walk',a)
   self.assertIsNone(t.plan(j,v,s,m,r,{'result':'CORRECTION_RENDERED'}));future=dt.datetime.now(dt.timezone.utc)+dt.timedelta(hours=1)
   b=t.plan(j,v,s,m,r,{'result':'CORRECTION_RENDERED'},future);self.assertEqual(b['count'],2);self.assertNotEqual(a['key'],b['key'])
   for change in ({'deferred':True},{'pose_art_hold':True}):self.assertIsNone(t.plan({**j,**change},v,s,m))
   self.assertIsNone(t.plan(j,{**v,'automatic_retry_cancelled':True},s,m));self.assertIsNone(t.plan(j,v,s,m,{'decision':'VISUAL_APPROVED'},{}))
   rec['count']=5;rec['next_at']=(future-dt.timedelta(seconds=1)).isoformat();self.assertEqual(t.plan(j,v,s,m,r,{'result':'CORRECTION_RENDERED'},future)['count'],6)
 def test_existing_revision_review_only(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'spec.json';p.write_text(json.dumps({'starting_image':'a','end_image':'a','generation':{'engine':'ltx'}}));(Path(d)/'generation-manifest.json').write_text('{}')
   a=t.plan({'id':'walk'},{'status':'BLOCKED','spec':str(p),'revision':d},{},{'retry_policy':{'autonomous_terra':True}});self.assertTrue(a['review_only']);self.assertEqual(a['engine'],'cpu')

 def test_compact_failure_priority_and_old_prompt_removal(self):
  spec={'motion_notes':'Walk naturally.\nTerra identified concrete visual defects. Correction: stale text\nOwner playback correction (mandatory): stale note','generation':{'seed':1},'starting_image':'a','end_image':'a'}
  report={'checks':[{'name':'style','status':'REVIEW_REQUIRED','corrective_generation_instructions':'irrelevant uncertainty'}, {'name':'view_direction','status':'FAIL','corrective_generation_instructions':'Face forward throughout.','evidence':['at t=0.2 side-on']},{'name':'intended_action_and_motion','status':'FAIL','corrective_generation_instructions':'Alternate low steps.'}]}
  n=t.corrected(spec,report,'walk towards camera',1)['motion_notes'];self.assertIn('Walk naturally.',n);self.assertIn('walk towards camera',n);self.assertIn('Alternate low steps.',n);self.assertIn('Face forward throughout.',n);self.assertNotIn('stale',n);self.assertNotIn('irrelevant uncertainty',n);self.assertNotIn('t=0.2',n)
  self.assertEqual(t.compact_feedback({**report,'corrective_prompt':'Keep feet planted.'}),'Keep feet planted.')
 def test_resource_wait_is_automatic(self):
  now=dt.datetime.now(dt.timezone.utc);j={'id':'person_right_pose'};v={'status':'RESOURCE_WAIT','resource_retry_at':(now+dt.timedelta(minutes=5)).isoformat()};m={'retry_policy':{'autonomous_terra':True}}
  self.assertIsNone(t.plan(j,v,{},m,now=now));self.assertEqual(t.plan(j,v,{},m,now=now+dt.timedelta(minutes=6))['engine'],'flux')

 def test_cpu_route_once_and_hard_failures_regenerate(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);p=root/'spec.json';p.write_text(json.dumps({'starting_image':'a','end_image':'a','action':'idle','generation':{'engine':'ltx'}}));q=root/'qa.json';q.write_text(json.dumps({'checks':[{'name':'integrity','status':'PASS'}]}));(root/'generation-manifest.json').write_text(json.dumps({'qa_report':str(q)}));r=root/'report.json';r.write_text(json.dumps({'checks':[{'name':'intended_action_and_motion','status':'REVIEW_REQUIRED'}]}));j={'id':'idle'};v={'status':'REVIEW_REQUIRED','revision':d,'report':str(r),'spec':str(p)};m={'retry_policy':{'autonomous_terra':True}};state={}
   plan=t.plan(j,v,state,m);self.assertEqual(plan['engine'],'cpu');self.assertTrue(plan['evidence']);t.begin(state,'idle',plan);future=dt.datetime.now(dt.timezone.utc)+dt.timedelta(hours=1);self.assertEqual(t.plan(j,v,state,m,now=future)['engine'],'ltx')
   r.write_text(json.dumps({'checks':[{'name':'pose_phase_and_transition_compatibility','status':'FAIL'}]}));self.assertTrue(t.plan(j,{**v,'status':'SEMANTIC_FAIL'},{},m)['evidence']['explicit_endpoint_failure'])
   r.write_text(json.dumps({'checks':[{'name':'missing_or_deformed_limbs','status':'FAIL'}]}));self.assertEqual(t.plan(j,{**v,'status':'SEMANTIC_FAIL'},{},m)['engine'],'ltx')
   r.write_text(json.dumps({'checks':[{'name':'intended_action_and_motion','status':'REVIEW_REQUIRED'}]}));q.write_text(json.dumps({'checks':[{'name':'integrity','status':'FAIL'}]}));self.assertEqual(t.plan(j,v,{},m)['engine'],'ltx')

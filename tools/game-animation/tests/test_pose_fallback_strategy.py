import sys,tempfile,unittest,json,os
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import chatgpt_pose as cp,failure_strategy as fs,terra_retry as tr
M={'retry_policy':{'autonomous_terra':True,'chatgpt_pose_fallback':{'enabled':True,'max_attempts_per_job':2}}}
class Tests(unittest.TestCase):
 def test_route_after_two_memory_waits_and_cap(self):
  v={'status':'RESOURCE_WAIT','reason':'FLUX needs 18 GiB'};j={'id':'person_standing_right_pose'}
  self.assertIsNone(cp.route(M,v,{'resource_waits':1}));self.assertEqual(cp.route(M,v,{'resource_waits':2}),'chatgpt_image');self.assertEqual(cp.route(M,v,{'resource_waits':2,'chatgpt_pose_attempts':2}),'hold');self.assertIsNone(cp.route(M,{**v,'validation_pending':{'revision':'a'}},{'resource_waits':8}));s={'terra_auto_retries':{j['id']:{'resource_waits':2}}};self.assertEqual(tr.plan(j,v,s,M)['engine'],'chatgpt_image');self.assertIsNone(tr.plan({**j,'deferred':True},v,s,M))
 def test_visual_and_generation_failures(self):
  v={'status':'POSE_REVIEW_REQUIRED'};self.assertEqual(cp.route(M,v,{'pose_visual_failures':1,'pose_generation_failures':1}),'chatgpt_image');self.assertEqual(cp.route(M,{'status':'POSE_FALLBACK_HOLD'},{}),'hold')
 def test_builtin_image_copies_exact_thread_and_preserves_original(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);folder=p/'pose';folder.mkdir();ref=folder/'reference.png';Image.new('RGB',(384,576),'green').save(ref);(folder/'request.json').write_text(json.dumps({'reference_sha256':cp.digest(ref),'pose':'standing_right'}));(folder/'prompt.txt').write_text('Right view');thread='12345678-1234-1234-1234-123456789abc';home=p/'codex';
   def fake(cmd,**kw):
    self.assertIn('image_generation',cmd);self.assertIn('read-only',cmd);self.assertIn(str(ref.resolve()),cmd);out=home/'generated_images'/thread;out.mkdir(parents=True);Image.new('RGB',(1024,1536),'green').save(out/'exec-test.png');kw['stdout'].write(json.dumps({'type':'thread.started','thread_id':thread})+'\n');return SimpleNamespace(returncode=0)
   with patch.dict(os.environ,{'CODEX_HOME':str(home)}),patch.object(cp.shutil,'which',return_value='/bin/codex'),patch.object(cp.subprocess,'run',side_effect=fake):out=cp.generate(folder)
   self.assertEqual(Image.open(out).size,(512,768));self.assertEqual(Image.open(folder/'chatgpt-original.png').size,(1024,1536));self.assertEqual(json.loads((folder/'chatgpt-image-receipt.json').read_text())['candidate_sha256'],cp.digest(out));self.assertRaises(cp.PoseFallbackError,cp.generate,folder)
 def test_repeated_local_defect_alternates_same_endpoint_engine(self):
  report={'checks':[{'name':'planted_contact_change','status':'FAIL','detail':'foot region overlap'}]};t=fs.tags(report);self.assertIn('planted_contact',t);rows=[{'revision':'r2','engine':'ltx','tags':list(t)},{'revision':'r1','engine':'ltx','tags':list(t)}];sp={'starting_image':'a','end_image':'a','action':'idle','motion_notes':'Preserve canonical character.','generation':{'seed':1}};p=fs.choose(sp,rows,{});self.assertEqual(p['engine'],'h3');self.assertIn('planted_contact',p['strategy']);corrected=tr.corrected(sp,report,'No foot movement',3,p['strategy']);self.assertIn('Preserve canonical character.',corrected['motion_notes']);self.assertIn('No foot movement',corrected['motion_notes']);rows[0]['engine']='h3';self.assertEqual(fs.choose(sp,rows,{})['engine'],'ltx');self.assertIsNone(fs.choose(sp,[rows[0],{**rows[1],'tags':['prop']}],{}))
 def test_distinct_endpoints_never_route_to_ltx(self):
  sp={'starting_image':'a','end_image':'b','action':'turning'};rows=[{'revision':'r2','engine':'h3','tags':['orientation']},{'revision':'r1','engine':'h3','tags':['orientation']}];a=fs.choose(sp,rows,{});b=fs.choose(sp,rows,{'last_strategy':a['strategy']});self.assertEqual(a['engine'],'h3');self.assertEqual(b['engine'],'h3');self.assertNotEqual(a['strategy'],b['strategy']);self.assertNotEqual(fs.instruction(a['strategy']),fs.instruction(b['strategy']))
 def test_not_repeat_for_one_revision_or_provider_errors(self):
  rows=[{'revision':'r1','engine':'ltx','tags':['anatomy']}];self.assertIsNone(fs.choose({},rows,{}));self.assertIsNone(fs.choose({},rows+rows,{}));self.assertEqual(fs.tags({'checks':[]}),set())
 def test_strategy_record_survives_retry(self):
  s={'terra_auto_retries':{'p':{'chatgpt_pose_attempts':1,'pose_visual_failures':2,'pose_generation_failures':1,'resource_waits':8}}};p={'count':3,'review_id':'x','ltx_failures':0,'engine':'chatgpt_image','limit':5,'delay':900,'failure_signature':['orientation'],'failure_revisions':['r2','r1']};r=tr.begin(s,'p',p);self.assertEqual(r['chatgpt_pose_attempts'],1);self.assertEqual(r['pose_generation_failures'],1);self.assertEqual(r['failure_revisions'],['r2','r1'])
if __name__=='__main__':unittest.main()

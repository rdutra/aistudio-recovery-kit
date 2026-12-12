import hashlib,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from production_project import ProjectConfig,validate_manifest,StrategyRegistry,migrate_reference
from production_controller import ProductionController

class ProjectTests(unittest.TestCase):
 def fixture(self,root,name,character):
  base=root/'outputs'/name;base.mkdir(parents=True);d=base/'production';d.mkdir();(d/'specs').mkdir();ref=base/'refs';ref.mkdir();pose=ref/f'{character}_front.png';Image.new('RGBA',(64,96),(40,50,60,255)).save(pose)
  palette=base/'palette.json';palette.write_text(json.dumps({'version':'v1','colors':[[40,50,60]]}));sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
  profile=base/'profile.json';profile.write_text(json.dumps({'schema_version':'1.0','id':name,'palette':{'path':'palette.json','sha256':sha(palette)},'characters':{character:[{'path':str(pose.relative_to(base)),'sha256':sha(pose),'role':'identity_reference','label':'reference'}]},'shared_references':[]}))
  spec=d/'specs/template.json';spec.write_text(json.dumps({'character':character,'id':'idle','starting_image':str(pose),'end_image':str(pose),'generation':{'engine':'ltx'},'action':'idle'}));m={'schema_version':'1.0','revision':'v1','jobs':[{'id':'idle','character':character,'spec':str(spec),'generation_engine':'ltx'}]};(d/'production-manifest.json').write_text(json.dumps(m));paths={'base':base,'production':d,'profile':profile,'animations':root/'outputs'/f'{name}-animations','reviews':root/'outputs'/f'{name}-reviews','template':spec,'reference_dir':ref};cfg={'schema_version':'1.0','project_id':name,'approval_policy':'final_owner_only','paths':{k:str(v.relative_to(root)) for k,v in paths.items()},'registration':{'frame_size':[64,96],'ground_anchor':[32,80]}};f=d/'production-project.json';f.write_text(json.dumps(cfg));return ProjectConfig.load(f,root),f,cfg
 def test_two_independent_projects_run_same_controller_and_strategy(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);a,_,_=self.fixture(root,'space','pilot');b,_,_=self.fixture(root,'forest','elf');registry=StrategyRegistry();registry.register('animation_spec',lambda c,j:c.animation(j['id'],json.loads(Path(j['spec']).read_text())))
   for p in (a,b):
    c=ProductionController(p);c._studio_single=True;j=c.manifest['jobs'][0];spec=json.loads(Path(j['spec']).read_text());selected=c.queue_spec(spec,'idle');self.assertEqual(selected['generation']['engine'],'ltx');self.assertEqual(selected['character'],j['character']);self.assertNotIn('production_approval',spec)
    # Provider boundaries are mocked, but the shared orchestration, project isolation and state persistence run for real.
    rev=c.out/j['character']/'idle'/'r001';rev.mkdir(parents=True);(rev/'generation-manifest.json').write_text('{}')
    with patch.object(c,'semantic',return_value=({'checks':[]},'report')),patch.object(c,'finalize_motion',side_effect=lambda jid,s,r,qa,rp:c.update(jid,status='FAMILY_CANDIDATE',revision=str(r),owner_visual_approval=False)):
     registry.execute(c,j)
    self.assertEqual(json.loads(c.statepath.read_text())['jobs']['idle']['status'],'FAMILY_CANDIDATE');self.assertFalse(c.state['production_approval']);self.assertEqual(c.project.data['project_id'],p.data['project_id'])
   self.assertNotEqual(a.path('animations'),b.path('animations'))
 def test_config_path_escape_and_dependency_cycles_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);_,f,c=self.fixture(root,'test','hero');c['paths']['animations']='../../escape';f.write_text(json.dumps(c))
   with self.assertRaises(ValueError):ProjectConfig.load(f,root)
   with self.assertRaises(ValueError):validate_manifest({'revision':'v1','jobs':[{'id':'a','depends_on':['b']},{'id':'b','depends_on':['a']}]})
 def test_migration_data_not_hardcoded(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'pal.json';p.write_text('{"version":"v1"}');spec={'character':'elf','id':'old','starting_image':'old','motion_notes':'old-design'};job={'id':'elf_turn','character':'elf','from_pose':'front','to_pose':'back'};m={'character_design_revisions':{'elf':'new-design'},'character_palettes':{'elf':str(p)}};rule={'character':'elf','views':['front','back'],'revisioned_id':True,'replace_note':'old-design','append_note':'preserve ears'};s=migrate_reference(spec,job,rule,m,lambda c,v:v,lambda c,v:c+'_'+v)
   self.assertEqual(s['id'],'turn_h3_new-design');self.assertEqual(s['end_image'],'back');self.assertIn('preserve ears',s['motion_notes']);self.assertEqual(spec['id'],'old')

 def test_shared_retry_reads_immutable_spec_and_revalidates(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);p,_,_=self.fixture(root,'space','pilot');c=ProductionController(p);job=c.manifest['jobs'][0];spec=json.loads(Path(job['spec']).read_text());rev=c.out/'pilot'/'idle'/'r001';(rev/'source').mkdir(parents=True);(rev/'source/animation-spec.json').write_text(json.dumps(spec));v={'spec':job['spec'],'revision':str(rev)}
   with patch.object(c,'generate',return_value=rev),patch.object(c,'semantic',return_value=({'checks':[]},'report')) as qa,patch.object(c,'finalize_motion') as final:
    c.retry_animation('idle',v,{'engine':'ltx','count':1,'review_only':False},{})
    qa.assert_called_once();self.assertEqual(final.call_args.args[1],spec)
   with patch('production_controller.motion_finalizer.finalize',return_value=rev/'family'),patch('production_controller.motion_finalizer.verify',return_value={'kind':'canonical_loop'}),patch.object(c,'semantic',return_value=({'checks':[]},'report')) as qa,patch.object(c,'finalize_motion') as final,patch.object(c,'generate') as gen:
    c.retry_animation('idle',v,{'engine':'cpu','count':1,'review_only':False,'evidence':{'explicit_endpoint_failure':False}},{})
    gen.assert_not_called();self.assertTrue(qa.call_args.kwargs['enhanced']);final.assert_called_once()

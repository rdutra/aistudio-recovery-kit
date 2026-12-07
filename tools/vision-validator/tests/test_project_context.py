import json,sys,tempfile,unittest,hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from project_context import contextualize,load_profile
import vision_validator as vv
class ProjectContextTests(unittest.TestCase):
 def test_context_and_hash_guard(self):
  with tempfile.TemporaryDirectory() as t:
   p=Path(t); (p/'palette.json').write_text('{"colors":[[1,2,3]]}');(p/'ref.png').write_bytes(b'fixture')
   def entry(n):return {'path':n,'sha256':hashlib.sha256((p/n).read_bytes()).hexdigest(),'role':'approved_character_reference','label':'approved front'}
   profile={'schema_version':'1.0','id':'test','palette':{**entry('palette.json'),'version':'x','maturity':'candidate'},'shared_references':[],'characters':{'father':[entry('ref.png')]},'style':'flat illustration','motion_standard':'natural','transition_standard':'same pose','character_notes':{'father':'glasses'},'scene_note':'lab'}
   path=p/'profile.json';path.write_text(json.dumps(profile))
   req={'task_type':'video','asset_id':'a','references':[],'specification':{}}
   out=contextualize(req,path,'father');self.assertEqual(out['specification']['art_context']['palette_rgb'],[[1,2,3]])
   self.assertFalse(out['references'][0]['pixel_art']);self.assertIn('illustrated_style_fidelity',out['additional_checks'])
   prompt=vv.requested_prompt(out,out['additional_checks'],out['references'],False,0);self.assertIn('Attachment order',prompt);self.assertIn('flat illustration',prompt)
   (p/'ref.png').write_bytes(b'changed')
   with self.assertRaises(ValueError):load_profile(path)

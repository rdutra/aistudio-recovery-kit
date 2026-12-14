import sys,tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
from PIL import Image,ImageDraw
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import unattended_anthropos as u,pose_owner_review as p
class DirectPoseTests(unittest.TestCase):
 def fixture(self,d,standing=True):
  root=Path(d);folder=root/'pose';folder.mkdir();r=root/'canonical.png';ref=Image.new('RGBA',(384,576));ImageDraw.Draw(ref).rectangle((130,40,253,520),fill=(70,60,50,255));ref.save(r);im=Image.new('RGB',(384,576),(0,255,0));ImageDraw.Draw(im).rectangle((130,40 if standing else 150,253,520),fill=(70,60,50));im.save(folder/'candidate.png');im.save(folder/'reference.png');(folder/'request.json').write_text(json.dumps({'pose':'standing_right' if standing else 'seated_reception_front','view':'right' if standing else 'front','reference_sha256':p.sha(folder/'reference.png')}));c=u.Controller.__new__(u.Controller);c.d=root;c.run=root/'run';c.profile=r;c.manifest={'retry_policy':{'tera_validation_gate':False}};c.state={'jobs':{'person_pose':{}}};c.reference_path=lambda *args:r;c.character_palette=lambda *args:[[70,60,50]];c.update=lambda j,**kw:c.state['jobs'][j].update(kw);return c,folder
 def test_standing_direct_review_and_exact_approval(self):
  with tempfile.TemporaryDirectory() as d:
   c,f=self.fixture(d)
   with patch.object(u,'load_profile'),patch.object(c,'validator_call') as validator:
    p.stage(c,'person_pose',f);v=c.state['jobs']['person_pose'];self.assertEqual(v['status'],'POSE_OWNER_REVIEW');self.assertIsNone(v.get('path'));_,m,h=p.artifact(c.d,'person_pose',v);self.assertEqual(m['stage'],'registered');p.submit(c.d,'person_pose',v,'approve','looks good');p.apply(c,'person_pose');self.assertEqual(v['status'],'PROVISIONAL_ENDPOINT');self.assertEqual(p.sha(v['path']),m['files']['registered']['sha256']);validator.assert_not_called()
 def test_seated_owner_landmarks_and_final_review(self):
  with tempfile.TemporaryDirectory() as d:
   c,f=self.fixture(d,False)
   with patch.object(u,'load_profile'),patch.object(c,'validator_call') as validator:
    p.stage(c,'person_pose',f);v=c.state['jobs']['person_pose'];self.assertEqual(p.artifact(c.d,'person_pose',v)[1]['stage'],'landmarks');self.assertRaises(ValueError,p.submit,c.d,'person_pose',v,'approve','');data=dict(zip(p.KEYS,[100,100,192,521,192,365]));p.submit(c.d,'person_pose',v,'prepare','',data);p.apply(c,'person_pose');self.assertEqual(p.artifact(c.d,'person_pose',v)[1]['stage'],'registered');p.submit(c.d,'person_pose',v,'approve','');p.apply(c,'person_pose');self.assertEqual(v['status'],'PROVISIONAL_ENDPOINT');self.assertEqual(v['hip'],[192,365]);validator.assert_not_called()
 def test_reject_and_hash_tamper(self):
  with tempfile.TemporaryDirectory() as d:
   c,f=self.fixture(d)
   with patch.object(u,'load_profile'):
    p.stage(c,'person_pose',f);v=c.state['jobs']['person_pose'];p.submit(c.d,'person_pose',v,'reject','wrong hair');p.apply(c,'person_pose');self.assertEqual(v['status'],'POSE_REVIEW_REQUIRED');self.assertIn('wrong hair',v['reason']);p.stage(c,'person_pose',f);v=c.state['jobs']['person_pose'];Path(v['registered_candidate']).write_bytes(b'changed');self.assertRaises(ValueError,p.artifact,c.d,'person_pose',v)
if __name__=='__main__':unittest.main()

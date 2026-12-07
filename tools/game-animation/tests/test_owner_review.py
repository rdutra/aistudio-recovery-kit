import copy,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import owner_review as o
class OwnerTests(unittest.TestCase):
 def test_revision_specific_and_idempotent(self):
  with tempfile.TemporaryDirectory() as td:
   d=Path(td);(d/'production-manifest.json').write_text(json.dumps({'jobs':[{'id':'test'}]}))
   a=d/'r001';a.mkdir();(a/'generation-manifest.json').write_text('{}')
   with patch.object(o,'current_artifact',return_value=a):
    with self.assertRaises(ValueError):o.submit(d,'test','VISUAL_REJECTED','')
    with self.assertRaises(ValueError):o.submit(d,'test','VISUAL_APPROVED','',expected_hash='wrong')
    x=o.submit(d,'test','VISUAL_APPROVED','looks good',expected_hash=o.sha(a/'generation-manifest.json'))
    y=o.submit(d,'test','VISUAL_APPROVED','looks good')
    self.assertEqual(x,y);self.assertTrue(o.valid(x))
    self.assertEqual(o.ledger(d)['history'],[])
    o.submit(d,'test','VISUAL_REJECTED','torso too large')
    self.assertEqual(len(o.ledger(d)['history']),1)
    (a/'generation-manifest.json').write_text('changed')
    self.assertFalse(o.valid(x))
 def test_correction_preserves_inputs(self):
  spec={'starting_image':'a','end_image':'b','camera':{'view':'fixed'},'motion_notes':'original','generation':{'seed':3,'quality':'high'}}
  original=copy.deepcopy(spec)
  new=o.corrected_spec(spec,{'note':'No chest inflation'},['hands still'])
  self.assertEqual(spec,original)
  self.assertEqual(new['starting_image'],'a');self.assertEqual(new['end_image'],'b');self.assertEqual(new['camera'],spec['camera'])
  self.assertEqual(new['generation']['quality'],'high')
  self.assertIn('No chest inflation',new['motion_notes']);self.assertIn('hands still',new['motion_notes'])

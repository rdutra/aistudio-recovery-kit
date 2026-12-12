import json,tempfile,unittest
from pathlib import Path
import review_findings as r

class ReviewFindingsTests(unittest.TestCase):
 def test_exact_animation_history_and_cosmetic_disposition(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);paths=[]
   for n,asset in enumerate(['linda-walk_left_h3_r005-r003','linda-walk_left_h3_r005-r005','linda-walk_left_other-r005','father-walk_left-r001']):
    p=root/f'review-{n}'/'terra'/'visual-validation-report.json';p.parent.mkdir(parents=True);p.write_text(json.dumps({'asset_id':asset,'outcome':'FAIL','summary':'Local strap defect','checks':[{'name':'clothing','status':'FAIL','severity':'HIGH','detected_issues':['Strap color varies.'],'evidence':['At 1.0s'],'recommended_action':'Check strap.'}]}));paths.append(p)
   index=r.index(root,['linda_walk_left','father_walk_left'],{});self.assertEqual(r.count_rejections(index['linda_walk_left']),2);self.assertEqual(r.count_rejections(index['father_walk_left']),1)
   entry=r.summarize(json.loads(paths[0].read_text()),paths[0],{'cosmetic_warnings':[{'name':'clothing'}]});self.assertEqual(entry['revision'],'r003');self.assertEqual(entry['findings'][0]['disposition'],'Cosmetic warning');self.assertEqual(entry['findings'][0]['status'],'FAIL')
 def test_current_pointer_supports_nonstandard_legacy_asset_id(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'legacy'/'terra'/'visual-validation-report.json';p.parent.mkdir(parents=True);p.write_text('{"asset_id":"custom_legacy_name","checks":[{"status":"FAIL"}]}');self.assertEqual(r.count_rejections(r.index(d,['asset'],{'asset':{'report':str(p)}})['asset']),1)

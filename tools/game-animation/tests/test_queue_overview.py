import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import queue_overview as q
class QueueOverviewTests(unittest.TestCase):
 def test_manifest_filters_history_and_orders_owner_actions(self):
  with tempfile.TemporaryDirectory() as t:
   d=Path(t);r=d/'unattended-v001';r.mkdir()
   jobs=[{'id':'father_walk_left','kind':'native_mirror'},{'id':'father_walk_front','spec':'spec'},{'id':'coworker_seated_typing','from_pose':'seated_keyboard'},{'id':'coworker_seated_talking','from_pose':'seated_turned'}]
   (d/'production-manifest.json').write_text(json.dumps({'revision':'v2','jobs':jobs,'deferred_diagonal_movement':{'job_count':24}}))
   (r/'status.json').write_text(json.dumps({'jobs':{'_controller':{'status':'STOPPED','manifest_revision':'v1'},'father_walk_ne':{'status':'BLOCKED'},'father_walk_front':{'status':'SEMANTIC_FAIL'},'coworker_seated_typing':{'status':'REVIEW_REQUIRED'}}}))
   reviews={k:{'artifact':k,'manifest_sha256':'hash','decision':v,'note':'note','recorded_at':'2026-12-06'} for k,v in [('father_walk_front','VISUAL_REJECTED'),('coworker_seated_typing','VISUAL_APPROVED')]}
   (d/'human-visual-reviews.json').write_text(json.dumps({'reviews':reviews}))
   s=q.snapshot(d)
   self.assertEqual(len(s['rows']),4)
   self.assertEqual([x['id'] for x in s['rows'] if x['group']=='Owner actions'],['coworker_seated_typing','father_walk_front'])
   self.assertEqual(s['counts'],{'Owner actions':2,'Queued':1,'Native reuse':1})
   self.assertNotIn('father_walk_ne',q.html(d));self.assertIn('Pending manifest adoption',q.html(d))
   self.assertIn('24 diagonal jobs deferred',q.html(d))

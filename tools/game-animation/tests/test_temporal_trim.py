import unittest,sys
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import finalize_registered_motion as f
import temporal_trim as t
import semantic_quality_policy as q

class TrimTests(unittest.TestCase):
 def test_static_holds_only(self):
  a=np.zeros((48,48,4),np.uint8);a[12:35,8:20]=[40,50,60,255];z=np.roll(a,12,axis=1)
  fs=[a.copy() for _ in range(13)]+[np.roll(a,i,axis=1) for i in range(1,12)]+[z.copy() for _ in range(15)]
  ids,r=t.select(fs,a,z,12);self.assertEqual(ids,list(range(9,28)));self.assertEqual(r['removed_head_frames'],9);self.assertEqual(r['removed_tail_frames'],11);self.assertTrue(all(i in ids for i in range(13,24)))
 def test_unsafe_rejected(self):
  a=np.zeros((48,48,4),np.uint8);a[12:35,8:20]=[40,50,60,255];z=np.roll(a,12,axis=1)
  with self.assertRaises(ValueError):t.select([a]*20,a,a,12)
  with self.assertRaises(ValueError):t.select([a]*20,a,z,12)
 def test_only_pacing_qualifies(self):
  c={'name':'intended_action_and_motion','status':'FAIL','severity':'MEDIUM','detected_issues':['Long static holds leave the requested progressive turn concentrated in a comparatively brief portion of the action.']}
  self.assertTrue(q.pacing_only({'checks':[c]}));self.assertFalse(q.pacing_only({'checks':[c,{'name':'character_identity','status':'FAIL'}]}));self.assertFalse(q.pacing_only({'checks':[{**c,'detected_issues':['Long static holds and incorrect foot movement']}]}));self.assertFalse(q.pacing_only({'checks':[{**c,'severity':'BLOCKER'}]}))

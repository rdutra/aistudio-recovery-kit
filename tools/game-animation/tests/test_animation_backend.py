import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from animation_backend import requires_rig_authoring,require_video_allowed
class AnimationBackendTests(unittest.TestCase):
 def test_video_disabled_for_character_motion_only(self):
  m={"retry_policy":{"rigged_animation_enabled":True}}
  j={"id":"linda_walk","generation_engine":"ltx"}
  r={"group":"Queued","planned_engine":"ltx"}
  self.assertTrue(requires_rig_authoring(m,j,r))
  self.assertFalse(requires_rig_authoring({},j,r))
  self.assertFalse(requires_rig_authoring(m,{"id":"linda_pose","generation_engine":"ltx"},r))
  self.assertFalse(requires_rig_authoring(m,j,{"group":"Owner actions","status":"APPROVAL_PENDING"}))
  self.assertFalse(requires_rig_authoring(m,j,{"group":"Queued","auto_retry":{"engine":"cpu"}}))
  self.assertTrue(requires_rig_authoring(m,j,{"group":"Owner actions","status":"CORRECTION_PENDING"}))
  self.assertFalse(requires_rig_authoring(m,j,{"group":"Active"}))
  with self.assertRaisesRegex(RuntimeError,"automatic LTX/H3"):require_video_allowed(m)
  require_video_allowed({})

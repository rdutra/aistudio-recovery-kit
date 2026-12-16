import sys, unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from generation_policy import resolve_policy, exhausted, check_resources, ResourceHold

class ResourcePolicyTests(unittest.TestCase):
 def test_no_lifetime_cap(self):
  p=resolve_policy({})
  for key in ('max_new_h3','max_new_ltx','max_new_pose','owner_directed_corrections_per_asset'):
   self.assertIsNone(p[key]);self.assertFalse(exhausted(100000,p[key]))
  self.assertEqual(p['extra_generations_per_asset'],2)
  self.assertFalse(exhausted(999,1000));self.assertTrue(exhausted(1000,1000))
  self.assertEqual(resolve_policy({'generation_budget':{'max_new_h3':1000}})['max_new_h3'],1000)
  self.assertEqual(resolve_policy({'retry_policy':{'automatic_corrections_per_asset':5}})['extra_generations_per_asset'],5)
  with self.assertRaises(ValueError):resolve_policy({'retry_policy':{'automatic_corrections_per_asset':21}})
 def test_resource_gates(self):
  p=resolve_policy({});free=lambda _:SimpleNamespace(free=31*1024**3)
  ok=lambda:{'memory':{'pressure_pct':57,'pressure_level':1}}
  check_resources('.',p,fetch=ok,disk_usage=free)
  with self.assertRaisesRegex(ResourceHold,'disk'):
   check_resources('.',p,fetch=lambda:self.fail('Should check disk first'),disk_usage=lambda _:SimpleNamespace(free=29*1024**3))
  check_resources('.',p,fetch=lambda:{'memory':{'pressure_pct':94,'pressure_level':1}},disk_usage=free)
  for memory in ({'pressure_pct':95,'pressure_level':1},{'pressure_pct':90,'pressure_level':2},{'pressure_pct':90},{'pressure_pct':50,'pressure_level':3},{'pressure_pct':50,'pressure_level':4},{}):
   with self.assertRaises(ResourceHold):check_resources('.',p,fetch=lambda:{'memory':memory},disk_usage=free)

 def test_explicit_stricter_policy(self):
  from generation_policy import memory_safe
  self.assertEqual(resolve_policy({})["max_memory_usage_pct"],95)
  self.assertFalse(memory_safe({"pressure_pct":90,"pressure_level":1},90))
  self.assertFalse(memory_safe({"pressure_pct":91,"pressure_level":2}))
  with self.assertRaises(ValueError):resolve_policy({"resource_policy":{"max_memory_usage_pct":96}})

 def test_pose_memory_wait_preserves_provider_eviction(self):
  from generation_policy import pose_memory_preflight,ResourceWait
  s={'memory':{'total_gb':24,'used_gb':13.5},'helper':{'alive':False}}
  with self.assertRaises(ResourceWait):pose_memory_preflight(s,40)
  pose_memory_preflight(s,50)
  pose_memory_preflight({**s,'helper':{'alive':True}},40)
  pose_memory_preflight(s,None)

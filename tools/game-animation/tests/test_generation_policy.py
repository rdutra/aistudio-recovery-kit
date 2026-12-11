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
  with self.assertRaises(ValueError):resolve_policy({'retry_policy':{'automatic_corrections_per_asset':3}})
 def test_resource_gates(self):
  p=resolve_policy({});free=lambda _:SimpleNamespace(free=31*1024**3)
  ok=lambda:{'memory':{'pressure_pct':57,'pressure_level':1}}
  check_resources('.',p,fetch=ok,disk_usage=free)
  with self.assertRaisesRegex(ResourceHold,'disk'):
   check_resources('.',p,fetch=lambda:self.fail('Should check disk first'),disk_usage=lambda _:SimpleNamespace(free=29*1024**3))
  for memory in ({'pressure_pct':90},{'pressure_pct':50,'pressure_level':4},{}):
   with self.assertRaises(ResourceHold):check_resources('.',p,fetch=lambda:{'memory':memory},disk_usage=free)

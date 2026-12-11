import sys, unittest, tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from generation_policy import resolve_policy, exhausted, check_resources, ResourceHold
import unattended_anthropos as u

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
 def test_resource_pause_does_not_start_job(self):
  with tempfile.TemporaryDirectory() as folder:
   c=u.Controller.__new__(u.Controller);c.run=Path(folder);c.state={'policy':resolve_policy({})};events=[]
   c.update=lambda job,**kw:events.append((job,kw))
   with patch.object(u,'check_resources',side_effect=ResourceHold('test disk')):
    with self.assertRaises(ResourceHold):c.resource_preflight()
   self.assertTrue((c.run/'STOP').exists());self.assertEqual(events[0][1]['status'],'RESOURCE_HOLD')
 def test_two_automatic_motion_corrections(self):
  with tempfile.TemporaryDirectory() as folder:
   c=u.Controller.__new__(u.Controller);c.out=Path(folder);c.state={'jobs':{},'policy':resolve_policy({})}
   c.update=lambda *a,**kw:None;c.queue_spec=lambda s,j:s
   spec={'character':'test','id':'move','revision':'r001','motion_notes':'base','generation':{'seed':1}}
   calls=[];root=c.out/'test'/'move'
   def generate(s,j):
    calls.append(s);p=root/('r%03d'%len(calls));p.mkdir(parents=True);(p/'generation-manifest.json').write_text('{}');return p
   c.generate=generate;c.semantic=lambda *a:({'checks':[{'status':'FAIL','corrective_generation_instructions':'fix'}]},'report')
   final=[];c.finalize_motion=lambda *a:final.append(a)
   c.animation('test_move',spec)
   self.assertEqual(len(calls),3);self.assertEqual(len(final),1);self.assertEqual(final[0][2].name,'r003')

import sys,unittest,datetime as dt,tempfile,json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import validation_circuit as c,tera_budget as b,tera_health_probe as h
from production_controller import ProductionController
import production_controller as pc
import vision_validator as vv
M={'retry_policy':{'validation_circuit_breaker':True,'deterministic_motion_preflight':True,'independent_tera_health_probe':True,'offline_animation_backlog_limit':3,'tera_request_budget':{'enabled':True,'per_hour':8,'per_revision':2}}}
class Tests(unittest.TestCase):
 def test_independent_health_only_without_eligible_backlog_and_budget(self):
  with tempfile.TemporaryDirectory() as d:
   t=c.utcnow()-dt.timedelta(hours=1);s=c.failure(d,'usage limit',t);a=b.snapshot(d,M)
   self.assertIsNotNone(c.health_plan(M,s,0,a));self.assertIsNone(c.health_plan(M,s,1,a));self.assertIsNone(c.health_plan(M,s,0,{**a,'remaining':0}));self.assertEqual(c.offline_render_slots(M,s,0,a),0)
 def test_bounded_staging_and_restart(self):
  with tempfile.TemporaryDirectory() as d:
   s=c.failure(d,'usage limit');a=b.snapshot(d,M);self.assertEqual(c.offline_render_slots(M,s,0,a),3);self.assertEqual(c.offline_render_slots(M,s,2,a),1)
   for i in range(3):c.reserve_offline(d,M,0,a)
   self.assertEqual(c.offline_render_slots(M,c.read(d),0,a),0)
   with self.assertRaises(ValueError):c.reserve_offline(d,M,0,a)
   s=c.failure(d,'connection reset');self.assertEqual(c.offline_render_slots(M,s,2,a),1);self.assertEqual(c.offline_render_slots(M,s,0,{**a,'remaining':0}),0)
 def test_eligible_only_new_animation_not_saved_or_pose(self):
  row={'group':'Queued'};job={'id':'test'};plan={'engine':'ltx'};v={'status':'SEMANTIC_FAIL'}
  self.assertTrue(c.offline_render_eligible(row,job,plan,v))
  for p in ({'engine':'flux'},{'engine':'cpu'},{**plan,'review_only':True},{**plan,'validation_probe':True},{**plan,'historical_recovery':True}):self.assertFalse(c.offline_render_eligible(row,job,p,v))
  self.assertFalse(c.offline_render_eligible(row,job,plan,{'status':'TERA_REVISION_BUDGET'}));self.assertFalse(c.offline_render_eligible(row,{**job,'deferred':True},plan,v));self.assertFalse(c.offline_render_eligible({'group':'Studio held'},job,plan,v))
 def test_staging_runs_local_qc_without_provider(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);(p/'generation-manifest.json').write_text('{}');ctrl=ProductionController.__new__(ProductionController);ctrl.manifest=M;ctrl._offline_stage=True
   with patch.object(ctrl,'motion_preflight') as qc,patch.object(ctrl,'validator_call') as call:
    with self.assertRaises(c.ProviderWait) as e:ctrl.semantic(p,'test')
    qc.assert_called_once_with(p,None);call.assert_not_called();self.assertEqual(e.exception.pending['revision'],str(p))
 def test_health_probe_counts_one_hourly_reservation_and_closes(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);s=c.failure(p,'usage limit',c.utcnow()-dt.timedelta(hours=1));ctrl=ProductionController.__new__(ProductionController);ctrl.run=p;ctrl.manifest=M;ctrl.state={'jobs':{}};a=b.snapshot(p,M);identity=c.health_plan(M,s,0,a)
   def evaluate(*args):vv.TERRA_RESERVATION.get()();return {'ok':True},'mock trace'
   with patch.object(vv.CodexCLIProvider,'available',return_value=(True,'ok')),patch.object(vv.CodexCLIProvider,'evaluate',side_effect=evaluate):r=h.execute(ctrl,identity,p/'out',vv)
   self.assertEqual(r['status'],'completed');self.assertEqual(c.read(p)['mode'],'closed');self.assertEqual(b.snapshot(p,M)['used_last_hour'],1);self.assertEqual(ctrl.state['jobs'],{})
 def test_failed_health_probe_retains_cooldown(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);s=c.failure(p,'usage limit',c.utcnow()-dt.timedelta(hours=1));ctrl=ProductionController.__new__(ProductionController);ctrl.run=p;ctrl.manifest=M;ctrl.state={'jobs':{}}
   def evaluate(*args):vv.TERRA_RESERVATION.get()();raise vv.ValidationError('Codex provider timed out')
   with patch.object(vv.CodexCLIProvider,'available',return_value=(True,'ok')),patch.object(vv.CodexCLIProvider,'evaluate',side_effect=evaluate):r=h.execute(ctrl,c.health_plan(M,s,0,b.snapshot(p,M)),p/'out',vv)
   self.assertEqual(r['status'],'blocked');self.assertFalse(c.due(c.read(p)));self.assertEqual(b.snapshot(p,M)['used_last_hour'],1)
if __name__=='__main__':unittest.main()

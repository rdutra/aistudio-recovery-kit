import datetime as dt,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import validation_circuit as c
from production_controller import ProductionController

class CircuitTests(unittest.TestCase):
 def test_two_transport_errors_open_and_success_closes(self):
  with tempfile.TemporaryDirectory() as d:
   t=dt.datetime(2026,12,12,tzinfo=dt.timezone.utc)
   self.assertEqual(c.failure(d,'Codex CLI failed (1)',t)['mode'],'closed');s=c.failure(d,'Codex provider timed out',t);self.assertEqual(s['mode'],'open');self.assertFalse(c.due(s,t));self.assertTrue(c.due(s,t+dt.timedelta(minutes=15)))
   with self.assertRaises(c.ProviderWait):c.call(d,lambda: self.fail('Provider should not be called')) if not c.due(s) else self._blocked(d,s)
   c.success(d);self.assertEqual(c.read(d)['mode'],'closed');self.assertEqual(c.read(d)['epoch'],s['epoch'])
 def _blocked(self,d,s):
  with patch.object(c,'utcnow',return_value=dt.datetime.fromisoformat(s['opened_at'])):c.call(d,lambda:self.fail('Provider should not be called'))
 def test_quota_opens_immediately_and_probe_fail_extends(self):
  with tempfile.TemporaryDirectory() as d:
   t=dt.datetime(2026,12,12,tzinfo=dt.timezone.utc);s=c.failure(d,'usage limit reached',t);self.assertEqual(s['mode'],'open');s2=c.failure(d,'Codex CLI failed',t+dt.timedelta(minutes=15));self.assertEqual(s2['epoch'],s['epoch']);self.assertEqual(s2['probe_seq'],s['probe_seq']+1);self.assertFalse(c.due(s2,t+dt.timedelta(minutes=15)))
 def test_nonprovider_failure_not_counted(self):
  with tempfile.TemporaryDirectory() as d:
   def bad():raise ValueError('bad local path')
   with self.assertRaises(ValueError):c.call(d,bad)
   self.assertEqual(c.read(d)['failures'],0)
 def test_completed_render_backlog_and_probe_is_cpu(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);(p/'generation-manifest.json').write_text('{}');v={'status':'BLOCKED','revision':d,'reason':'Codex CLI failed (1)'};self.assertTrue(c.backlog(v));self.assertFalse(c.backlog({**v,'reason':'Artistic defect'}));self.assertFalse(c.backlog({**v,'automatic_retry_cancelled':True}));plan=c.probe_plan({'id':'turn'},v,{}, {},'owner');self.assertEqual(plan['engine'],'cpu');self.assertTrue(plan['review_only']);self.assertTrue(plan['validation_probe'])
 def test_resume_saved_animation_no_render_and_preserve_pending_family(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);(p/'source').mkdir();(p/'source/animation-spec.json').write_text(json.dumps({'character':'c','id':'turn'}));qa=p/'qa.json';qa.write_text('{"checks":[{"status":"PASS"}]}');(p/'generation-manifest.json').write_text(json.dumps({'qa_report':str(qa)}));v={'revision':d,'validation_pending':{'enhanced':True,'family':str(p/'family')}};ctrl=ProductionController.__new__(ProductionController)
   with patch.object(ctrl,'update'),patch.object(ctrl,'generate') as gen,patch.object(ctrl,'semantic',return_value=({'checks':[]},'report')) as sem,patch.object(ctrl,'finalize_motion') as fin,patch('production_controller.motion_finalizer.verify',return_value={'temporal_trim':True}):
    ctrl.retry_animation('turn',v,{'validation_probe':True},{});gen.assert_not_called();self.assertTrue(sem.call_args.kwargs['enhanced']);self.assertTrue(fin.call_args.kwargs['trim_holds'])
 def test_provider_wait_records_backlog_not_art_failure(self):
  ctrl=ProductionController.__new__(ProductionController);ctrl._studio_single=True
  def fail():raise c.ProviderWait('provider unavailable',{'revision':'r006'})
  with patch.object(ctrl,'is_deferred',return_value=False),patch.object(ctrl,'stop_requested',return_value=False),patch.object(ctrl,'update') as update:
   ctrl.safe('turn',fail);self.assertEqual(update.call_args.kwargs['status'],'BLOCKED');self.assertEqual(update.call_args.kwargs['validation_pending']['revision'],'r006')

import json,sys,tempfile,unittest,hashlib
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import tera_budget as b,validation_circuit as c
from production_controller import ProductionController
import vision_validator as vv
M={'retry_policy':{'tera_request_budget':{'enabled':True,'per_hour':8,'per_revision':2},'validation_circuit_breaker':True}}
class BudgetTests(unittest.TestCase):
 def test_rolling_hour_and_revision_cap(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);t=100000
   for i in range(8):b.reserve(p,M,p/f'r{i}',now=t+i)
   s=b.snapshot(p,M,t+8);self.assertEqual(s['remaining'],0);self.assertNotEqual(s['epoch'],'initial')
   with self.assertRaises(b.BudgetWait) as e:b.reserve(p,M,p/'new',now=t+8)
   self.assertEqual(e.exception.kind,'hourly');self.assertEqual(b.snapshot(p,M,t+3601)['remaining'],2)
   b.reserve(p,M,p/'r0',now=t+3601)
   with self.assertRaises(b.BudgetWait) as e:b.reserve(p,M,p/'r0',now=t+7201)
   self.assertEqual(e.exception.kind,'revision');self.assertEqual(len(b.read(p)['requests']),9)
 def test_wait_is_not_provider_failure_and_preserves_pending(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);pending={'revision':str(p/'r1'),'enhanced':True,'family':'abc'}
   for i in range(2):b.reserve(p,M,p/'r1')
   with self.assertRaises(b.BudgetWait) as e:c.call(p,lambda:b.reserve(p,M,p/'r1',pending),pending=pending)
   self.assertEqual(e.exception.pending,pending);self.assertEqual(c.read(p)['failures'],0)
 def test_exact_cache_fingerprint_and_changed_data(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);rev=p/'r001';rev.mkdir();v=rev/'video.mp4';v.write_bytes(b'video');ref=p/'ref.png';ref.write_bytes(b'ref');rq={'asset_id':'old','task_type':'video','specification':{'action':'idle'},'references':[{'path':str(ref),'role':'reference','label':'ref'}],'assets':[{'path':str(v),'role':'video','label':'source'}]};review=p/'review';old=review/'first';(old/'terra').mkdir(parents=True);(old/'request.json').write_text(json.dumps(rq));rp=old/'terra/visual-validation-report.json';rp.write_text(json.dumps({'provider':{'model':'gpt-6.1-terra'},'checks':[{'status':'PASS'}],'inputs':{'files':[{'path':str(x),'role':role,'sha256':hashlib.sha256(x.read_bytes()).hexdigest()} for x,role in [(ref,'reference'),(v,'video')]]}}));new={**rq,'asset_id':'new'};self.assertEqual(b.cached_report(review,new,p/'request.json',rev)[1],str(rp));self.assertIsNone(b.cached_report(review,{**new,'specification':{'action':'walk'}},p/'request.json',rev));ref.write_bytes(b'changed');self.assertIsNone(b.cached_report(review,new,p/'request.json',rev))
 def test_provider_boundary_counts_before_subprocess(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);ctrl=ProductionController.__new__(ProductionController);ctrl.manifest=M;ctrl.run=p;ctrl.state={'jobs':{}};pending={'revision':str(p/'r1')}
   def fake_call():vv.TERRA_RESERVATION.get()();raise vv.ValidationError('Codex CLI failed (1)')
   with self.assertRaises(c.ProviderWait):ctrl.validator_call(fake_call,pending=pending)
   self.assertEqual(b.snapshot(p,M)['revision_counts'][str((p/'r1').resolve())],1);self.assertIsNone(vv.TERRA_RESERVATION.get())
   with self.assertRaises(c.ProviderWait):ctrl.validator_call(fake_call,pending=pending)
   self.assertEqual(b.snapshot(p,M)['revision_counts'][str((p/'r1').resolve())],2)
 def test_budget_wait_preserves_revision_and_does_not_regenerate(self):
  c0=ProductionController.__new__(ProductionController);c0._studio_single=True
  for kind,status in [('hourly','VALIDATION_BACKLOG'),('revision','TERA_REVISION_BUDGET')]:
   def fail():raise b.BudgetWait('limit',kind,pending={'revision':'r1','enhanced':True})
   with patch.object(c0,'is_deferred',return_value=False),patch.object(c0,'stop_requested',return_value=False),patch.object(c0,'update') as update:
    c0.safe('j',fail);self.assertEqual(update.call_args.kwargs['status'],status);self.assertEqual(update.call_args.kwargs['validation_pending']['revision'],'r1')
if __name__=='__main__':unittest.main()

"""Minimal, budgeted Codex service probe. Never judges or mutates animation art."""
import json
from pathlib import Path
import validation_circuit as circuit
import tera_budget as budget

def execute(controller,identity,output,validator):
 run=controller.run;m=controller.manifest;s=circuit.read(run)
 if circuit.health_plan(m,s,0,budget.snapshot(run,m))!=identity:raise ValueError('Health probe is no longer due')
 path=Path(output);path.mkdir(parents=True,exist_ok=True)
 schema=path/'health-schema.json';schema.write_text(json.dumps({'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok'],'additionalProperties':False}))
 # Each service-check round has its own audited identity. Never charge an
 # exhausted animation revision or change its request counter.
 service_id=run/'tera-health'/f"{s['epoch']}-{s.get('probe_seq',0)}"
 provider=validator.CodexCLIProvider();model='gpt-6.1-terra'
 def check():
  available,reason=provider.available(model)
  if not available:raise validator.ValidationError('Tera provider unavailable: '+reason)
  raw,trace=provider.evaluate('Return only the JSON object {"ok":true}. This is a connectivity check. Do not call tools or inspect any files.',[],schema,90,model)
  (path/'provider-trace.txt').write_text(trace)
  if raw!={'ok':True}:raise validator.ValidationError('Codex did not return schema-conforming health response')
  return raw
 try:
  controller.validator_call(check,pending={'revision':str(service_id),'service_health_probe':True})
 except (circuit.ProviderWait,budget.BudgetWait) as e:
  result={'status':'blocked','message':str(e)[:650]}
 else:result={'status':'completed','message':'Tera connectivity verified; circuit closed. No animation approved by this check.'}
 (path/'health-result.json').write_text(json.dumps(result,indent=2)+'\n');return result

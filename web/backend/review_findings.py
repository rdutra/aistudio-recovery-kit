"""Read-only summaries of immutable semantic reports; no approval side effects."""
from __future__ import annotations
from collections import defaultdict
from datetime import datetime, timezone
import json,re
from pathlib import Path


def normalized_asset(value):
    match=re.fullmatch(r'([^-]+)-(.+)-r(\d+)',str(value))
    if not match:return None
    motion=re.sub(r'(?:_h3|_ltx|_r\d+)+$','',match[2])
    return match[1]+'_'+motion,'r'+match[3]


def summarize(report,path,policy=None):
    norm=normalized_asset(report.get('asset_id'))
    warnings={x.get('name') for x in (policy or {}).get('cosmetic_warnings',[])}
    repair={x.get('name') for x in (policy or {}).get('repairable',[])}
    playback={x.get('name') for x in (policy or {}).get('playback_warnings',[])}
    findings=[]
    for c in report.get('checks',[]):
        if not isinstance(c,dict) or c.get('status') not in ('FAIL','WARN','REVIEW_REQUIRED'):continue
        name=str(c.get('name','Unknown check'))
        findings.append({'name':name,'status':c['status'],'severity':str(c.get('severity','')),'disposition':'Owner playback review' if name in playback else 'Cosmetic warning' if name in warnings else 'Repair required' if name in repair else c['status'],'issues':[str(x)[:1200] for x in c.get('detected_issues',[])[:8]],'evidence':[str(x)[:1200] for x in c.get('evidence',[])[:6]],'recommended_action':str(c.get('recommended_action',''))[:1500]})
    return {'asset_id':str(report.get('asset_id','')),'revision':norm[1] if norm else '', 'reviewed_at':datetime.fromtimestamp(path.stat().st_mtime,timezone.utc).isoformat(),'outcome':str(report.get('outcome','')),'summary':str(report.get('summary',''))[:2000],'findings':findings,'stage':'Revalidation' if '_evidence_' in path.parent.parent.name else 'Generation review','key':path.parent.parent.name}


def index(reviews,job_ids,state_jobs):
    """Resolve actual report asset IDs; exact normalized match only, never prefix guessing."""
    ids=set(job_ids);current={}
    for jid,v in state_jobs.items():
        if v.get('report'):
            current[Path(v['report']).resolve()]=jid
    groups=defaultdict(list)
    for path in Path(reviews).glob('*/terra/visual-validation-report.json'):
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(Path(reviews).resolve()) or path.stat().st_size>2*1024*1024:continue
            report=json.loads(path.read_text());norm=normalized_asset(report.get('asset_id'));jid=current.get(path.resolve()) or (norm[0] if norm else None)
            if jid not in ids:continue
            groups[jid].append((path,report))
        except (OSError,ValueError,TypeError):continue
    for entries in groups.values():entries.sort(key=lambda x:x[0].stat().st_mtime,reverse=True)
    return groups


def count_rejections(entries):
    return sum(any(c.get('status')=='FAIL' for c in r.get('checks',[]) if isinstance(c,dict)) for _,r in entries)

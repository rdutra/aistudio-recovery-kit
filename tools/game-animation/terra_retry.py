"""Autonomous candidate-only correction policy for unified production.

Each dispatch performs at most one new render. Persisted attempts are never
rewound; every fifth unsuccessful correction yields a cooldown before the
next wave. Owner feedback remains guidance, not an intermediate gate.
"""
import copy, datetime as dt, json, hashlib
from pathlib import Path
import semantic_quality_policy as sq
import chatgpt_pose
import failure_strategy as fs
# Keep lightweight catalog imports free of image-processing dependencies.
import re

VERSION = 'terra-auto-v1'
FAILURES = {'LOCAL_MOTION_FAIL','SEMANTIC_FAIL','TECHNICAL_FAIL','BLOCKED','REVIEW_REQUIRED',
            'LOOP_REVIEW_REQUIRED','CANDIDATE_REVIEW_REQUIRED','POSE_REVIEW_REQUIRED',
            'OWNER_REJECTED_HOLD','RESOURCE_WAIT','POSE_FALLBACK_HOLD','OWNER_APPROVED_NEEDS_LOOP','OWNER_APPROVED_GAIT_PARTIAL'}
COMPLEX = {'walking','running','turning','standing_up','sitting_down','transition','composite','object_interaction'}
STRATEGIES = (
    'Prioritize the observed failure. Make motion explicit and keep all unaffected regions stable.',
    'Use precise start, middle and finish movement instructions. Eliminate competing gestures and camera motion.',
    'Break down the action into natural joint movements, grounded contacts and a controlled return or endpoint.',
    'Simplify amplitude and timing without removing the required action. Preserve silhouette, clothing and anatomy.',
    'Use the smallest physically plausible motion that clearly performs the specified action; preserve exact reference boundaries.',
)

def load(path):
    try: return json.loads(Path(path).read_text())
    except (OSError,ValueError,TypeError): return {}

def settings(manifest,job):
    p=manifest.get('retry_policy',{})
    return max(1,min(20,int(job.get('automatic_corrections_per_asset',p.get('automatic_corrections_per_asset',5))))),max(60,int(p.get('cooldown_seconds',900)))

def engine(spec,attempt=0,ltx_failures=0):
    start=spec.get('starting_image');end=spec.get('end_image')
    if end and Path(start or '').resolve()!=Path(end).resolve():return 'h3'
    if spec.get('action') in COMPLEX and end and ltx_failures>=2 and attempt%3==2:return 'h3'
    return 'ltx'

def feedback(report):
    notes=[]
    for check in report.get('checks',[]):
        if check.get('status') not in ('FAIL','REVIEW_REQUIRED','WARN'):continue
        instruction=check.get('corrective_generation_instructions') or ''
        evidence=check.get('evidence',[])
        if isinstance(evidence,str):evidence=[evidence]
        text=' '.join([str(check.get('name','Visual check'))+':',instruction,*map(str,evidence)])
        if text.strip() not in notes:notes.append(text.strip())
    return notes

def base_motion(notes):
    # Remove older generated corrections, not original creative direction.
    markers=('\nTerra identified concrete visual defects.', '\nOwner playback correction (mandatory):', '\nAdditional QA corrections:', '\nOwner final-playback feedback (mandatory):', '\n[Tera automatic correction]')
    for marker in markers:notes=notes.split(marker,1)[0]
    return notes.strip()

def compact_feedback(report,limit=850):
    # Tera's consolidated generation instruction is preferred to raw observations.
    summary=(report.get('corrective_prompt') or '').strip()
    if summary and len(summary)<=limit:return summary
    checks=report.get('checks',[])
    priorities={'intended_action_and_motion':0,'view_direction':1,'pose_phase_and_transition_compatibility':2,'missing_or_deformed_limbs':3,'character_and_prop_continuity':4,'unwanted_camera_movement_or_morphing':5}
    failures=[c for c in checks if c.get('status')=='FAIL']
    selected=failures or [c for c in checks if c.get('status')=='REVIEW_REQUIRED' and c.get('corrective_generation_instructions')]
    selected.sort(key=lambda c:priorities.get(c.get('name'),6))
    notes=[]
    for c in selected:
        note=(c.get('corrective_generation_instructions') or '').strip()
        if not note:
            evidence=c.get('evidence') or []
            note=(evidence if isinstance(evidence,str) else ' '.join(map(str,evidence))).strip()
            if note:note='Correct: '+note
        if not note or note in notes:continue
        if len(note)>280:note=note[:277].rsplit(' ',1)[0]+'…'
        if len(' '.join(notes+[note]))<=limit:notes.append(note)
        if len(notes)>=4:break
    return ' '.join(notes)

def corrected(spec,report,owner_note,attempt,strategy=None):
    result=copy.deepcopy(spec)
    base=base_motion(result.get('motion_notes',''))
    note=('\nOwner final-playback feedback (mandatory): '+owner_note.strip()) if owner_note else ''
    advice=compact_feedback(report)
    result['motion_notes']=base+note+'\n[Tera automatic correction] '+STRATEGIES[(attempt-1)%len(STRATEGIES)]+(' '+advice if advice else '')
    if strategy and strategy.startswith('repeat:'):
        result['motion_notes']=base+note+'\n[Tera automatic correction] '+fs.instruction(strategy)+(' '+advice if advice else '')
    if strategy in ('anchored_idle_h3','positive_idle_ltx') and result.get('action')=='idle':
        result['motion_notes']=base+note+'\n[Tera automatic correction] Quiet held pose: planted feet and unchanged facing. Only tiny natural upper-chest breathing and, if visible, an occasional blink. Hold the supplied silhouette and composition throughout. The movement can be almost imperceptible; preserve exact neutral handoff.'
    result['generation']['seed']=(int(result['generation'].get('seed',62100))+1009+attempt*17)%2147483647
    return result

REPAIRABLE={'pose_phase_and_transition_compatibility','animation_state_handoff','loop_playback_and_seam'}

def evidence_route(v, record, review_id, severity_aware=False, playback_review=False):
    if v.get('status') not in ('SEMANTIC_FAIL','REVIEW_REQUIRED','LOOP_REVIEW_REQUIRED','CANDIDATE_REVIEW_REQUIRED'):return None
    rev=Path(v.get('revision') or '')
    if not (rev/'generation-manifest.json').is_file():return None
    report=load(v.get('report'));checks=report.get('checks',[])
    if not checks:return None
    failures={c.get('name') for c in checks if c.get('status')=='FAIL'}
    trim=False;admit=False
    if severity_aware:
        req=load(Path(v.get('report') or '/nonexistent').parent.parent/'request.json').get('specification',{})
        prior_trim=bool(req.get('temporal_trim'))
        admit=bool(playback_review and sq.playback_assessment(report) and req.get('verified_repair') and req.get('temporal_evidence',{}).get('all_exported_frames'))
        assessment=sq.classify(report)
        trim=(prior_trim or sq.pacing_only(report)) and load(rev/'source/animation-spec.json').get('loop_behavior')=='one_shot'
        if assessment['blockers'] and not trim:return None
        failures={x['name'] for x in assessment['repairable']}
    elif failures-REPAIRABLE:return None
    g=load(rev/'generation-manifest.json');q=load(g.get('qa_report'))
    if not q.get('checks') or any(c.get('status')=='FAIL' for c in q['checks']):return None
    key=hashlib.sha256(json.dumps([str(rev.resolve()),review_id]+([sq.VERSION] if severity_aware else [])+(['endpoint-hold-trim-v1'] if trim else [])+([sq.PLAYBACK_POLICY_VERSION, str(v.get('report'))] if admit else []),sort_keys=True).encode()).hexdigest()
    if key in record.get('evidence_attempts',[]):return None
    return {'key':key,'repair_first':True,'explicit_endpoint_failure':bool(failures),'trim_holds':trim,'admit_reviewed_playback':admit}

def plan(job,v,state,manifest,review=None,processed=None,now=None):
    if not manifest.get('retry_policy',{}).get('autonomous_terra'):return None
    if job.get('deferred') or job.get('pose_art_hold') or job.get('manual_pose_pair') or job.get('kind') in ('ambient','native_mirror','existing_family','character_design'):return None
    if v.get('status') not in FAILURES or v.get('automatic_retry_cancelled'):return None
    incomplete=v.get('status') in ('OWNER_APPROVED_NEEDS_LOOP','OWNER_APPROVED_GAIT_PARTIAL')
    if review and review.get('decision')=='VISUAL_APPROVED' and not incomplete and not state.get('terra_auto_retries',{}).get(job['id']):return None
    if review and not processed:return None # initial owner decision handled by normal dispatch
    if v.get('owner_visual_approval') and not incomplete:return None
    pose=job['id'].endswith('_pose')
    spec=load(v.get('spec'))
    if not pose and not spec:return None
    record=state.get('terra_auto_retries',{}).get(job['id'],{})
    count=int(record.get('count',0)); limit,delay=settings(manifest,job)
    # New owner feedback starts a fresh wave without erasing history.
    review_id=hashlib.sha256(json.dumps(review or {},sort_keys=True).encode()).hexdigest()
    if record.get('review_id')!=review_id: count=0
    now=now or dt.datetime.now(dt.timezone.utc)
    if v.get('resource_retry_at') and v.get('status')=='RESOURCE_WAIT':
        try:
            if now<dt.datetime.fromisoformat(v['resource_retry_at']):return None
        except ValueError:pass
    if count and record.get('next_at'):
        try:
            if now<dt.datetime.fromisoformat(record['next_at']):return None
        except ValueError:pass
    # Retry review on the exact complete revision rather than paying for a render.
    rev=Path(v.get('revision') or '')
    review_only=not pose and v.get('status')=='BLOCKED' and not v.get('report') and (rev/'generation-manifest.json').is_file()
    ltx_failures=int(record.get('ltx_failures',0))
    if record.get('review_id')!=review_id:ltx_failures=0
    if not ltx_failures and spec.get('generation',{}).get('engine')=='ltx' and v.get('status') in ('LOCAL_MOTION_FAIL','SEMANTIC_FAIL','REVIEW_REQUIRED'):ltx_failures=1
    rejected_source=False
    if review and review.get('decision')=='VISUAL_REJECTED' and review.get('artifact') and v.get('revision'):
        a=Path(review['artifact']).resolve();r=Path(v['revision']).resolve()
        rejected_source=a==r or a.is_relative_to(r)
    evidence=None if pose or review_only or rejected_source else evidence_route(v,record,review_id,sq.policy_enabled(manifest),manifest.get("retry_policy",{}).get("playback_uncertainty_owner_review") is True)
    route=chatgpt_pose.route(manifest,v,record) if pose else None
    if route=='hold':return None
    eng='chatgpt_image' if route=='chatgpt_image' else 'flux' if pose else 'cpu' if review_only or evidence else engine(spec,count,ltx_failures)
    return {'count':count+1,'review_id':review_id,'engine':eng,'review_only':review_only,'evidence':evidence,'pose':pose,'limit':limit,'delay':delay,'ltx_failures':ltx_failures,
            'key':[VERSION,job['id'],review_id,count+1,str(v.get('revision','')),eng]+(['temporal-evidence-v1',evidence['key']] if evidence else [])}

def begin(state,job,p):
    now=dt.datetime.now(dt.timezone.utc)
    previous=state.get('terra_auto_retries',{}).get(job,{})
    record={'pose_generation_failures':previous.get('pose_generation_failures',0),'chatgpt_pose_attempts':previous.get('chatgpt_pose_attempts',0),'pose_visual_failures':previous.get('pose_visual_failures',0),'failure_signature':p.get('failure_signature') or previous.get('failure_signature',[]),'failure_revisions':p.get('failure_revisions') or previous.get('failure_revisions',[]),'historical_attempts':list(previous.get('historical_attempts',[])),'last_strategy':p.get('strategy') or previous.get('last_strategy'),'evidence_attempts':list(previous.get('evidence_attempts',[])),'resource_waits':previous.get('resource_waits',0),'count':p['count'],'review_id':p['review_id'],'ltx_failures':p['ltx_failures']+int(p['engine']=='ltx'),
            'last_engine':p['engine'],'started':now.isoformat(),
            'next_at':(now+dt.timedelta(seconds=p['delay'] if p['count']%p['limit']==0 else 30)).isoformat()}
    if p.get('evidence'):record['evidence_attempts'].append(p['evidence']['key'])
    if p.get('historical_recovery'):record['historical_attempts'].append(p['historical_recovery']['key'])
    state.setdefault('terra_auto_retries',{})[job]=record
    return record

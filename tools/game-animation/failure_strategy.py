"""Conservative per-revision defect signatures and materially different routes."""
import re,json,hashlib
from pathlib import Path
import recovery_first as rf,semantic_quality_policy as sq
VERSION='failure-strategy-v2'
RULES={
 'planted_contact':r'planted_contact_change|standing_height_collapse|squat|crouch|knee bend|stepp|foot (?:lift|movement|position)|feet (?:lift|mov)|leg flex|stationary_position_drift|leg shape',
 'orientation':r'view_direction|wrong view|wrong orientation|rotat|turns? (?:toward|away|to face)|sideways',
 'anatomy':r'missing_or_deformed_limbs|extra (?:limb|arm|hand|leg)|deform|morph|distort|disconnected|body compression',
 'identity':r'character_identity|facial_structure|identity drift|wrong (?:face|hair|clothing|costume)|clothing_and_distinguishing_graphics',
 'prop':r'unexpected_props|wrong prop|phone|cup|saucer|bag|grip|prop ownership',
 'gait':r'walking|gait|stride|skating|sliding|crossing|alternating (?:steps|contact)',
 'pacing':r'hold[s]? (?:too long|excessive)|static hold|pacing|motionless|insufficient motion',
 'endpoint':r'pose_phase_and_transition_compatibility|animation_state_handoff|loop_playback_and_seam|endpoint|return to neutral',
 'camera':r'camera movement|camera zoom|unwanted_camera|scale drift|refram',
 'motion':r'intended_action_and_motion|starting_pose_and_action_compatibility',
}
ADVICE={
 'planted_contact':'Keep the canonical lower-body silhouette and exact shoe contacts stable. For a stationary idle, animate only the explicitly requested subtle motion; no visible knee or hip displacement.',
 'orientation':'Maintain the exact specified view at each endpoint and throughout any fixed-view action. For an actual turn, rotate only along the intended start-to-end path, without an additional front-facing detour.',
 'anatomy':'Use restrained, anatomically coherent joint movement. Keep limb count, limb lengths, head proportions and clothing silhouettes consistent in every phase.',
 'identity':'Treat the supplied reference identity, hairstyle, clothing and palette as fixed throughout. Reduce secondary movement that changes the silhouette.',
 'prop':'Preserve exactly the specified prop ownership, hand grip and occlusion. Keep all unaffected hands and objects stable; add no other objects.',
 'gait':'Use clearly alternating left/right weight-bearing contacts and passing poses, followed by the specified neutral handoff. Preserve the requested direction and fixed camera.',
 'pacing':'Use a brief anticipation, the intended movement, then a brief settle. Spend the middle of the shot on the actual action, not stationary holds.',
 'endpoint':'Make the required start and end poses explicit and transition continuously between them. Preserve the exact reference silhouette at both boundaries.',
 'camera':'Keep the orthographic framing, scale and ground anchor unchanged; animate only the character.',
 'motion':'Use a single coherent action with a clear start, middle and finish. Remove competing gestures without removing required movement.',
}
def tags(report):
 out=set();assessment=sq.classify(report)
 blockers={c['name'] for c in assessment['blockers']}|{c['name'] for c in assessment['repairable']}
 for c in report.get('checks',[]):
  n=c.get('name','');
  if c.get('status')!='FAIL' or n not in blockers:continue
  issues=' '.join(map(str,c.get('detected_issues',[])))+' '+str(c.get('detail',''));text=(n+' '+issues).lower();matches={k for k,p in RULES.items() if re.search(p,text)}
  if len(matches)>1:matches.discard('motion')
  out.update(matches or {'motion'} if n=='intended_action_and_motion' else matches)
 return out

def local_index(run):
 result={}
 for p in Path(run).glob('motion-preflight/*.json'):
  r=rf.load(p);rev=r.get('revision')
  if rev and r.get('outcome')=='FAIL':result.setdefault(str(Path(rev).resolve()),set()).update(tags(r))
 return result

def history(rev,idx,local):
 rows=[]
 for x in sorted(Path(rev).parent.glob('r[0-9]*'),key=lambda x:int(x.name[1:]) if x.name[1:].isdigit() else -1,reverse=True):
  if not x.name[1:].isdigit() or int(x.name[1:])>int(Path(rev).name[1:]):continue
  g=rf.load(x/'generation-manifest.json')
  if not g:continue
  hit=idx.get(g.get('video_sha256'));t=set(local.get(str(x.resolve()),set()))
  if hit:t.update(tags(hit[1]))
  # Missing/uncertain evidence breaks a consecutive failure streak.
  rows.append({'revision':str(x),'engine':g.get('generation_engine') or rf.load(x/'source/animation-spec.json').get('generation',{}).get('engine'),'tags':sorted(t)})
  if len(rows)>=2:break
 return rows

def choose(spec,rows,record):
 if len(rows)<2 or rows[0]['revision']==rows[1]['revision']:return None
 common=set(rows[0]['tags'])&set(rows[1]['tags'])
 if not common:return None
 order=['planted_contact','orientation','anatomy','identity','prop','gait','pacing','endpoint','camera','motion'];tag=next(k for k in order if k in common);start=spec.get('starting_image');end=spec.get('end_image');distinct=bool(end and Path(start or '').resolve()!=Path(end).resolve());prev=rows[0]['engine'];action=spec.get('action')
 if distinct:engine='h3';variant='endpoint_phase' if record.get('last_strategy')!='repeat:'+tag+':endpoint_phase' else 'endpoint_restraint'
 elif end:engine='h3' if prev=='ltx' else 'ltx';variant='anchored' if engine=='h3' else 'positive'
 else:engine='ltx';variant='positive' if record.get('last_strategy')!='repeat:'+tag+':positive' else 'phase'
 # A moving gait/turn must not inherit stationary-idle wording.
 if tag=='planted_contact' and action!='idle':tag='gait' if action in ('walking','running') else 'motion'
 return {'engine':engine,'strategy':'repeat:'+tag+':'+variant,'failure_signature':sorted(common),'failure_revisions':[r['revision'] for r in rows]}

def instruction(strategy):
 _,tag,variant=strategy.split(':',2);lead={'anchored':'Use explicit canonical endpoint conditioning.','positive':'Use a concise positive action description.','phase':'Separate the required movement into anticipation, action and settling.','endpoint_phase':'Plan the complete transition through a single physically coherent intermediate phase.','endpoint_restraint':'Keep both conditioned endpoints; minimize competing motion and emphasize the exact intended transition.'}[variant]
 return lead+' '+ADVICE[tag]

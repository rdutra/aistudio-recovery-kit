"""Severity-aware admission to final owner review, never automatic approval.

Original model findings remain immutable. Only a narrowly evidenced cosmetic
finding can be downgraded. Unknown findings fail closed. Endpoint findings are
resolved only by verified complete playback, not by a model confidence score.
"""
import re
VERSION='semantic-severity-v1'
REPAIRABLE={'pose_phase_and_transition_compatibility','animation_state_handoff','loop_playback_and_seam'}
CRITICAL={'character_identity','view_direction','intended_action_and_motion','missing_or_deformed_limbs','character_and_prop_continuity','illustrated_style_fidelity'}
COSMETIC={'clothing_and_distinguishing_graphics','character_specific_color_placement','palette_and_shading_consistency','pixel_art_and_style_consistency','illustrated_style_fidelity'}
# Generic defect vocabulary, not character IDs, costumes or project names.
LOCAL=re.compile(r'\b(strap|shoe|shoes|footwear|boot|boots|cuff|cuffs|button|buttons|badge|trim|seam|stitching|buckle|speckl\w*|mottl\w*|flecks?|minor texture|slight shading)\b',re.I)
APPEARANCE=re.compile(r'\b(colou?r\w*|shad\w*|texture|speckl\w*|mottl\w*|flecks?|appearance|placement|render\w*|visible|visibility)\b',re.I)
STRUCTURAL=re.compile(r'\b(extra|duplicate|duplicated|deform\w*|disconnected|missing limb|missing hand|missing foot|missing feet|missing leg|missing arm|anatom\w*|orient\w*|identity|silhouette|clipp\w*|scale|camera|skating|teleport\w*|morph\w*|wrong action|replaced|replacement|materially|major|pronounced|severe|substantial|unapproved|unexpected|exposed bag|visible bag|bag becomes visible)\b',re.I)


def local_cosmetic(check):
    if check.get('severity')=='BLOCKER':return False
    issues=check.get('detected_issues') or []
    if not isinstance(issues,list) or not issues:return False
    return all(isinstance(t,str) and LOCAL.search(t) and APPEARANCE.search(t) and not STRUCTURAL.search(t) for t in issues)


def classify(report):
    checks=report.get('checks',[]);cosmetics={c['name'] for c in checks if c.get('status') in ('FAIL','WARN') and c.get('name') in COSMETIC and local_cosmetic(c)}
    result={'version':VERSION,'blockers':[],'repairable':[],'cosmetic_warnings':[],'unresolved':[]}
    for c in checks:
        n=c.get('name','unknown');status=c.get('status');entry={'name':n,'original_status':status,'severity':c.get('severity'),'issues':c.get('detected_issues',[])}
        if status=='FAIL':
            if n in REPAIRABLE and c.get('severity')!='BLOCKER':result['repairable'].append(entry)
            elif n in cosmetics or (n=='character_and_prop_continuity' and cosmetics and local_cosmetic(c)):result['cosmetic_warnings'].append(entry)
            else:result['blockers'].append(entry)
        elif status=='WARN':
            if n in cosmetics:result['cosmetic_warnings'].append(entry)
            elif n in CRITICAL or c.get('severity') in ('HIGH','BLOCKER'):result['unresolved'].append(entry)
        elif status=='REVIEW_REQUIRED' and n in CRITICAL:result['unresolved'].append(entry)
    names={c.get('name') for c in checks}
    result['unresolved'].extend({'name':n,'original_status':'MISSING','issues':['Required check absent']} for n in sorted(CRITICAL-names))
    return result


def policy_enabled(manifest):return manifest.get('retry_policy',{}).get('severity_aware_qa') is True

def pacing_only(report):
    failed=[c for c in report.get('checks',[]) if c.get('status')=='FAIL']
    if len(failed)!=1 or failed[0].get('name')!='intended_action_and_motion' or failed[0].get('severity')=='BLOCKER':return False
    issues=failed[0].get('detected_issues') or []
    return bool(issues) and all(isinstance(i,str) and re.search(r'\b(?:static|stationary|idle|motionless|dead)\s+(?:holds?|frames?|time|pauses?)\b|\b(?:holds?|pauses?)\s+(?:are\s+)?(?:too long|excessive)\b',i,re.I) and not re.search(r'\b(?:wrong|missing|incorrect|deform\w*|insufficient|leg|foot|feet|anatom\w*|orientation|camera|identity|skating|morph\w*)\b',i,re.I) for i in issues)


PLAYBACK_POLICY_VERSION='playback-review-v1'
# Only subjective temporal qualities; observed anatomical or action problems
# and ambiguous/unidentified action must never become playback-only warnings.
_PLAYBACK_SUBJECT=re.compile(r'\b(timing|naturalness|weight transfer|pacing|smoothness|fluidity|rhythm|grounding|foot contact|gait timing|motion quality)\b',re.I)
_PLAYBACK_LIMIT=re.compile(r'\b(unresolved|unverified|not (?:be )?(?:established|verified|confirmed|assessed|judged|resolved)|cannot (?:be )?(?:establish(?:ed)?|verif(?:y|ied)|confirm(?:ed)?|assess(?:ed)?|judg(?:e|ed)|resolv(?:e|ed))|remain[s]? uncertain|requires? (?:continuous )?playback|need[s]? (?:continuous )?playback)\b',re.I)
_PLAYBACK_OBSERVED_DEFECT=re.compile(r'\b(incorrect|wrong|missing|extra|duplicate|deform\w*|disconnected|clipp\w*|morph\w*|unapproved|unexpected|excessive|insufficient|incompatible|unstable|distorted|absent|fails? to|does not perform|unclear action|uncertain anatomy|not visible|merged|skating|sliding|jumps?|jerk\w*|stiff\w*|foot position|foot orientation|feet position|cycle count|complete cycles|two complete)\b',re.I)

def playback_only(check):
    if check.get('name')!='intended_action_and_motion' or check.get('status')!='REVIEW_REQUIRED' or check.get('severity') not in ('INFO','LOW','MEDIUM'):return False
    issues=check.get('detected_issues') or []
    evidence=' '.join(map(str,check.get('evidence',[])))
    return bool(issues) and all(isinstance(i,str) and _PLAYBACK_SUBJECT.search(i) and _PLAYBACK_LIMIT.search(i) and not _PLAYBACK_OBSERVED_DEFECT.search(i) and not STRUCTURAL.search(i) for i in issues) and bool(re.search(r'\b(stills?|frames?|samples?)\b',evidence,re.I)) and bool(re.search(r'\b(playback|timing|naturalness|weight transfer|smoothness)\b',evidence,re.I)) and not _PLAYBACK_OBSERVED_DEFECT.search(evidence)

def playback_assessment(report,spec=None,action_specific=False):
    """Eligible only if remaining critical uncertainty is temporal, not visual."""
    a=classify(report)
    if a['blockers'] or a['repairable'] or not a['unresolved']:return None
    checks={c.get('name'):c for c in report.get('checks',[])}
    if not all(playback_only(checks.get(x['name'],{})) or (action_specific and idle_subtle_only(checks.get(x['name'],{}),spec)) for x in a['unresolved']):return None
    # Additional high-severity uncertainty on noncritical checks is still unsafe.
    if any(c.get('status')=='REVIEW_REQUIRED' and c.get('severity') in ('HIGH','BLOCKER') for c in checks.values()):return None
    a['playback_warnings']=a.pop('unresolved');a['unresolved']=[];a['playback_policy_version']=PLAYBACK_POLICY_VERSION
    return a


def idle_subtle_only(check,spec):
    # Lack of visible breathing/blinking is not evidence of a wrong action.
    if not spec or spec.get('action')!='idle' or spec.get('loop_behavior')!='loop':return False
    if check.get('name')!='intended_action_and_motion' or check.get('status')!='REVIEW_REQUIRED' or check.get('severity') not in ('INFO','LOW','MEDIUM'):return False
    issues=check.get('detected_issues') or [];e=' '.join(map(str,check.get('evidence',[])))
    return bool(issues) and all(isinstance(i,str) and re.search(r'\b(breathing|blinks?|blinking)\b',i,re.I) and _PLAYBACK_LIMIT.search(i) and not _PLAYBACK_OBSERVED_DEFECT.search(i) and not STRUCTURAL.search(i) for i in issues) and bool(re.search(r'\b(stationary|planted|stable|fixed|restrained)\b',e,re.I)) and bool(re.search(r'\b(stills?|frames?|samples?)\b',e,re.I)) and not _PLAYBACK_OBSERVED_DEFECT.search(e) and not re.search(r'\b(squat\w*|crouch\w*|stepping|rotat\w*|distort\w*|pronounced|exaggerated)\b',e,re.I)

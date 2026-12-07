"""Pinned art-direction context for semantic QA. Never infer approval from a generated candidate."""
import hashlib,json
from pathlib import Path

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def load_profile(path):
    path=Path(path).resolve();d=json.loads(path.read_text())
    if d.get('schema_version')!='1.0':raise ValueError('Unsupported art profile')
    for group in [d['palette'],*d['shared_references'],*(x for refs in d['characters'].values() for x in refs)]:
        p=path.parent/group['path']
        if not p.is_file() or sha(p)!=group['sha256']:raise ValueError('Art profile input missing or changed: '+str(p))
    return d,path.parent

def contextualize(request,profile_path,character):
    d,base=load_profile(profile_path)
    if character not in d['characters']:raise ValueError('Character missing from art profile: '+character)
    refs=[]
    for item in [*d['characters'][character],*d['shared_references']]:
        refs.append({'path':str(base/item['path']),'role':item['role'],'label':item['label'],'pixel_art':False})
    request['references']=[*refs,*[{**r,'pixel_art':False} for r in request['references']]]
    palette=json.loads((base/d['palette']['path']).read_text())
    request['specification']['art_context']={'profile_id':d['id'],'profile_sha256':sha(profile_path),'style':d['style'],'palette_version':d['palette']['version'],'palette_rgb':palette['colors'],'palette_maturity':d['palette']['maturity'],'motion_standard':d['motion_standard'],'transition_standard':d['transition_standard'],'character_notes':d['character_notes'][character],'scene_note':d['scene_note']}
    request['reference_maturity']='approved' # design refs only; other refs individually labelled
    request['specification']['reference_authority']='Approved character turnaround is identity authority. Environment is a style/scale reference, not a pose template. Motion examples approved as direction only, not exact production endpoints. Candidate palette is technical constraint, not independently owner-approved. Candidate poses must not be treated as approved endpoints.'
    checks=['illustrated_style_fidelity','character_specific_color_placement','chroma_edge_quality','natural_secondary_motion','pose_phase_and_transition_compatibility']
    if request['task_type']=='starting_image':
        checks=['illustrated_style_fidelity','character_specific_color_placement','chroma_edge_quality', 'standing_pose_contact_and_orientation' if str(request['specification'].get('action','')).startswith('standing_') else 'seated_pose_contact_and_prop_ownership']
    request['additional_checks']=list(dict.fromkeys(request.get('additional_checks',[])+checks))
    return request

"""Immutable frame-by-frame evidence for Terra; never claims native video inspection."""
import json,sys
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'sprite-processor'))
from continuity import metrics
from split_cycle_family import read_asset
from finalize_registered_motion import verify

VERSION='temporal-evidence-v1'

def frame_evidence(frames, fps, dest, prefix, loop=False):
    if not frames or fps<=0:raise ValueError('Empty motion or invalid FPS')
    w,h=frames[0].shape[1],frames[0].shape[0]
    rows=[];assets=[]
    for i,f in enumerate(frames):
        y,x=np.where(f[:,:,3]>0)
        if not len(x):raise ValueError('Empty foreground frame')
        row={'frame':i,'t_seconds':round(i/fps,4),'bbox':[int(x.min()),int(y.min()),int(x.max()+1),int(y.max()+1)],'foreground_pixels':int(len(x))}
        if i:row['previous_step']=metrics(frames[i-1],f)
        rows.append(row)
    # At native cell resolution, split into manageable chronological pages.
    for first in range(0,len(frames),9):
        batch=frames[first:first+9];sheet=Image.new('RGB',(w*3,(h+24)*((len(batch)+2)//3)),(65,65,65));draw=ImageDraw.Draw(sheet)
        for k,f in enumerate(batch):
            x=(k%3)*w;y=(k//3)*(h+24);im=Image.fromarray(f);sheet.paste(im.convert('RGB'),(x,y),im.getchannel('A'));draw.text((x+4,y+h+3),f'{prefix} {first+k:03d} | {(first+k)/fps:.3f}s',fill='white')
        path=dest/f'{prefix}-{first:03d}.png';sheet.save(path);assets.append({'path':str(path),'role':'ordered_sprite_frames','label':f'{prefix}: every exported frame {first}–{first+len(batch)-1}, chronological row-major, native resolution'})
    steps=[x['previous_step'] for x in rows[1:]]
    summary={'frame_count':len(frames),'fps':fps,'bbox_min':[min(r['bbox'][k] for r in rows) for k in range(4)],'bbox_max':[max(r['bbox'][k] for r in rows) for k in range(4)],'min_adjacent_silhouette_iou':min((s['silhouette_iou'] for s in steps),default=1),'max_adjacent_rgb_mae':max((s['overlap_rgb_mae'] for s in steps),default=0),'first_to_last':metrics(frames[0],frames[-1]),'repeat_seam':metrics(frames[-1],frames[0]) if loop else None,'scope':'Bounding boxes and frame differences are measurements, not proof of camera movement, anatomy, or naturalness.'}
    (dest/f'{prefix}-metrics.json').write_text(json.dumps({'summary':summary,'frames':rows},indent=2));return assets,summary

def augment(request, revision, dest, family=None):
    dest=Path(dest);dest.mkdir(parents=True,exist_ok=False);revision=Path(revision)
    g=json.loads((revision/'generation-manifest.json').read_text());sprite=Path(g['sprite_revision']);m,frames=read_asset(sprite)
    if family:
        f=verify(Path(family));assets=[];summaries={}
        if f['kind']=='gait_partial':raise ValueError('Incomplete gait cannot be repaired into a final candidate')
        for name,c in f['clips'].items():
            w,h=c['cell_size'];cols=c['columns'];atlas=Image.open(Path(family)/name/'sheet_rgba.png').convert('RGBA');fs=[np.array(atlas.crop(((i%cols)*w,(i//cols)*h,(i%cols+1)*w,(i//cols+1)*h))) for i in range(c['frame_count'])]
            images,summary=frame_evidence(fs,c['fps'],dest,name,c['loop']);assets.extend(images);summaries[name]=summary
        request['assets']=assets
        request['specification']['verified_repair']={'kind':f['kind'],'boundary_checks':f['boundary_checks'],'source_generation_sha256':f['source_generation_sha256'],'endpoint_correction':f.get('endpoint_correction',{}),'runtime_contract':f['runtime_contract']}
        if f.get('idle_recovery'):
            request['specification']['idle_recovery']=f['idle_recovery']
            request['specification']['idle_recovery_guidance']='Assess only the derivative; preserve the original action and references. Quiet idle motion is intentional. Inspect localized seam and anatomy if applicable.'
        if f.get('temporal_trim'):
            request['specification']['temporal_trim']=f['temporal_trim']
            request['specification']['temporal_trim_guidance']='Evaluate the shortened derivative only. Original generation duration and old hold timing are historical; the actual motion frames are retained. A shorter one-shot is intentional.'
        request['specification']['technical_nonpasses_before_repair']=request['specification'].pop('technical_nonpasses',[])
        request['specification']['technical_qa_status']='Source technical QA has no hard FAIL; derivative verified by deterministic finalizer. Original nonpasses are pre-repair evidence, not derivative results.'
        request['specification']['loop_selection']='See verified_repair and measured derivative seam; no claim of continuous playback.'
    else:
        images,summary=frame_evidence(frames,m['animation']['fps'],dest,'source',m['animation']['loop']);request['assets'].extend(images);summaries={'source':summary}
        request['video_sampling']={'representative_count':24,'individual_frame_attachments':9,'loop_boundaries_seconds':[0] if m['animation']['loop'] else []}
    request['specification']['temporal_evidence']={'version':VERSION,'all_exported_frames':True,'measurements':summaries,'guidance':'Review chronological native-resolution frames and measured adjacent-frame changes. Judge visible action and continuity from all available evidence; mark unresolved visual issues REVIEW_REQUIRED. No continuous playback has been examined. Do not treat exact endpoints alone as natural motion.'}
    return request


def verify_review_binding(revision,family,report,report_path):
    """Check the exact exported chronological evidence, not just a matching name.

    Rebuild derivative evidence in temporary storage; compare every page hash
    with the actual validated input manifest and the immutable request. This
    also supports preexisting reports that predate a direct family hash field.
    """
    import tempfile,hashlib,copy
    revision=Path(revision).resolve();family=Path(family).resolve();report_path=Path(report_path)
    if not family.is_relative_to(revision):raise ValueError('Family outside source revision')
    request=json.loads((report_path.parent.parent/'request.json').read_text())
    spec=request.get('specification',{});repair=spec.get('verified_repair',{});f=verify(family)
    if not spec.get('temporal_evidence',{}).get('all_exported_frames') or not repair:raise ValueError('No complete derivative review evidence')
    for key in ('kind','boundary_checks','source_generation_sha256','endpoint_correction','runtime_contract'):
        if repair.get(key)!=f.get(key):raise ValueError('Reviewed derivative metadata differs: '+key)
    if spec.get('idle_recovery')!=f.get('idle_recovery'):raise ValueError('Reviewed idle recovery differs')
    if spec.get('temporal_trim')!=f.get('temporal_trim'):raise ValueError('Reviewed trim differs')
    if f.get('kind')=='gait_partial':raise ValueError('Incomplete family')
    def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
    if repair['source_generation_sha256']!=sha(revision/'generation-manifest.json'):raise ValueError('Source generation differs')
    recorded={x['path']:x['sha256'] for x in report.get('inputs',{}).get('files',[]) if x.get('role')=='ordered_sprite_frames'}
    original=[x for x in request.get('assets',[]) if x.get('role')=='ordered_sprite_frames']
    if not original or len(recorded)!=len(original):raise ValueError('Missing reviewed frame pages')
    with tempfile.TemporaryDirectory(prefix='review-binding-') as temp:
        regenerated=augment(copy.deepcopy(request),revision,Path(temp)/'evidence',family)
        fresh=regenerated['assets']
        if len(fresh)!=len(original):raise ValueError('Reviewed page count differs')
        for a,b in zip(original,fresh):
            if a['label']!=b['label'] or recorded.get(a['path'])!=sha(a['path']) or recorded.get(a['path'])!=sha(b['path']):raise ValueError('Reviewed frame-page checksum differs')
    return {'verified':True,'family_manifest_sha256':sha(family/'family_manifest.json'),'review_report_sha256':sha(report_path),'reviewed_frame_pages':len(original)}

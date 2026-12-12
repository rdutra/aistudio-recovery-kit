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
        request['specification']['technical_nonpasses_before_repair']=request['specification'].pop('technical_nonpasses',[])
        request['specification']['technical_qa_status']='Source technical QA has no hard FAIL; derivative verified by deterministic finalizer. Original nonpasses are pre-repair evidence, not derivative results.'
        request['specification']['loop_selection']='See verified_repair and measured derivative seam; no claim of continuous playback.'
    else:
        images,summary=frame_evidence(frames,m['animation']['fps'],dest,'source',m['animation']['loop']);request['assets'].extend(images);summaries={'source':summary}
        request['video_sampling']={'representative_count':24,'individual_frame_attachments':9,'loop_boundaries_seconds':[0] if m['animation']['loop'] else []}
    request['specification']['temporal_evidence']={'version':VERSION,'all_exported_frames':True,'measurements':summaries,'guidance':'Review chronological native-resolution frames and measured adjacent-frame changes. Judge visible action and continuity from all available evidence; mark unresolved visual issues REVIEW_REQUIRED. No continuous playback has been examined. Do not treat exact endpoints alone as natural motion.'}
    return request

"""Deterministic, revision-bound playback candidates from existing registered clips."""
import argparse,hashlib,json,os,sys,tempfile
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"sprite-processor"))
from continuity import metrics,reconcile
import temporal_trim
import idle_recovery
from split_cycle_family import read_asset,split_family,sequence_preview
from sprite_processor import map_palette,indexed_gif_frame,gif_delays,sha256,contact_sheet

VERSION='registered-motion-v002'
def read(p):return json.loads(Path(p).read_text())
def digest(a):return hashlib.sha256(a.tobytes()).hexdigest()
def route(spec):
    if spec['loop_behavior']=='one_shot':return 'one_shot'
    if spec['action'] in ('walking','running'):return 'gait'
    if spec['action'] in ('idle','seated_typing'):return 'canonical_loop'
    if spec['action'] in ('talking_gesturing','object_interaction'):return 'one_shot'
    raise ValueError('No safe automatic playback strategy for '+spec['action'])

def canonical(path,palette,shape):
    a=np.array(Image.open(path).convert('RGBA'))
    if a.shape!=shape or not np.isin(a[:,:,3],[0,255]).all():raise ValueError('Canonical cell geometry or alpha incompatible')
    a[:,:,:3]=map_palette(a[:,:,:3],a[:,:,3],palette);a[a[:,:,3]==0,:3]=0
    if not np.any(a[:,:,3]):raise ValueError('Empty canonical cell')
    return a

def lock_ends(frames,start,end,palette):
    if len(frames)<7:raise ValueError('Insufficient frames for independent endpoint windows')
    raw=[metrics(frames[0],start),metrics(frames[-1],end)]
    if any(m['silhouette_iou']<.90 or m['overlap_rgb_mae']>25 for m in raw):
        raise ValueError('Incompatible canonical endpoint(s): '+json.dumps(raw))
    forward,a=reconcile(frames,start,palette,map_palette,blend_frames=3)
    reverse,b=reconcile(list(reversed(forward)),end,palette,map_palette,blend_frames=3)
    fixed=list(reversed(reverse))
    if a['status']!='APPLIED' or b['status']!='APPLIED' or not np.array_equal(fixed[0],start) or not np.array_equal(fixed[-1],end):
        raise ValueError('Exact endpoint reconciliation failed')
    # Limit extra change at the two edited handoffs, rather than demanding high
    # motion from a breathing/blinking clip. No intermediate alpha is invented.
    for i,j in ((0,1),(-2,-1)):
        before=metrics(frames[i],frames[j]);after=metrics(fixed[i],fixed[j])
        if after['silhouette_iou'] < before['silhouette_iou']-.06 or after['overlap_rgb_mae'] > before['overlap_rgb_mae']+8:
            raise ValueError('Endpoint correction introduces an excessive adjacent-frame jump')
    for old,new in zip(frames[1:-1],fixed[1:-1]):
        if not np.array_equal(old[:,:,3],new[:,:,3]):raise ValueError('Intermediate silhouette changed')
    return fixed,{'raw_endpoints':raw,'opening':a,'closing':b}

def compatible(a,b):
    m=metrics(a,b)
    return m['silhouette_iou']>=.90 and m['overlap_rgb_mae']<=25

def recover_ends(frames,start,end,pal,mode):
    try:
        fixed,report=lock_ends(frames,start,end,pal)
        return fixed,list(range(len(frames))),dict(report,strategy='full_source')
    except ValueError as original:
        # Only trim a bounded trailing portion after the main action. Never
        # trim a distinct-pose transition or accept an incompatible endpoint.
        if not np.array_equal(start,end):raise
        lo=max(6,int(np.ceil((len(frames)-1)*2/3)))
        options=sorted(range(lo,len(frames)-1),key=lambda i:(-metrics(frames[i],end)['silhouette_iou'], -i))
        for i in options:
            if not compatible(frames[i],end):continue
            try:
                fixed,report=lock_ends(frames[:i+1],start,end,pal)
                return fixed,list(range(i+1)),dict(report,strategy='trimmed_return',removed_tail_frames=len(frames)-i-1)
            except ValueError:pass
        raise original

def gait_options(frames,ranked,gate):
    # Absolute recurrence is independent evidence for a score just outside
    # the normalized ranking cutoff. Preserve the original seam-ratio gate,
    # require stronger full-resolution recurrence for this alternate route.
    for c in ranked:
        a,b=c['start'],c['end_exclusive']
        if not (1<=a<b<len(frames)-1 and b-a>=3 and .5<=c['seam_ratio']<=1.8):continue
        m=metrics(frames[a],frames[b])
        strict=gate(c,len(frames)) and m['silhouette_iou']>=.90 and m['overlap_rgb_mae']<=25
        alternate=c['score']<=1.0 and m['silhouette_iou']>=.97 and m['overlap_rgb_mae']<=5
        if not (strict or alternate):continue
        # Compare actual seam to the preceding source step, not just pose overlap.
        seam=metrics(frames[b-1],frames[a]);raw=metrics(frames[b-1],frames[b])
        if seam['silhouette_iou']<raw['silhouette_iou']-.06 or seam['overlap_rgb_mae']>raw['overlap_rgb_mae']+8:continue
        yield c,dict(m,selection='original_rank_gate' if strict else 'strong_absolute_recurrence',seam=seam,original_step=raw)

def lock_start(frames,pose,pal):
    fixed,report=reconcile(frames,pose,pal,map_palette,blend_frames=3)
    if report['status']!='APPLIED' or not np.array_equal(fixed[0],pose):raise ValueError('Opening cannot be reconciled')
    before=metrics(frames[0],frames[1]);after=metrics(fixed[0],fixed[1])
    if after['silhouette_iou']<before['silhouette_iou']-.06 or after['overlap_rgb_mae']>before['overlap_rgb_mae']+8:raise ValueError('Opening jump')
    return fixed,report

def recover_gait(out,frames,start,end,pal,m,gate):
    ranked=m.get('loop_selection',{}).get('candidates',[])
    options=list(gait_options(frames,ranked,gate))
    if not options:raise ValueError('No compatible independently verified gait cycle')
    partial=None
    for c,evidence in options:
        a,b=c['start'],c['end_exclusive']
        try:
            entry,opening=lock_start(frames[:a+1],start,pal)
            # If the short correction window touches cycle entry, keep the
            # actual phase unmodified; reject if that would alter the handoff.
            if not np.array_equal(entry[-1],frames[a]):continue
            cycle=frames[a:b]
            stop=None;closing=None;stop_indices=None
            for k in sorted(range(b+6,len(frames)),key=lambda i:-metrics(frames[i],end)['silhouette_iou']):
                if not compatible(frames[k],end):continue
                try:
                    stop,closing=lock_ends(frames[b:k+1],cycle[0],end,pal)
                    stop_indices=list(range(b,k+1));break
                except ValueError:pass
            candidate=(c,evidence,entry,opening,cycle,stop,closing,stop_indices)
            if stop is not None:break
            if partial is None:partial=candidate
        except ValueError:continue
    else:
        if partial is None:raise ValueError('No compatible gait entry')
        candidate=partial
    c,evidence,entry,opening,cycle,stop,closing,stop_indices=candidate
    a,b=c['start'],c['end_exclusive'];out.mkdir()
    clips={'walk_start':write_clip(out/'walk_start','walk_start',entry,list(range(a+1)),m,False),'walk_loop':write_clip(out/'walk_loop','walk_loop',cycle,list(range(a,b)),m,True)}
    checks={'canonical_start_exact':np.array_equal(entry[0],start),'start_to_loop_exact':np.array_equal(entry[-1],cycle[0]),'cycle_recurrence_verified':True}
    if stop is not None:
        clips['walk_stop']=write_clip(out/'walk_stop','walk_stop',stop,stop_indices,m,False)
        checks.update(loop_entry_to_stop_exact=np.array_equal(cycle[0],stop[0]),stop_to_neutral_exact=np.array_equal(stop[-1],end))
    return {'kind':'gait' if stop is not None else 'gait_partial','cycle_range':[a,b],'clips':clips,'boundary_checks':checks,'cycle_evidence':evidence,'endpoint_correction':{'opening':opening,'closing':closing},'missing_stop':stop is None,'runtime_contract':'Boundary pose displayed once; exit at virtual terminal phase.' if stop is not None else 'Start and loop only. Stop transition is missing; do not integrate as a complete locomotion family.'}

def write_clip(folder,name,frames,indices,source_meta,loop):
    a=source_meta['animation'];w,h=a['cell_size'];cols=a['columns'];fps=a['fps'];pal=source_meta['palette']['colors']
    rows=(len(frames)+cols-1)//cols;folder.mkdir();sheet=Image.new('RGBA',(w*cols,h*rows));gifs=[]
    for i,f in enumerate(frames):
        if f.shape!=(h,w,4) or not np.isin(f[:,:,3],[0,255]).all() or np.any(f[f[:,:,3]==0,:3]):raise ValueError('Invalid output RGBA')
        if not set(map(tuple,np.unique(f[f[:,:,3]>0,:3],axis=0)))<=set(map(tuple,pal)):raise ValueError('Palette violation')
        sheet.paste(Image.fromarray(f),((i%cols)*w,(i//cols)*h));rgb=f[:,:,:3].copy();rgb[f[:,:,3]==0]=[0,255,0]
        gifs.append(indexed_gif_frame(rgb,[(0,255,0)]+[tuple(c) for c in pal]))
    sheet.save(folder/'sheet_rgba.png');chroma=Image.new('RGB',sheet.size,(0,255,0));chroma.paste(sheet.convert('RGB'),(0,0),sheet.getchannel('A'));chroma.save(folder/'sheet_chroma.png')
    Image.fromarray(frames[0]).save(folder/'first_frame_rgba.png');Image.fromarray(frames[-1]).save(folder/'last_frame_rgba.png')
    contact_sheet([Image.fromarray(f) for f in frames],cols,(w,h)).save(folder/'contact_sheet.png')
    gifs[0].save(folder/'preview.gif',save_all=True,append_images=gifs[1:],duration=gif_delays([1/fps]*len(gifs)),disposal=2,optimize=False,**({'loop':0} if loop else {}))
    meta={'id':name,'loop':loop,'fps':fps,'frame_count':len(frames),'columns':cols,'rows':rows,'cell_size':[w,h],'anchor':source_meta['transform']['cell_anchor_px'],'source_sample_positions':indices,'source_frame_indices':[a['frames'][i]['source_index'] for i in indices],'frame_sha256':[digest(f) for f in frames],'review_status':'REVIEW_REQUIRED','production_approval':False}
    meta['file_sha256']={p.name:sha256(p) for p in folder.iterdir() if p.is_file()}
    (folder/'manifest.json').write_text(json.dumps(meta,indent=2)+'\n');return meta

def verify(folder):
    f=read(folder/'family_manifest.json')
    if not all(f['boundary_checks'].values()) or f.get('production_approval'):raise ValueError('Candidate boundary/integrity gate failed')
    ends={}
    for name,c in f['clips'].items():
        p=folder/name;atlas=np.array(Image.open(p/'sheet_rgba.png').convert('RGBA'));w,h=c['cell_size'];cols=c['columns']
        for i,expected in enumerate(c['frame_sha256']):
            cell=atlas[(i//cols)*h:(i//cols+1)*h,(i%cols)*w:(i%cols+1)*w]
            if digest(cell)!=expected:raise ValueError('Candidate atlas cell checksum mismatch')
        ends[name]=(c['frame_sha256'][0],c['frame_sha256'][-1])
        for key,expected in zip(('first_frame_rgba.png','last_frame_rgba.png'),ends[name]):
            if digest(np.array(Image.open(p/key).convert('RGBA')))!=expected:raise ValueError('Endpoint PNG does not match atlas')
        for file,expected in c.get('file_sha256',{}).items():
            if sha256(p/file)!=expected:raise ValueError('Candidate file checksum mismatch')
    if f['kind']=='gait':
        start,cycle,stop=(ends['walk_'+x] for x in ('start','loop','stop'))
        if start[0]!=f['canonical_start_sha256'] or stop[1]!=f['canonical_end_sha256'] or start[1]!=cycle[0] or stop[0]!=cycle[0]:raise ValueError('Actual gait handoff checksum mismatch')
    elif f['kind']=='gait_partial':
        start,cycle=ends['walk_start'],ends['walk_loop']
        if not f.get('missing_stop') or start[0]!=f['canonical_start_sha256'] or start[1]!=cycle[0] or 'walk_stop' in ends:raise ValueError('Partial gait handoff mismatch')
    elif f['kind']=='canonical_loop':
        if ends['idle_loop'][0]!=f['canonical_start_sha256'] or digest(np.array(Image.open(folder/'terminal_pose.png').convert('RGBA')))!=f['canonical_end_sha256'] or f['canonical_start_sha256']!=f['canonical_end_sha256']:raise ValueError('Actual loop handoff checksum mismatch')
    elif f['kind']=='one_shot':
        if ends['action']!=(f['canonical_start_sha256'],f['canonical_end_sha256']):raise ValueError('Actual action handoff checksum mismatch')
    else:raise ValueError('Unknown playback kind')
    return f

def finalize(rev,spec,cycle_gate,trim_holds=False,idle_variant=None):
    rev=Path(rev).resolve();g=read(rev/'generation-manifest.json');sprite=Path(g['sprite_revision']);m,frames=read_asset(sprite)
    if any(x['status']=='FAIL' for x in read(g['qa_report'])['checks']):raise ValueError('Source technical QA failed')
    for name,h in m.get('sha256',{}).items():
        if sha256(sprite/name)!=h:raise ValueError('Source sprite checksum mismatch')
    pal=m['palette']['colors'];start=canonical(spec['starting_image'],pal,frames[0].shape);end=canonical(spec.get('end_image',spec['starting_image']),pal,frames[0].shape)
    mode=route(spec)
    if mode in ('gait','canonical_loop') and not np.array_equal(start,end):raise ValueError('Loop must return to same canonical pose')
    trim=None;idle=None
    if idle_variant:
        if spec['action']!='idle' or mode!='canonical_loop' or trim_holds or idle_variant not in ('segment','localized'):raise ValueError('Invalid idle repair strategy')
        idle=idle_recovery.select(frames,start,end,m['animation']['fps'],localize=idle_variant=='localized')
    if trim_holds:
        if mode!='one_shot' or spec['loop_behavior']!='one_shot':raise ValueError('Temporal trimming is restricted to distinct-pose one-shots')
        trim=temporal_trim.select(frames,start,end,m['animation']['fps'])
    key=hashlib.sha256(json.dumps([VERSION,mode,sha256(rev/'generation-manifest.json'),sha256(sprite/'manifest.json'),digest(start),digest(end)]+([trim[1]] if trim else [])+([idle[2]] if idle else []),sort_keys=True).encode()).hexdigest()[:16]
    dest=rev/('playback_'+key)
    if dest.exists():verify(dest);return dest
    with tempfile.TemporaryDirectory(prefix='.playback-',dir=rev) as temp:
        out=Path(temp)/'candidate'
        if mode=='gait':
            report=recover_gait(out,frames,start,end,pal,m,cycle_gate)
        else:
            if idle:
                cropped,indices,idle_report=idle;fixed,correction=lock_ends(cropped,start,end,pal);correction=dict(correction,strategy='idle_'+idle_variant,idle_recovery=idle_report)
                if idle_report['localized']:
                    # Canonical lower body must remain byte-identical after endpoint reconciliation.
                    for frame in fixed:frame[idle_report['cut_y']:]=start[idle_report['cut_y']:]
            elif trim:
                indices,trim_report=trim;fixed,correction=lock_ends([frames[i] for i in indices],start,end,pal);correction=dict(correction,strategy='trimmed_endpoint_holds',temporal_trim=trim_report)
            else:fixed,indices,correction=recover_ends(frames,start,end,pal,mode)
            out.mkdir();loop=mode=='canonical_loop';name='idle_loop' if loop else 'action'
            fs=fixed[:-1] if loop else fixed
            clip=write_clip(out/name,name,fs,indices[:len(fs)],m,loop)
            if loop:Image.fromarray(fixed[-1]).save(out/'terminal_pose.png')
            report={'kind':mode,'clips':{name:clip},'boundary_checks':{'canonical_start_exact':np.array_equal(fs[0],start),'canonical_terminal_exact':np.array_equal(fixed[-1],end)},'runtime_contract':'Repeat at virtual terminal; exit only at neutral seam.' if loop else 'Play once; return to the exact specified end pose.','loop_terminal_excluded':loop,'endpoint_correction':correction}
        if trim:report['temporal_trim']=trim[1]
        if idle:report['idle_recovery']=idle[2]
        report.update(finalizer_version=VERSION,source=str(sprite),fps=m['animation']['fps'],anchor=m['transform']['cell_anchor_px'],cell_size=m['animation']['cell_size'],palette_version=m['palette']['version'],source_manifest_sha256=sha256(sprite/'manifest.json'),source_generation_sha256=sha256(rev/'generation-manifest.json'),canonical_start_sha256=digest(start),canonical_end_sha256=digest(end),review_status='REVIEW_REQUIRED',production_approval=False)
        (out/'family_manifest.json').write_text(json.dumps(report,indent=2)+'\n')
        if report['kind']=='gait':sequence_preview(out)
        verify(out);os.replace(out,dest)
    return dest

def default_cycle_gate(c,n):
    return 1<=c['start']<c['end_exclusive']<n-1 and c['score']<=.5 and .5<=c['seam_ratio']<=1.8

def cli_spec(rev, spec_path=None):
    # The copied source spec may contain paths relative to its original location.
    # Prefer the immutable copies that were actually used in generation.
    spec=read(spec_path or rev/'source/animation-spec.json')
    for key,prefix in (('starting_image','start-original'),('end_image','end-original')):
        if key=='end_image' and not spec.get(key):continue
        copies=list((rev/'source').glob(prefix+'.*'))
        if len(copies)==1:
            spec[key]=str(copies[0].resolve())
        elif key=='end_image' and not copies and spec.get('generation',{}).get('engine','ltx')=='ltx':
            # A distinct requested endpoint must be supplied explicitly.
            if spec.get('end_image')==read(spec_path or rev/'source/animation-spec.json').get('starting_image'):
                spec[key]=spec['starting_image']
            elif not spec_path:raise ValueError('Distinct LTX end pose requires --spec')
            else:spec[key]=str((spec_path.parent/spec[key]).resolve())
        elif spec_path and not copies:spec[key]=str((spec_path.parent/spec[key]).resolve())
        else:raise ValueError('Missing or ambiguous preserved canonical pose: '+key)
    return spec

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('revision',type=Path);p.add_argument('--spec',type=Path,help='Original specification if preserved endpoint copies are unavailable')
    p.add_argument('--apply',action='store_true',help='Write an immutable review candidate; otherwise show the planned strategy')
    p.add_argument('--verify',action='store_true',help='Verify an existing playback candidate instead of finalizing a render')
    args=p.parse_args()
    try:
        rev=args.revision.resolve()
        if args.verify:print(json.dumps(verify(rev),indent=2));return 0
        spec=cli_spec(rev,args.spec.resolve() if args.spec else None)
        if not args.apply:print(json.dumps({'revision':str(rev),'strategy':route(spec),'starting_image':spec['starting_image'],'end_image':spec.get('end_image',spec['starting_image']),'gpu_generation':False},indent=2));return 0
        print(finalize(rev,spec,default_cycle_gate));return 0
    except (ValueError,OSError,KeyError) as exc:
        print('finalizer: '+str(exc),file=sys.stderr);return 2

if __name__=='__main__':raise SystemExit(main())

#!/usr/bin/env python3
"""Create candidate enter/cycle/exit clips from a single registered processed source."""
import argparse,hashlib,json
from pathlib import Path
import numpy as np
from PIL import Image
from continuity import metrics,reconcile
from sprite_processor import map_palette,indexed_gif_frame,gif_delays,sha256,contact_sheet

def read_asset(folder):
    m=json.loads((folder/'manifest.json').read_text()); a=m['animation']; w,h=a['cell_size'];cols=a['columns']
    im=Image.open(folder/f"{a['id']}_rgba.png").convert('RGBA')
    frames=[np.asarray(im.crop(((i%cols)*w,(i//cols)*h,(i%cols+1)*w,(i//cols+1)*h))).copy() for i in range(a['frame_count'])]
    return m,frames

def lock_open(frames,pose,palette):
    if np.array_equal(frames[0],pose):return frames,{'status':'EXACT','raw_first':metrics(frames[0],pose)}
    result,report=reconcile(frames,pose,palette,map_palette,blend_frames=3,loop=False)
    if report['status']!='APPLIED':raise ValueError('Incompatible endpoint: '+str(report))
    return result,report

def sequence_preview(folder):
    """Render exact start, three cycles, stop from exported RGBA atlas cells."""
    report=json.loads((folder/'family_manifest.json').read_text())
    source=json.loads((Path(report['source'])/'manifest.json').read_text())
    palette=[(0,255,0)]+[tuple(c) for c in source['palette']['colors']]
    clips={}
    for name,meta in report['clips'].items():
        w,h=meta['cell_size'];cols=meta['columns']
        atlas=Image.open(folder/name/'sheet_rgba.png').convert('RGBA')
        clips[name.rsplit('_',1)[1]]=[np.asarray(atlas.crop(((i%cols)*w,(i//cols)*h,(i%cols+1)*w,(i//cols+1)*h))).copy() for i in range(meta['frame_count'])]
    frames=clips['start']+clips['loop'][1:]+clips['loop']*2+clips['stop']
    gifs=[]
    for frame in frames:
        rgb=frame[:,:,:3].copy();rgb[frame[:,:,3]==0]=[0,255,0]
        gifs.append(indexed_gif_frame(rgb,palette))
    import os,tempfile
    with tempfile.NamedTemporaryFile(suffix='.gif',dir=folder,delete=False) as f:tmp=Path(f.name)
    try:
        gifs[0].save(tmp,save_all=True,append_images=gifs[1:],duration=gif_delays([1/report['fps']]*len(gifs)),disposal=2,optimize=False,loop=0)
        os.replace(tmp,folder/'sequence_preview.gif')
    finally:tmp.unlink(missing_ok=True)

def split_family(source,output,start,end,clip_prefix="walk",registered_frames=None):
    m,frames=read_asset(source); a=m['animation']; fps=a['fps']; palette=m['palette']['colors']; w,h=a['cell_size'];cols=a['columns']
    if registered_frames is not None:
        if len(registered_frames)!=len(frames) or any(a.shape!=b.shape for a,b in zip(registered_frames,frames)):raise ValueError('Registered frame sequence mismatch')
        frames=registered_frames
    if m.get('loop_selection',{}).get('terminal_excluded'):raise ValueError('Use the full untrimmed registered source')
    if not 1<=start<end<len(frames)-1 or end-start<3:raise ValueError('Invalid interior cycle')
    loop=frames[start:end]; entry=frames[start]; neutral=frames[0]
    stop,r1=lock_open(frames[end:],entry,palette)
    # Reconcile terminal to canonical neutral using same color-residual rule, in reverse.
    reverse,r2=lock_open(list(reversed(stop)),neutral,palette);stop=list(reversed(reverse))
    # Enforce both ends even if residual windows overlap in a very short transition.
    if not np.array_equal(stop[0],entry) or not np.array_equal(stop[-1],neutral):raise ValueError('Endpoint locks overlap; longer transition needed')
    if clip_prefix not in ('walk','motion'):raise ValueError('Invalid clip prefix')
    specs=[(clip_prefix+'_start',frames[:start+1],False,list(range(start+1))),(clip_prefix+'_loop',loop,True,list(range(start,end))),(clip_prefix+'_stop',stop,False,list(range(end,len(frames))))]
    output.mkdir(parents=True,exist_ok=False)
    report={'source_manifest_sha256':sha256(source/'manifest.json'),'source':str(source.resolve()),'cycle_range':[start,end],'fps':fps,'anchor':m['transform']['cell_anchor_px'],'cell_size':[w,h],'palette_version':m['palette']['version'],'review_status':'REVIEW_REQUIRED','production_approval':False,'stop_entry':r1,'stop_exit':r2,'runtime_contract':'Boundary pose displayed once: transition ends on shared pose, next clip begins at its following sample. Exit loop at virtual terminal phase, not arbitrary frame.','clips':{}}
    for name,fs,looped,indices in specs:
        p=output/name;p.mkdir();rows=(len(fs)+cols-1)//cols;sheet=Image.new('RGBA',(w*cols,h*rows)); gifs=[]
        for i,f in enumerate(fs):
            im=Image.fromarray(f);sheet.paste(im,((i%cols)*w,(i//cols)*h));rgb=f[:,:,:3].copy();rgb[f[:,:,3]==0]=[0,255,0]
            gifs.append(indexed_gif_frame(rgb,[(0,255,0)]+[tuple(c) for c in palette]))
        sheet.save(p/'sheet_rgba.png'); chroma=Image.new('RGB',sheet.size,(0,255,0));chroma.paste(sheet.convert('RGB'),(0,0),sheet.getchannel('A'));chroma.save(p/'sheet_chroma.png')
        Image.fromarray(fs[0]).save(p/'first_frame_rgba.png');Image.fromarray(fs[-1]).save(p/'last_frame_rgba.png')
        gifs[0].save(p/'preview.gif',save_all=True,append_images=gifs[1:],duration=gif_delays([1/fps]*len(fs)),disposal=2,optimize=False,**({'loop':0} if looped else {}))
        contact_sheet([Image.fromarray(f) for f in fs],cols,(w,h)).save(p/'contact_sheet.png')
        meta={'id':name,'loop':looped,'fps':fps,'frame_count':len(fs),'columns':cols,'rows':rows,'cell_size':[w,h],'anchor':report['anchor'],'source_sample_positions':indices,'source_frame_indices':[a['frames'][i]['source_index'] for i in indices],'frame_sha256':[hashlib.sha256(f.tobytes()).hexdigest() for f in fs],'review_status':'REVIEW_REQUIRED','production_approval':False}
        (p/'manifest.json').write_text(json.dumps(meta,indent=2));report['clips'][name]=meta
    report['boundary_checks']={'start_to_loop_exact':np.array_equal(specs[0][1][-1],loop[0]),'loop_entry_to_stop_exact':np.array_equal(loop[0],stop[0]),'stop_to_neutral_exact':np.array_equal(stop[-1],neutral)}
    (output/'family_manifest.json').write_text(json.dumps(report,indent=2));sequence_preview(output);return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('output',type=Path);p.add_argument('--start',type=int,required=True);p.add_argument('--end-exclusive',type=int,required=True);a=p.parse_args();r=split_family(a.source,a.output,a.start,a.end_exclusive);print(json.dumps(r['boundary_checks'],indent=2))

"""Create exact-frame review artifacts from an existing authored sprite atlas."""
import argparse,hashlib,json,math,shutil
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def prepare(source,out,count,fps,reverse,loop):
    w,h=384,576
    if not 1<=count<=240 or not 1<=fps<=30:raise ValueError("Invalid frame count or FPS")
    a=np.array(Image.open(source).convert("RGBA"))
    if a.shape[0]%h or a.shape[1]%w:raise ValueError("Atlas cell dimensions invalid")
    cols=a.shape[1]//w
    if count>cols*(a.shape[0]//h):raise ValueError("Missing frames")
    frames=[a[i//cols*h:(i//cols+1)*h,i%cols*w:(i%cols+1)*w].copy() for i in range(count)]
    if reverse:frames.reverse()
    if any(not f[:,:,3].any() or not np.isin(f[:,:,3],[0,255]).all() or f[f[:,:,3]==0,:3].any() for f in frames):raise ValueError("Empty frame or invalid binary alpha")
    if count>1 and all(np.array_equal(frames[0],f) for f in frames[1:]):raise ValueError("No motion in multi-frame clip")
    out.mkdir(parents=True,exist_ok=False)
    shutil.copy2(source,out/'source_atlas.png')
    sheet=np.zeros((math.ceil(count/cols)*h,cols*w,4),np.uint8)
    for i,f in enumerate(frames):sheet[i//cols*h:(i//cols+1)*h,i%cols*w:(i%cols+1)*w]=f
    Image.fromarray(sheet).save(out/'sheet_rgba.png')
    Image.fromarray(frames[0]).save(out/'first_frame_rgba.png');Image.fromarray(frames[-1]).save(out/'last_frame_rgba.png')
    # Exact RGBA sheet is authoritative. GIF is a viewing derivative.
    ims=[]
    for f in frames:
        im=Image.new('RGB',(w,h),(45,48,55));rgba=Image.fromarray(f);im.paste(rgba,(0,0),rgba);ims.append(im)
    delays=[10*(round((i+1)*100/fps)-round(i*100/fps)) for i in range(count)]
    ims[0].save(out/'preview.gif',save_all=True,append_images=ims[1:],duration=delays,disposal=2,loop=0)
    idx=sorted(set(round(i*(count-1)/max(1,min(11,count-1))) for i in range(min(12,count))))
    tw,th=128,192;grid=Image.new('RGB',(4*tw,math.ceil(len(idx)/4)*(th+18)),(45,48,55));draw=ImageDraw.Draw(grid)
    for i,k in enumerate(idx):
        x,y=(i%4)*tw,(i//4)*(th+18);grid.paste(ims[k].resize((tw,th),Image.Resampling.NEAREST),(x,y));draw.text((x+3,y+th+2),str(k),fill='white')
    grid.save(out/'contact_sheet.png')
    hashes=[hashlib.sha256(f.tobytes()).hexdigest() for f in frames]
    actual=np.array(Image.open(out/'sheet_rgba.png'))
    check=[hashlib.sha256(actual[i//cols*h:(i//cols+1)*h,i%cols*w:(i%cols+1)*w].tobytes()).hexdigest() for i in range(count)]
    assert hashes==check
    manifest={'schema_version':'1.1','representation':'baked_atlas_read_only','source_sha256':sha(source),'frame_size':[w,h],'frame_count':count,'fps':fps,'columns':cols,'reverse':reverse,'loop':loop,'frame_sha256':hashes,'technical_status':'PASS','qc_scope':'atlas geometry, nonempty binary alpha, exact RGBA frame order; not skeletal motion QC','production_approval':False}
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2))
    (out/'qc_report.json').write_text(json.dumps({'technical_status':'PASS','checks':['atlas geometry','nonempty binary alpha','pixel-exact frame extraction'],'scope':manifest['qc_scope']},indent=2))
    return manifest
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('source',type=Path);p.add_argument('output',type=Path);p.add_argument('count',type=int);p.add_argument('fps',type=int);p.add_argument('--reverse',action='store_true');p.add_argument('--loop',action='store_true');a=p.parse_args();prepare(a.source,a.output,a.count,a.fps,a.reverse,a.loop)

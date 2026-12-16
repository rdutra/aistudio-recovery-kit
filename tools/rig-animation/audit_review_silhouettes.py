"""Read-only audit of all pending Studio rig reviews, checking every RGBA frame."""
import argparse, hashlib, json, sqlite3
from pathlib import Path
import cv2
import numpy as np
from PIL import Image

def audit(root):
    db=root/'.studio/studio.sqlite3'
    rows=[]
    with sqlite3.connect(db.as_uri()+'?mode=rw',uri=True,timeout=10) as c:
        # Query-only connection permits SQLite WAL housekeeping, never ledger edits.
        c.execute('PRAGMA query_only=ON')
        c.row_factory=sqlite3.Row
        jobs=c.execute("select id,title,kind,artifacts,artifact_digest from studio_jobs where status='review' and kind in ('rig','rig_import') order by created_at").fetchall()
    for j in jobs:
        row={'job_id':j['id'],'title':j['title'],'kind':j['kind']}
        try:
            folder=root/'outputs/studio-jobs'/j['id']
            items=json.loads(j['artifacts'])
            sheets=[a for a in items if Path(a['path']).name=='sheet_rgba.png']
            if len(sheets)!=1:raise ValueError('Expected exactly one atlas')
            item=sheets[0];sheet=(folder/item['path']).resolve(strict=True)
            if not sheet.is_relative_to(folder.resolve()) or hashlib.sha256(sheet.read_bytes()).hexdigest()!=item['sha256']:raise ValueError('Atlas digest mismatch or invalid path')
            mp=sheet.parent/'manifest.json';man_item=next(a for a in items if (folder/a['path']).resolve()==mp)
            if hashlib.sha256(mp.read_bytes()).hexdigest()!=man_item['sha256']:raise ValueError('Manifest digest mismatch')
            m=json.loads(mp.read_text());w,h=m['frame_size'];cols=m['columns'];count=m['frame_count']
            a=np.array(Image.open(sheet).convert('RGBA'))
            if min(w,h,cols,count)<1 or cols*w!=a.shape[1] or ((count+cols-1)//cols)*h!=a.shape[0]:raise ValueError('Invalid atlas geometry')
            counts=[]
            for i in range(count):
                alpha=a[i//cols*h:(i//cols+1)*h,i%cols*w:(i%cols+1)*w,3]
                if not np.isin(alpha,[0,255]).all() or not alpha.any():raise ValueError('Invalid alpha or empty frame')
                _,_,stats,_=cv2.connectedComponentsWithStats((alpha>0).astype(np.uint8),8)
                areas=stats[1:,cv2.CC_STAT_AREA];counts.append(int(areas.sum()-areas.max()))
            row.update(status='CLEAN' if max(counts)==0 else 'INSPECT',frames=count,peak_detached_pixels=max(counts),affected_frames=[i for i,n in enumerate(counts) if n])
        except (OSError,ValueError,KeyError,TypeError,StopIteration) as e:row.update(status='ERROR',error=str(e))
        rows.append(row)
    return rows

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=Path.home()/'AIStudio');a=p.parse_args()
    rows=audit(a.root.resolve());print(json.dumps(rows,indent=2))
    raise SystemExit(1 if any(r['status']!='CLEAN' for r in rows) else 0)

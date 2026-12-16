"""Publish only the six owner-approved rear candidates. Preserve rollback and original references."""
from pathlib import Path
import sys,json,shutil,hashlib,datetime,os,sqlite3
import numpy as np
from PIL import Image
root=Path.home()/'AIStudio'; game=Path.home()/'dev/personal/the_third_interface'; g=game/'assets/art/characters/linda_r005_rig'
pairs={'idle_back.png':'6939e88029744eaca27d5bdc4c6ab00b','walk_back.png':'f3df0a14e48b47cf8d99ad2523ce3d4e','sit_back.png':'ff8e3675755d400bbfb920f2a3189852','seated_back.png':'2829e2eea7e246c38474f3a280a1f526','board/inspect_back.png':'27cf1fc34ff24bb7b0588706af68d5d9'}
reverse='d181ea0e3b23410081f7064170697cfa'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def folder(j):return root/'outputs/studio-jobs'/j
def encode(v):return json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=False)
c=sqlite3.connect(root/'.studio/studio.sqlite3');c.row_factory=sqlite3.Row
records={}
for j in [*pairs.values(),reverse]:
 r=c.execute('select * from studio_jobs where id=?',(j,)).fetchone();assert r['status']=='approved' and r['qa_status']=='PASS' and r['project_id']==1
 items=[]
 for p in sorted(folder(j).rglob('*')):
  assert not p.is_symlink()
  if p.is_file() and p.suffix.lower() in {'.png','.jpg','.jpeg','.gif','.webp','.mp4','.webm','.wav','.mp3','.flac','.ogg','.json'}:items.append({'path':str(p.relative_to(folder(j))),'sha256':sha(p),'bytes':p.stat().st_size})
 assert hashlib.sha256(encode(items).encode()).hexdigest()==r['artifact_digest'],j
 records[j]=dict(r)
c.close()
sources={}
for dest,j in pairs.items():
 files=list(folder(j).rglob('sheet_rgba.png'));assert len(files)==1;sources[dest]=files[0]
 assert Image.open(g/dest).size==Image.open(files[0]).size
def frames(p,n):
 a=np.array(Image.open(p).convert('RGBA'));cols=a.shape[1]//384
 return [a[i//cols*576:(i//cols+1)*576,i%cols*384:(i%cols+1)*384] for i in range(n)]
idle=frames(sources['idle_back.png'],1)[0];board=frames(sources['board/inspect_back.png'],24);sit=frames(sources['sit_back.png'],16);seated=frames(sources['seated_back.png'],12)
assert np.array_equal(idle,board[0]) and np.array_equal(idle,board[-1])
assert np.array_equal(idle,sit[0]) and np.array_equal(sit[-1],seated[0])
assert all(np.array_equal(a,b) for a,b in zip(sit[::-1],frames(folder(reverse)/'sheet_rgba.png',16)))
m=json.loads((root/'outputs/rigs-unified/linda/rear-continuity-r006/continuity-manifest.json').read_text())
for row in m['source_rows']:assert sha(Path(row['source']))==row['source_sha256'],'Game source changed: '+row['clip']
backup=root/'backups'/('linda-rear-promotion-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
docs=game/'docs/production/current_status.md'
targets=[*(g/d for d in pairs),g/'manifest.json',g/'board/manifest.json',g/'README.md',docs]
for p in targets:
 dest=backup/p.relative_to(game);dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dest)
protected={str(p.relative_to(g)):sha(p) for p in g.rglob('*.png') if str(p.relative_to(g)) not in pairs}
receipt={'revision':'rear-continuity-r006','board_revision':'r003','promoted_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'anchor':[192,521],'asset_root':str(g.relative_to(game)),'approval':'OWNER_APPROVED','files':{},'stand_up':{'method':'reverse sit_back','job_id':reverse,'artifact_digest':records[reverse]['artifact_digest']},'backup':str(backup)}
for rel,j in pairs.items():receipt['files'][rel]={'job_id':j,'artifact_digest':records[j]['artifact_digest'],'previous_sha256':sha(g/rel),'published_sha256':sha(sources[rel]),'reviewed_at':records[j]['reviewed_at']}
def write_atomic(p,data):
 tmp=p.with_name(p.name+'.promotion-tmp');tmp.write_bytes(data);os.replace(tmp,p)
def write_json(p,obj):write_atomic(p,(json.dumps(obj,indent=2)+'\n').encode())
newfiles=[]
try:
 for rel,src in sources.items():write_atomic(g/rel,src.read_bytes())
 ref=g/'originals/linda_back_r006.png';assert not ref.exists()
 write_atomic(ref,sources['idle_back.png'].read_bytes());newfiles.append(ref)
 main=json.loads((g/'manifest.json').read_text())
 main['status']='Owner-approved r005 locomotion, seating, restaurant and standing dialogue; rear continuity r006 and board gesture r003 promoted 2026-12-15'
 main['rear_continuity']={'revision':'r006','reference':'originals/linda_back_r006.png','reference_sha256':sha(ref),'bag_side':'screen-right in rear view','promotion_manifest':'rear_continuity_promotion.json'}
 main['board'].update({'method':'unified v1.1 weighted rear arm with two-bone IK-authored higher reach; physical pinning in close-up only','revision':'r003','status':'OWNER_APPROVED'})
 write_json(g/'manifest.json',main)
 bm=json.loads((g/'board/manifest.json').read_text());bm.update({'method':main['board']['method'],'revision':'r003','status':'OWNER_APPROVED','review_job_id':pairs['board/inspect_back.png'],'artifact_digest':records[pairs['board/inspect_back.png']]['artifact_digest'],'sheet_sha256':sha(g/'board/inspect_back.png')});bm.pop('peak_changed_pixels',None);write_json(g/'board/manifest.json',bm)
 p=g/'rear_continuity_promotion.json';assert not p.exists();write_json(p,receipt);newfiles.append(p)
 with (g/'README.md').open('a') as f:f.write('\n\n## Owner-approved rear continuity — 2026-12-15\nRear idle, walk, sit, seated idle, reverse stand and higher board reach are approved and promoted as one set. The rear bag is on screen-right, with x=192 registration unchanged. Board r003 is authored in unified v1.1; the five apartment playback candidates preserve mirrored r005 motion. See rear_continuity_promotion.json for exact reviewed artifact digests and rollback. The original r005 sources and generators are historical; do not regenerate over these approved rear exports using the uncorrected reference. Use originals/linda_back_r006.png for new rear authoring. Restaurant and other directions remain unchanged.\n')
 with docs.open('a') as f:f.write('\n\n### Linda rear-facing continuity — 15 December 2026\nOwner approved all six corrected playback candidates: rear idle, walk, sit-down, seated idle, reverse stand-up, and board inspection r003. Promoted together at existing runtime asset paths, preserving cell geometry, timing, ground anchor, board interaction and all other directions. New rear reference and hash-bound promotion receipt retained in Linda asset pack. No narrative or save changes.\n')
 assert all(sha(g/p)==h for p,h in protected.items())
 assert all(sha(g/p)==v['published_sha256'] for p,v in receipt['files'].items())
except BaseException:
 for p in targets:shutil.copy2(backup/p.relative_to(game),p)
 for p in newfiles:p.unlink(missing_ok=True)
 raise
print('Promoted 5 exact approved PNG atlases; 6 playback approvals; unchanged other PNGs:',len(protected))
print('Rollback:',backup)

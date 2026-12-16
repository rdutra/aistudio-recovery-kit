"""Local, hash-verified admission of already CPU-rendered rig migration candidates.
No approval inheritance or game publication. Legacy controller work is deferred
only after its replacement is registered for review.
"""
import json,hashlib,shutil,uuid,fcntl,tempfile,os
from pathlib import Path
from studio_jobs import Store,Submit,now,sha,encode
from rig_inputs import bundle
from pipeline_settings import target

ROOT=Path.home()/'AIStudio'
BATCH=ROOT/'outputs/rigs-unified/queue-migration-20261215'
RENDERS=ROOT/'outputs/rig-animations-queue-migration'
MOTIONS={'coworker_seated_listen':'idle_r002.json','coworker_walk_front':'clip.json','scientistfemale_standing_idle_front':'idle_r002.json','father_standing_smile':'clip.json','waiter_restaurant_serve':'clip.json'}

def admit(store,jid,filename,clip_path=None,render_root=None,title_override=None):
    path=Path(clip_path) if clip_path else BATCH/jid/filename
    clip,rig,cp,rp,deps=bundle(path,[ROOT/'outputs'])
    src=(Path(render_root) if render_root else RENDERS)/rig['character']/clip['id']/clip['revision']
    m=json.loads((src/'manifest.json').read_text())
    assert m['id']==jid and m['revision']==clip['revision'] and m['technical_status']=='PASS' and m['production_approval'] is False
    assert json.loads((src/'qc_report.json').read_text())['technical_status']=='PASS'
    for v in m['input_hashes']:
        assert sha(Path(v['original']))==v['sha256']==sha(src/v['snapshot'])
    assert {Path(v['original']).resolve() for v in m['input_hashes']}=={Path(v).resolve() for v in deps}
    for name,h in m['output_hashes'].items():assert sha(src/name)==h
    title=title_override or jid.replace('_',' ')+' · rig migration'
    with store.tx() as c:
        old=c.execute("select * from studio_jobs where title=? and kind='rig' and project_id=1",(title,)).fetchone()
        if old:
            assert old['status'] in ('review','approved','rejected')
            return store.public(old)
    j=store.submit(Submit(title=title,kind='rig',project_id=1,params={'clip_path':str(path)}))
    out=store.output_dir(j['id'])
    try:
        shutil.copytree(src,out/rig['character']/jid/clip['revision'])
        items,digest=store.inventory(j['id'])
        with store.tx() as c:
            assert store.row(c,j['id'])['status']=='queued'
            assert c.execute('select paused from studio_queue where id=1').fetchone()[0]
            t=now()
            c.execute("update studio_jobs set status='review',message=?,artifacts=?,artifact_digest=?,qa_status='PASS',updated_at=?,finished_at=? where id=?",('Locally rendered unified rig; source and output hashes verified; visual approval required',encode(items),digest,t,t,j['id']))
            store.event(c,j['id'],'verified_rig_render_import',str(src))
            store.event(c,j['id'],'review','Candidate ready; not published')
            return store.public(store.row(c,j['id']))
    except BaseException:
        shutil.rmtree(out,ignore_errors=True)
        store.cancel(j['id'])
        raise

def main():
    s=Store(ROOT,ROOT/'.studio');admitted={}
    for jid,filename in MOTIONS.items():
        j=admit(s,jid,filename);admitted[jid]={'job_id':j['id'],'clip_path':str(BATCH/jid/filename),'artifact_digest':j['artifact_digest'],'status':'REVIEW_REQUIRED','old_engine_retired':True}
        print(jid,j['id'],j['status'],flush=True)
    p=target(ROOT,s.state,1)
    with (p.parent/'pipeline-settings.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        m=json.loads(p.read_text());assert m['retry_policy']['rigged_animation_enabled']
        backup=p.with_name('production-manifest-pre-rig-migration-20261215.json')
        if not backup.exists():shutil.copy2(p,backup)
        migration=m.setdefault('rig_migration',{})
        for job in m['jobs']:
            jid=job['id']
            if jid in admitted:
                job['deferred']=True;job['deferral_reason']='Legacy video retired by owner-directed rig migration; replacement in Studio rig review: '+admitted[jid]['job_id'];migration[jid]=admitted[jid]
        with tempfile.NamedTemporaryFile('w',dir=p.parent,delete=False) as f:
            json.dump(m,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno());tmp=f.name
        os.chmod(tmp,p.stat().st_mode & 0o777);os.replace(tmp,p)
    print('Legacy migration mappings:',len(admitted))
if __name__=='__main__':main()

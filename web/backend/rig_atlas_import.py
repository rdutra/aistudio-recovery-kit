"""Local CLI-only import of existing game atlases into the digest-bound review ledger."""
import hashlib,json,subprocess,tempfile,shutil,uuid
from pathlib import Path
from studio_jobs import now,encode,sha

def register(store,project_id,title,path,count,fps,reverse=False,loop=False,authority=None,allow_shared_output=False):
    with store.tx() as c:
        roots,project=store.allowed_roots(c,project_id)
    if project is None:raise ValueError("A registered game project is required")
    path=Path(path).resolve(strict=True);project_root=Path(project['root']).resolve()
    shared=path.is_relative_to(store.root/'outputs')
    if path.suffix.lower()!='.png' or not (path.is_relative_to(project_root) or (allow_shared_output and shared and not authority)):raise ValueError("Source must be a project PNG or explicitly admitted shared candidate without inherited approval")
    identity={'source':str(path),'sha256':sha(path),'frames':count,'fps':fps,'reverse':reverse,'loop':loop}
    lineage=hashlib.sha256(encode([project_id,identity]).encode()).hexdigest()[:32]
    with store.tx() as c:
        old=c.execute("SELECT * FROM studio_jobs WHERE lineage=? AND kind='rig_import'",(lineage,)).fetchone()
        if old:return store.public(old)
    j=uuid.uuid4().hex;out=store.output_dir(j)
    try:
        with tempfile.TemporaryDirectory() as t:
            stage=Path(t)/'prepared'
            cmd=[str(store.root/'tools/sprite-processor/.venv/bin/python'),str(store.root/'tools/rig-animation/import_atlas_preview.py'),str(path),str(stage),str(count),str(fps)]
            if reverse:cmd.append('--reverse')
            if loop:cmd.append('--loop')
            subprocess.run(cmd,check=True,capture_output=True,timeout=60)
            if sha(path)!=identity['sha256'] or sha(stage/'source_atlas.png')!=identity['sha256']:raise ValueError("Source changed while importing")
            out.parent.mkdir(parents=True,exist_ok=True);shutil.copytree(stage,out)
        items,digest=store.inventory(j);t=now();status='approved' if authority else 'review'
        message='Existing rig atlas imported pixel-exactly; atlas QC only; '+('historical approval carried forward from game manifest.' if authority else 'awaiting owner review.')
        with store.tx() as c:
            c.execute("""INSERT INTO studio_jobs(id,lineage,attempt,project_id,project_name,title,kind,params,inputs,status,position,created_at,updated_at,finished_at,message,artifacts,artifact_digest,qa_status,review_notes,reviewed_at) VALUES(?,?,1,?,?,?,'rig_import',?, '[]',?,0,?,?,?,?,?,?,'PASS',?,?)""",(j,lineage,project_id,project['name'],title,encode(identity),status,t,t,t,message,encode(items),digest,authority,t if authority else None))
            store.event(c,j,'imported_atlas',encode(identity))
            if authority:store.event(c,j,'historical_approval',authority)
            else:store.event(c,j,'review',message)
            return store.public(store.row(c,j))
    except BaseException:
        shutil.rmtree(out,ignore_errors=True);raise

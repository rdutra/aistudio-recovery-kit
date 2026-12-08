"""Recover completed Phosphene output by verified job ID, without rendering again."""
import json,re,sys,shutil
from pathlib import Path
import generate_game_animation as ga
import recover_animation as recovery
from PIL import Image

def stage(revision, client=None):
    revision=Path(revision).resolve(); source=revision/'source'
    spec=recovery.read(source/'animation-spec.json')
    failure=recovery.read(source/'generation-failure.json')
    receipt=source/'phosphene-job-receipt.json'
    if receipt.exists():
        rec=recovery.read(receipt); jid=rec['job_id']
        if rec['prompt']!=ga.build_prompt(spec) or str(rec['seed'])!=str(spec['generation'].get('seed')):raise ValueError('Receipt mismatch')
    else:
        match=re.search(r'Timed out polling (j-[a-z0-9-]+)',failure['error'])
        if not match:raise ValueError('No durable job identity')
        jid=match.group(1)
    pc=ga._load_phosphene(); client=client or pc.PhospheneClient(timeout=20)
    state=client.status();job=next((j for j in state.get('history',[]) if j.get('id')==jid),None)
    if not job or job.get('status')!='done':raise ValueError('Server job is not confirmed complete')
    params=job['params'];g=spec['generation'];engine=g.get('engine','ltx')
    if params.get('engine')!=engine or str(params.get('seed'))!=str(g.get('seed')) or re.sub(r'<d>\[English\] |</d>','',params.get('prompt',''))!=ga.build_prompt(spec):raise ValueError('Server job does not match exact spec')
    for key,file in ([('start_image','start-prepared.png'),('end_image','end-prepared.png')] if engine=='h3' else [('image','start-prepared.png')]):
        provider=Path(params[key]); local=source/file
        if not provider.is_file() or ga._sha(provider)!=ga._sha(local):raise ValueError('Server conditioning image mismatch: '+key)
    prep=failure['starting_image'];path=job['output_path']
    video_dir=source/'generated-video';video_dir.mkdir(exist_ok=True)
    original=video_dir/'recovered-provider-original.mp4';video=video_dir/'recovered-video-only.mp4'
    if not original.exists():client.download(path,original)
    pc.validate(original)
    if Path(path).is_file() and ga._sha(original)!=ga._sha(Path(path)):raise ValueError('Provider output checksum mismatch')
    if not video.exists():shutil.copy2(original,video)
    probe,remuxed=pc.video_only_export(video)
    meta={'job_id':jid,'engine':'Hailuo H3' if engine=='h3' else 'LTX-2.5','provider':'Phosphene','mode':params['mode'],'prompt':params['prompt'],'seed':g.get('seed'),'server_output_path':path,'server_output_sha256':ga._sha(original),'render_elapsed_sec':job.get('elapsed_sec'),'ffprobe':probe,'video_stream_copied':remuxed,'audio_policy':'video_only_export','recovered_after_client_failure':True}
    stream=next(x for x in probe['streams'] if x['codec_type']=='video')
    cfg=ga.registered_processor_config(spec,video,source/'sprite-config.json',source,prep,stream)
    recovery.atomic_write(source/'phosphene-client-metadata.json',meta);recovery.atomic_write(source/'sprite-config.json',cfg)
    recovery.atomic_write(source/'server-recovery-receipt.json',{'job_id':jid,'source_sha256':ga._sha(original),'video_sha256':ga._sha(video),'production_approval':False})
    return jid

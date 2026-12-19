"""Static pose fallback through signed-in Codex built-in image generation.
No API key extraction, API fallback, arbitrary shell work or implicit approval.
"""
import json,hashlib,os,re,shutil,subprocess,tempfile,time
from pathlib import Path
VERSION='chatgpt-pose-v1'
class PoseFallbackError(RuntimeError):pass

def policy(m):return m.get('retry_policy',{}).get('chatgpt_pose_fallback',{})
def route(m,v,record):
 p=policy(m)
 if not p.get('enabled'):return None
 if v.get('status')=='POSE_FALLBACK_HOLD':
  # Recover only the exact pre-submission CLI syntax failure, within existing cap.
  trace=Path(v.get('folder') or '/nonexistent')/'chatgpt-image-trace.jsonl'
  try:no_submission=trace.read_text().strip()=='Reading prompt from stdin...\nNo prompt provided via stdin.'
  except OSError:no_submission=False
  return 'chatgpt_image' if no_submission and int(record.get('chatgpt_pose_attempts',0))<int(p.get('max_attempts_per_job',2)) else 'hold'
 if v.get('status') not in ('RESOURCE_WAIT','POSE_REVIEW_REQUIRED','BLOCKED'):return None
 if v.get('validation_pending'):return None
 memory=record.get('resource_waits',0)>=2 and ('FLUX' in str(v.get('reason','')) or v.get('pose_engine','').startswith('phosphene/'))
 failed=int(record.get('pose_visual_failures',0))+int(record.get('pose_generation_failures',0))>=2
 if not (memory or failed or record.get('chatgpt_pose_attempts',0)>0):return None
 return 'hold' if int(record.get('chatgpt_pose_attempts',0))>=int(p.get('max_attempts_per_job',2)) else 'chatgpt_image'
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def generate(folder,model='gpt-6.2-sol',timeout=300):
 from PIL import Image
 folder=Path(folder).resolve();ref=folder/'reference.png';req=json.loads((folder/'request.json').read_text());dest=folder/'candidate.png'
 if dest.exists():raise PoseFallbackError('Refusing to overwrite pose candidate')
 if digest(ref)!=req['reference_sha256']:raise PoseFallbackError('Pose reference checksum changed')
 if not (req['pose'].startswith('standing_') or req['pose'].startswith('seated_')):raise PoseFallbackError('Unsupported static pose')
 home=Path(os.environ.get('CODEX_HOME',str(Path.home()/'.codex'))).resolve();images=home/'generated_images';exe=shutil.which('codex')
 if not exe:raise PoseFallbackError('Codex CLI not installed')
 prompt='Use the built-in image_gen tool exactly once to generate ONE static full-body game sprite, using the attached approved reference. Do not use shell commands, API scripts, or any alternative generator. Preserve the character identity and flat illustration style. The entire body including feet must fit with generous margin. Use an opaque, uniform pure green RGB (0,255,0) background, not transparency. Fixed orthographic camera. No lettering, grid, extra views, or props beyond the request. Do not change the reference. Return the generated image path.\n\n'+(folder/'prompt.txt').read_text()
 direction=json.loads(os.environ.get('AISTUDIO_ART_DIRECTION','null'))
 if direction:
  prompt+='\n\nProject art direction ('+direction['name']+' · '+direction['revision']+'):\n'+direction['description']
 started=time.time();trace=folder/'chatgpt-image-trace.jsonl'
 with tempfile.TemporaryDirectory(prefix='aistudio-pose-') as td:
  cmd=[exe,'exec','--ephemeral','--skip-git-repo-check','--ignore-user-config','--sandbox','read-only','--enable','image_generation','-c','approval_policy="never"','-c','model_reasoning_effort="low"','--model',model,'--json','--image',str(ref),'--','-']
  try:
   with trace.open('w') as log:proc=subprocess.run(cmd,cwd=td,input=prompt,text=True,stdout=log,stderr=subprocess.STDOUT,timeout=timeout)
  except subprocess.TimeoutExpired as e:raise PoseFallbackError('ChatGPT image session timed out; preserve trace, no blind API retry') from e
 events=[]
 for line in trace.read_text(errors='replace').splitlines():
  try:events.append(json.loads(line))
  except ValueError:continue
 threads=[e.get('thread_id') for e in events if e.get('type')=='thread.started']
 if proc.returncode or len(threads)!=1 or not re.fullmatch(r'[0-9a-f-]{36}',str(threads[0])):raise PoseFallbackError('ChatGPT image generation failed; inspect trace')
 thread=images/threads[0];outputs=[p for p in thread.glob('*.png') if p.is_file() and not p.is_symlink() and p.stat().st_mtime>=started-2]
 if len(outputs)!=1:raise PoseFallbackError('Expected exactly one fresh built-in generated PNG; found '+str(len(outputs)))
 src=outputs[0];raw=folder/'chatgpt-original.png';shutil.copy2(src,raw)
 with Image.open(raw) as im:
  im.load();image=im.convert('RGB');w,h=image.size
  if min(w,h)<256 or max(w,h)>4096:raise PoseFallbackError('Unexpected generated image dimensions')
  # Registration expects a moderate source size. Preserve aspect, margins and the original.
  image.thumbnail((768,768),Image.Resampling.NEAREST);tmp=folder/'candidate.tmp.png';image.save(tmp);os.replace(tmp,dest)
 (folder/'chatgpt-image-receipt.json').write_text(json.dumps({'provider':'codex_builtin_image_gen','model':model,'thread_id':threads[0],'source':str(src),'original_sha256':digest(raw),'candidate_sha256':digest(dest),'reference_sha256':digest(ref),'original_size':[w,h],'candidate_size':list(image.size),'production_approval':False},indent=2)+'\n')
 return dest

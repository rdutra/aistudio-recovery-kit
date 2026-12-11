#!/usr/bin/env python3
"""Adopt owner-approved, game-baked proportions; no rendering or queue resume."""
import copy, datetime, fcntl, hashlib, json, os, shutil, sys
from pathlib import Path
import numpy as np
from PIL import Image
ROOT=Path(__file__).resolve().parents[2]
B=ROOT/'outputs/animation-inputs/flat-style-20261206'
D=B/'anthropos-production-20261206'
RUN=D/'unattended-v001'
GAME=Path.home()/'dev/personal/the_third_interface'
ART=GAME/'assets/art/characters/linda_proportions_r001'
OLD=B/'canonical-references/linda-r004'
NEW=B/'canonical-references/linda-r005'
PAIR=D/'manual-pose-candidates/linda-r005'
PROFILE=B/'terra-art-profile-v001/linda-profile-r005.json'
sys.path.insert(0,str(GAME/'tools'))
from build_linda_proportion_revision import correct_cell
sys.path.insert(0,str(ROOT/'tools/vision-validator'))
from project_context import load_profile
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text())
def write(p,d):
 p=Path(p);tmp=p.with_suffix(p.suffix+'.tmp');tmp.write_text(json.dumps(d,indent=2)+'\n');os.replace(tmp,p)
def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def check(p,palette):
 a=np.array(Image.open(p).convert('RGBA'));assert a.shape==(576,384,4) and np.isin(a[:,:,3],[0,255]).all()
 assert not np.any(a[a[:,:,3]==0,:3])
 assert set(map(tuple,a[a[:,:,3]>0,:3]))<=palette
 box=Image.fromarray(a).getbbox();assert box[3]==521
 return list(box)
def main():
 with (RUN/'control-command.lock').open('a') as control,(RUN/'controller.lock').open('a') as controller,(D/'owner-review.lock').open('a') as review:
  fcntl.flock(control,fcntl.LOCK_EX)
  fcntl.flock(controller,fcntl.LOCK_EX|fcntl.LOCK_NB)
  fcntl.flock(review,fcntl.LOCK_EX)
  m=read(D/'production-manifest.json');state=read(RUN/'status.json')
  assert state['jobs']['_controller']['status']=='FINISHED_CANDIDATES'
  assert m['character_design_revisions']['linda']=='r004'
  assert not any(p.exists() for p in (NEW,PAIR,PROFILE))
  source=read(ART/'manifest.json');assert source['status']=='OWNER_APPROVED_PROPORTIONS_ACTIVE'
  registration=read(OLD/'reference-manifest.json')
  oldpair=Path(registration['seated_pair']);pair=read(oldpair)
  ledgerpath=D/'manual-endpoints-v001/manual-endpoints.json';ledger=read(ledgerpath)
  assert all(ledger['endpoints'][k]['sha256']==e['sha256'] for k,e in pair['endpoints'].items())
  palette=set(map(tuple,read(OLD/'palette.json')['colors']))
  backup=D/'queue-model-backups'/('linda-r005-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S'));backup.mkdir()
  for p in (D/'production-manifest.json',RUN/'status.json',ledgerpath,Path(__file__).with_name('unattended_anthropos.py')):
   shutil.copy2(p,backup/p.name)
  NEW.mkdir();PAIR.mkdir()
  for n in ('palette.json','palette-swatches.png'):shutil.copy2(OLD/n,NEW/n)
  views={}
  for v,e in registration['views'].items():
   src=ART/'standing'/f'linda_{v}.png';assert sha(src)==source['standing'][v]['corrected_sha256']
   assert sha(e['path'])==source['standing'][v]['source_sha256']
   dest=NEW/src.name;shutil.copy2(src,dest)
   box=check(dest,palette);assert box[3]-box[1]==431
   views[v]={'path':str(dest),'sha256':sha(dest),'bbox':box,'source_path':str(src),'supersedes_sha256':e['sha256']}
  entries={}
  for k,e in pair['endpoints'].items():
   old=Path(e['path']);assert sha(old)==e['sha256']
   a=np.array(Image.open(old).convert('RGBA'));c=correct_cell(a,100,250,231,179)
   folder='linda_restaurant_waiting_idle_loop' if 'idle' in k else 'linda_restaurant_phone_lower_action'
   atlas=ART/folder/'sheet_rgba.png';assert sha(atlas)==source['animations'][folder]['corrected_sha256']
   assert np.array_equal(c,np.array(Image.open(atlas).convert('RGBA'))[:576,:384])
   dest=PAIR/old.name;Image.fromarray(c).save(dest)
   entries[k]={**e,'path':str(dest),'sha256':sha(dest),'bbox':check(dest,palette),'source_path':views['right']['path'],'source_sha256':views['right']['sha256'],'superseded_endpoint':str(old),'superseded_sha256':e['sha256'],'method':'Owner-approved proportion migration; same deterministic transform as live game atlas, exact first-frame pixel match. Ground and estimated hip unchanged.','status':'PROVISIONAL_ENDPOINT','production_approval':False}
  pairpath=PAIR/'pose-pair.json';write(pairpath,{'version':1,'character_design_revision':'r005','endpoints':entries,'production_approval':False,'authority':'Owner approved correction and requested migration to future generation'})
  preview=Image.new('RGB',(384*3,576*2),(55,58,65))
  for i,p in enumerate([views[v]['path'] for v in ('front','right','back','left')]+[entries[k]['path'] for k in sorted(entries)]):
   im=Image.open(p).convert('RGBA');preview.paste(im,((i%3)*384,(i//3)*576),im)
  preview.save(NEW/'registered-preview.png')
  regpath=NEW/'reference-manifest.json'
  write(regpath,{'character':'linda','revision':'r005','authority':'Owner-approved game-baked adult proportions, migration requested 2026-12-09','source':str(ART/'manifest.json'),'source_sha256':sha(ART/'manifest.json'),'scale':registration['scale'],'head_scale':0.8,'standing_height':431,'cell':[384,576],'ground':[192,521],'palette':str(NEW/'palette.json'),'palette_sha256':sha(NEW/'palette.json'),'views':views,'seated_pair':str(pairpath),'supersedes':str(OLD/'reference-manifest.json')})
  profile=read(B/'terra-art-profile-v001/linda-profile-r004.json')
  profile['id']='the-third-interface-linda-r005'
  profile['characters']['linda']=[{'path':e['path'],'sha256':e['sha256'],'role':'approved_character_reference','label':'Linda r005 corrected '+v} for v,e in views.items()]
  profile['palette'].update(path=str(NEW/'palette.json'),sha256=sha(NEW/'palette.json'),label='Linda r005 unchanged r004 color palette')
  for r in profile['shared_references']:
   if r['role']=='palette_reference':r.update(path=str(NEW/'palette-swatches.png'),sha256=sha(NEW/'palette-swatches.png'),label='Linda r005 unchanged palette')
  profile['character_notes']['linda']=profile['character_notes']['linda'].replace('r004','r005')+' Owner-approved adult proportion correction: head reduced locally by 20%; preserve exact smaller head/hair silhouette, unchanged torso, limbs, palette and planted soles. Standing reference height 431 px in 384x576 cell. Do not regress to oversized head.'
  write(PROFILE,profile);load_profile(PROFILE)
  for k,e in entries.items():
   ledger['endpoints'][k]={**e,'authority':'Owner-approved corrected proportions migrated to exact conditioning endpoints','approved_at':now(),'pair_sha256':sha(pairpath)}
   previous=state['jobs'][k]
   state['jobs'][k]={'status':'PROVISIONAL_ENDPOINT','path':e['path'],'hip':e['hip'],'manual_source':str(ledgerpath),'reason':'r005 exact corrected atlas endpoint; candidate conditioning only','updated':now(),'superseded_endpoint_state':previous}
  for key,value in [('character_profiles',str(PROFILE)),('character_reference_dirs',str(NEW)),('character_palettes',str(NEW/'palette.json')),('character_design_revisions','r005')]:m[key]['linda']=value
  for j in m['jobs']:
   if j.get('character')!='linda':continue
   j['character_design_revision']='r005'
   if j.get('kind')=='character_design':
    j.update(id='linda_canonical_design_r005',reference_sheet=str(NEW/'registered-preview.png'),registration=str(regpath),registration_note='Owner-approved corrected standing and seated references; historical r004 retained')
   if j['id'] in entries:
    j.update(superseded_manual_pose_pair=j['manual_pose_pair'],manual_pose_pair=str(pairpath),reference=views['right']['path'],status='PROVISIONAL_ENDPOINT',reason='Corrected r005 conditioning endpoints registered')
   if 'from_pose' in j:
    j['refresh_linda_canonical_inputs']=True
    if j['id'] in state['jobs']:
     state['jobs'][j['id']]['active_game_design_revision']='r005'
     state['jobs'][j['id']]['active_game_art_manifest']=str(ART/'manifest.json')
     state['jobs'][j['id']]['historical_render_design_revision']='r004'
   if 'motion_prompt' in j:j['motion_prompt']=j['motion_prompt'].replace('r004','r005')+' Match the approved smaller head and adult proportions; do not enlarge the head.'
  m['revision']+='-linda-proportions-r005'
  m['linda_proportion_migration']={'registration':str(regpath),'profile':str(PROFILE),'pair':str(pairpath),'game_art_manifest':str(ART/'manifest.json'),'backup':str(backup),'historical_reviews_preserved':True,'new_renders_requested':False}
  # Existing completed render states, review records, counters and defer flags stay unchanged.
  write(ledgerpath,ledger);write(RUN/'status.json',state);write(D/'production-manifest.json',m)
  print('r005 committed; original r004 history and budgets retained; rollback snapshot:',backup)
if __name__=='__main__':main()

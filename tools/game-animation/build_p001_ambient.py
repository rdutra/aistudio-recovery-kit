"""Build deterministic, isolated ambient overlay candidates. No GPU or game publication."""
from pathlib import Path
import argparse,json,math,random,hashlib
import numpy as np
import cv2
from PIL import Image,ImageDraw
W,H=1672,941
def write(p,d):p.write_text(json.dumps(d,indent=2)+'\n')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def im(p):return Image.open(p).convert('RGBA')
def component_boxes(mask,max_area=2500):
 n,l,stats,_=cv2.connectedComponentsWithStats(mask.astype(np.uint8),8)
 return [(int(x),int(y),int(w),int(h)) for x,y,w,h,a in stats[1:] if 2<=a<=max_area]
def build(job,source,dest):
 dest.mkdir(parents=True,exist_ok=False)
 jid=job['id'];rng=random.Random(1206);tracks=[];files=[];base=None;preview_base=None;source_files=[]
 def save(name,overlay,track):
  assert overlay.size==(W,H)
  p=dest/(name+'.png');overlay.save(p);files.append({'name':name,'path':str(p),'sha256':sha(p)})
  tracks.append({'texture':name+'.png',**track})
 def cut(src,box):
  overlay=Image.new('RGBA',(W,H));overlay.paste(src.crop(box),box[:2]);return overlay
 def load(name):
  p=source/name;source_files.append({'path':str(p),'sha256':sha(p)});return im(p)
 def curve(period,low,high,phase=0):
  return {'period_seconds':period,'low':low,'high':high,'phase':phase,'interpolation':'smooth_periodic_cosine'}
 if jid=='ambient_stars':
  base=load('00_window_dusk.png')
  for i,(x,y) in enumerate([(304,103),(340,160),(418,112),(461,176),(517,97),(581,155),(603,120)]):
   if base.getpixel((x,y))[3]==0:continue
   a=Image.new('RGBA',(W,H));d=ImageDraw.Draw(a);d.ellipse((x-1,y-1,x+1,y+1),fill=(202,212,225,105));save('star_%02d'%i,a,{'blend':'normal','placement':'above window dusk, below architecture','alpha_curve':curve(9+i*1.7,.2,.7,rng.random())})
 elif jid=='ambient_outside_lights':
  base=load('00_window_dusk.png');a=np.array(base);r,g,b,alpha=a.transpose(2,0,1)
  yy,xx=np.indices((H,W));mask=(alpha>0)&(r>145)&(g>95)&(r.astype(int)-b.astype(int)>40)&(yy>290)&(yy<430)
  for i,(x,y,w,h) in enumerate(component_boxes(mask,600)[:20]):
   if w<3 or h<2:continue
   o=Image.new('RGBA',(W,H));o.paste((36,48,72,105),(x,y,x+w,y+h));save('window_dim_%02d'%i,o,{'blend':'normal','placement':'above window dusk, below architecture','alpha_curve':curve(18+i*2.3,0,.55,rng.random())})
  mask=(alpha>0)&(r>170)&(r.astype(int)-g.astype(int)>65)&(r.astype(int)-b.astype(int)>40)&(yy>180)&(yy<345)
  for i,(x,y,w,h) in enumerate(component_boxes(mask,100)[:6]):
   o=Image.new('RGBA',(W,H));d=ImageDraw.Draw(o);d.ellipse((x-1,y-1,x+w,y+h),fill=(255,95,50,75));save('beacon_%02d'%i,o,{'blend':'add','placement':'above window dusk, below architecture','alpha_curve':curve(3.4+i*.8,.05,.7,rng.random())})
 elif jid in ('ambient_father_monitor','ambient_rear_monitor'):
  name='07a_father_screen_on.png' if jid=='ambient_father_monitor' else '04a_rear_screen_on.png';base=load(name)
  a=np.array(base);alpha=a[:,:,3];y,x=np.where(alpha>0);bbox=(int(x.min()),int(y.min()),int(x.max()+1),int(y.max()+1))
  save('screen',base,{'blend':'normal','placement':'replace only matching existing screen sprite texture; do not overlay duplicate','rgb_modulate_curve':curve(7.5,.97,1,0),'override':'disable during focused workspace'})
  # Overlay a single faint refresh strip; clip to exact existing alpha, no invented text.
  for k in range(8):
   row=round(bbox[1]+(bbox[3]-bbox[1]-2)*k/7)
   arr=np.zeros((H,W,4),np.uint8);arr[row:row+2,:,:3]=[155,180,208];arr[row:row+2,:,3]=(alpha[row:row+2,:].astype(float)*.06).astype(np.uint8)
   save('refresh_%02d'%k,Image.fromarray(arr),{'blend':'normal','placement':'above matching screen only','frame_index':k,'fps':1.5,'cycle':'forward; invisible at wrap'})
 elif jid=='ambient_server_leds':
  base=load('01_static_environment_unlit.png');a=np.array(base);r,g,b,alpha=a.transpose(2,0,1);yy,xx=np.indices((H,W))
  mask=(xx>1450)&(yy>230)&(yy<575)&(g>95)&(g.astype(int)-r.astype(int)>18)&(g.astype(int)-b.astype(int)>18)
  for i,(x,y,w,h) in enumerate(component_boxes(mask,100)[:30]):
   o=Image.new('RGBA',(W,H));d=ImageDraw.Draw(o);d.rectangle((x,y,x+w-1,y+h-1),fill=(129,186,72,85));save('led_%02d'%i,o,{'blend':'add','placement':'above static architecture only, behind furniture','alpha_curve':curve(4.5+i*.7,0,.45,rng.random())})
 elif jid=='ambient_lamp_power':
  for n in ['10_light_ceiling_left.png','11_light_ceiling_right.png','12_light_glass_office.png','13_light_cabinet_lamp.png','14_light_father_desk.png']:
   p=source/n;source_files.append({'path':str(p),'sha256':sha(p)});tracks.append({'existing_texture':str(p),'blend':'add','default_alpha':1,'preview_only_power_transition_seconds':1.5,'runtime':'constant unless authored story cue'})
 elif jid=='phone_prop_vibration':
  # Provisional hand-authored prop; position is only a layout candidate.
  base=load('08_father_desk_unlit.png');o=Image.new('RGBA',(W,H));d=ImageDraw.Draw(o)
  d.polygon([(833,608),(861,604),(875,612),(846,618)],fill=(38,41,49,255));d.polygon([(833,606),(860,602),(873,609),(846,615)],fill=(81,87,96,255));d.polygon([(838,606),(859,603),(869,609),(846,612)],fill=(44,50,60,255))
  save('phone_prop',o,{'blend':'normal','placement':'provisional foreground desk, verify clear of notebook and mug','position_keyframes_seconds':[[0,0],[.05,-2],[.1,2],[.15,-1],[.2,1],[.35,0]],'trigger':'once after controlled run starts'})
  o=Image.new('RGBA',(W,H));d=ImageDraw.Draw(o);d.ellipse((866,601,870,605),fill=(144,215,230,255));save('phone_unread_dot',o,{'blend':'normal','trigger':'show until final SMS sent'})
 elif jid in ('ambient_scene_fade','ambient_ui_motion'):
  tracks=[{'reuse':'existing Godot code and UI animation; validate illustrated routing','prompt':job['motion_prompt']}]
 else:raise ValueError(jid)
 if jid in ('ambient_stars','ambient_outside_lights','ambient_server_leds') and not files:raise ValueError('No valid source pixels found')
 # Evidence contact sheet uses only selected source + overlays. Actual scene composition remains unchanged.
 if base is not None:
  frames=[]
  for t in (0,2,4,6):
   f=base.copy()
   for rec,track in zip(files,tracks):
    a=im(Path(rec['path']))
    if 'frame_index' in track and track['frame_index']!=int(t*1.5)%8:continue
    if 'rgb_modulate_curve' in track:continue
    c=track.get('alpha_curve');k=(c['low']+(c['high']-c['low'])*(.5+.5*math.cos(2*math.pi*(t/c['period_seconds']+c['phase'])))) if c else 1
    a.putalpha(a.getchannel('A').point(lambda v:round(v*k)))
    f.alpha_composite(a)
   bg=Image.new('RGBA',(W,H),(31,36,45,255));bg.alpha_composite(f)
   frames.append(bg.convert('RGB').resize((836,470),Image.Resampling.LANCZOS))
  sheet=Image.new('RGB',(1672,940))
  for i,f in enumerate(frames):sheet.paste(f,(i%2*836,i//2*470))
  sheet.save(dest/'contact_sheet.png')
 result={'job':jid,'source_files':source_files,'files':files,'tracks':tracks,'canvas':[W,H],'prompt':job['motion_prompt'],'status':'CANDIDATE_REVIEW_REQUIRED','production_approval':False,'limitations':'Preview uses normal-alpha approximation for additive overlays. Curves are authored implementation data, not yet native Godot animation tracks. Phone geometry and layout are provisional.'}
 write(dest/'ambient-manifest.json',result);return result
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--manifest',type=Path,required=True);p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 for j in json.loads(a.manifest.read_text())['jobs']:
  if j.get('kind')!='ambient':continue
  d=a.output/j['id']
  if (d/'ambient-manifest.json').exists():continue
  try:r=build(j,a.source,d);print(j['id'],len(r['tracks']),flush=True)
  except Exception as e:print(j['id'],'BLOCKED',str(e),flush=True)

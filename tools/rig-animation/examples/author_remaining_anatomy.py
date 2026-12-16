from pathlib import Path
# Reuse the authoring functions without rerunning existing immutable revisions.
p=Path(__file__).with_name('author_standard_anatomy.py');exec(p.read_text().split("build('scientistfemale','front'")[0])
def frontal(x,y,v):
 for side,s in [('left',-1),('right',1)]:
  b=np.interp(y,[150,170,205,240,260,290,335],[24,32,34,37,40,40,40]);m=((x-192)*s>=b)&(y>=150)&(y<=335)
  yield side+'_arm',[side+'_upperarm',side+'_forearm',side+'_hand'],[[192+s*43,173],[192+s*51,246],[192+s*54,299]],m,2
  yield side+'_leg',[side+'_thigh',side+'_shin',side+'_foot'],[[192+s*21,365],[192+s*23,438],[192+s*24,501]],((x-192)*s>0)&(y>=378),1
def right(x,y,v):
 for name,ids,joints,mask,z in waiter(383-x,y,v):yield name,ids,[[383-j[0],j[1]] for j in joints],mask,z
for view,fn,head in [('front',frontal,[192,148]),('back',frontal,[192,148]),('right',right,[184,143])]:
 build('waiter',view,REF/'waiter-r002'/f'waiter_{view}.png',fn,head,'idle')
 d=BASE/'waiter'/f'standard-{view}-r001';p=d/'clip.json';c=json.loads(p.read_text())
 for k in c['keyframes']:
  u=math.sin(2*math.pi*k['frame']/24);k['bones']['head']['angle']=2.5*u
  for b in k['bones']:
   if b.endswith('forearm'):k['bones'][b]['angle']=(4 if 'left' in b else -4)*u
 c['keyframes'][-1]['bones']=c['keyframes'][0]['bones'];p.write_text(json.dumps(c,indent=2)+'\n')

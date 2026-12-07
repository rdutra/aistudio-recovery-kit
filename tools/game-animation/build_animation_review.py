#!/usr/bin/env python3
"""Build local P-001 GIF review using the original walking-family layout."""
from pathlib import Path
from html import escape
from urllib.parse import quote
import argparse,json,os,re,tempfile,hashlib
import queue_overview
ROOT=Path(__file__).resolve().parents[2]
DEFAULT=ROOT/'outputs/animation-inputs/flat-style-20261206'
def read(p):return json.loads(p.read_text())
def build(base=DEFAULT):
 base=Path(base).resolve();d=base/'anthropos-production-20261206';run=d/'unattended-v001'
 target=d/'animation-review.html';template=base/'comparison-20261206/walk-family-review.html'
 css=re.search(r'<style>(.*?)</style>',template.read_text(),re.S)[1]
 manifest=read(d/'production-manifest.json');state=read(run/'status.json')['jobs']
 human_file=d/'human-visual-reviews.json';human=read(human_file).get('reviews',{}) if human_file.exists() else {}
 def review_marker(jid,folder):
  p=folder/('family_manifest.json' if (folder/'family_manifest.json').is_file() else 'generation-manifest.json')
  return '<!--OWNER_REVIEW '+escape(jid)+' '+hashlib.sha256(p.read_bytes()).hexdigest()+'-->'
 def human_detail(jid,folder):
  r=human.get(jid,{})
  if not r:return ''
  state_r=read(run/'status.json').get('owner_reviews_processed',{})
  rid=hashlib.sha256(json.dumps([r['artifact'],r['manifest_sha256'],r['decision'],r.get('note','')],ensure_ascii=False).encode()).hexdigest()
  result=state_r.get(rid,{})
  text=r['decision']+' · '+(result.get('result') or 'Awaiting controller action')
  if r.get('artifact')!=str(folder):text+=' · previous revision '+Path(r['artifact']).name
  return '<p><small>'+escape(text)+': '+escape(r.get('note',''))+'</small></p>'
 def human_label(jid,folder):
  r=human.get(jid,{})
  if r.get('artifact')!=str(folder):return ''
  p=folder/('family_manifest.json' if (folder/'family_manifest.json').is_file() else 'generation-manifest.json')
  if p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==r.get('manifest_sha256'):return ' · Owner: '+r['decision']
  return ''

 out=['<!doctype html><meta charset="utf-8"><title>The Third Interface — H3 animation review</title><style>'+css+'</style>','<h1>The Third Interface — H3 animation review</h1><p>Review only. Native registered sprites at their manifest FPS. Source renders preserved. Refresh to see newly completed animations. No candidate is automatically production-approved.</p>']
 out.extend(['<!--QUEUE_OVERVIEW_START-->',queue_overview.html(d),'<!--QUEUE_OVERVIEW_END-->'])
 def url(p):
  p=Path(p);assert p.is_file(),str(p);return escape(quote(os.path.relpath(p,target.parent),safe='/'))
 def link(p,label):return '<a href="'+url(p)+'">'+escape(label)+'</a>' if p and Path(p).is_file() else ''
 def links(items):return ' · '.join(x for x in items if x)
 def card(label,preview,n,atlas,contact,extra=''):
  return '<article><h2>'+escape(label)+'</h2><img src="'+url(preview)+'"><p>'+str(n)+' frames</p>'+links([link(atlas,'RGBA atlas'),link(contact,'Contact sheet'),extra])+'</article>'
 def family(folder):
  f=read(folder/'family_manifest.json')
  out.append('<section>')
  for name,c in f['clips'].items():
   p=folder/name
   out.append(card(name,p/'preview.gif',c['frame_count'],p/'sheet_rgba.png',p/'contact_sheet.png'))
  out.append('</section><h2>Continuous sequence</h2><p>Playback contains start, three loop iterations, and stop, with shared poses displayed once.</p><img style="max-width:384px" src="'+url(folder/'sequence_preview.gif')+'"><p>'+links([link(folder/'family_manifest.json','Family manifest'),link(Path(f['source'])/'loop_selection.json','Loop report')])+'</p>')
 count=0;families=0
 for char in ('father','coworker','linda'):
  out.append('<h1>'+char.capitalize()+'</h1>')
  cards=[];family_items=[]
  for j in manifest['jobs']:
   jid=j['id']
   if j.get('character',jid.split('_')[0])!=char:continue
   v=state.get(jid,{});status=v.get('status','QUEUED')
   fam=Path(v['family']) if v.get('family') else None
   if fam and (fam/'family_manifest.json').is_file():
    family_items.append((jid,status,fam,v));continue
   if j.get('kind')=='existing_family':
    p=Path(j['family'])
    if (p/'family_manifest.json').is_file():family_items.append((jid,status,p,v));continue
   # Include latest completed revision even while a corrective render is running.
   rev=Path(v.get('revision',''))
   if not (rev/'generation-manifest.json').is_file():
    spec=Path(v.get('spec',''))
    if spec.is_file():
     s=read(spec);root=ROOT/'outputs/animations-anthropos-production-20261206'/char/s['id']
     matches=sorted(root.glob('r*/generation-manifest.json'))
     if matches:rev=matches[-1].parent
   if not (rev/'generation-manifest.json').is_file():continue
   g=read(rev/'generation-manifest.json');p=Path(g['sprite_revision']);a=read(p/'manifest.json')['animation'];aid=a['id']
   gif=p/(aid+'_preview.gif')
   if not gif.is_file():continue
   report=Path(v['report']) if v.get('report') else None
   extra=links([link(p/'manifest.json','Sprite manifest'),link(p/'loop_selection.json','Loop report'),link(report,'Terra report')])
   cards.append(card(jid.removeprefix(char+'_')+' — '+rev.name,gif,a['frame_count'],p/(aid+'_rgba.png'),p/'contact_sheet.png',extra).replace('</article>',human_detail(jid,rev)+review_marker(jid,rev)+'</article>').replace('</h2>','</h2><p>'+escape(status+human_label(jid,rev))+' · '+str(a['fps'])+' FPS · unsplit source clip</p>',1))
   count+=1
  if cards:out.extend(['<section>',*cards,'</section>'])
  for jid,status,p,v in family_items:
   out.append('<h2>'+escape(jid.removeprefix(char+'_'))+' — '+escape(status+human_label(jid,p))+'</h2>')
   family(p);out.append(human_detail(jid,p)+review_marker(jid,p));families+=1
  if not cards and not family_items:out.append('<p>No rendered candidates yet.</p>')
 for j in manifest['jobs']:
  if j.get('kind')=='native_mirror':
   out.append('<p>'+escape(j['id'])+' — Native mirrored reuse of '+escape(j['source_job'])+' (no separate render).</p>')
 # Atomic replace allows a browser refresh during controller writes.
 with tempfile.NamedTemporaryFile('w',dir=target.parent,prefix='.animation-review-',delete=False) as f:
  f.write('\n'.join(out)+'\n');tmp=f.name
 os.replace(tmp,target)
 print(f'{target}: {count} source clips, {families} families')
 return target
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--base',type=Path,default=DEFAULT);a=p.parse_args();build(a.base)

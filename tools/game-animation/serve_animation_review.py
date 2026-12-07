#!/usr/bin/env python3
"""LAN-only playback server; authenticated revision-bound review submissions."""
import argparse, hashlib, html, ipaddress, mimetypes, re, shutil, threading, secrets, hmac, os
from http.cookies import SimpleCookie
from urllib.parse import parse_qs
import owner_review
import pipeline_ctl
import queue_overview
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit
from build_animation_review import ROOT, DEFAULT
PAGE=DEFAULT/'anthropos-production-20261206/animation-review.html'
OUTPUTS=(ROOT/'outputs').resolve()
DATA=PAGE.parent
PIN_FILE=DATA/'unattended-v001/review-pin.txt'
class Review:
 def __init__(self,page=PAGE,outputs=OUTPUTS):
  self.page=page;self.outputs=outputs;self.lock=threading.Lock();self.version=None;self.assets={};self.body=b''
 def snapshot(self):
  with self.lock:
   s=self.page.stat();version=(s.st_ino,s.st_mtime_ns,s.st_size)
   if version!=self.version:
    assets={}
    def replace(m):
     val=html.unescape(m[2]);u=urlsplit(val)
     if u.scheme or u.netloc or u.query or u.fragment:return m[1]+'="#"'
     p=(self.page.parent/unquote(u.path)).resolve()
     if not p.is_relative_to(self.outputs) or p.suffix.lower() not in ('.gif','.png','.json') or not p.is_file():return m[1]+'="#"'
     key='/asset/'+hashlib.sha256(str(p).encode()).hexdigest()+p.suffix.lower()
     assets[key]=p
     return m[1]+'="'+key+'"'
    body=re.sub(r'\b(src|href)="([^"]*)"',replace,self.page.read_text()).encode()
    self.assets=assets;self.body=body;self.version=version
   return self.body,self.assets
class Handler(BaseHTTPRequestHandler):
 def authenticated(self):
  c=SimpleCookie()
  try:c.load(self.headers.get('Cookie',''));return 'review_session' in c and hmac.compare_digest(c['review_session'].value,self.server.session)
  except Exception:return False
 def redirect(self,cookie=None):
  self.send_response(303);self.send_header('Location','/')
  if cookie:self.send_header('Set-Cookie','review_session='+cookie+'; Path=/; HttpOnly; SameSite=Strict')
  self.end_headers()
 def do_POST(self):
  if ipaddress.ip_address(self.client_address[0]) not in self.server.network:self.send_error(403);return
  # Same-host origin, bounded request, and per-server CSRF session token.
  host=self.headers.get('Host','')
  origin=self.headers.get('Origin','')
  if host!=self.server.host or origin!='http://'+host:self.send_error(403);return
  if self.headers.get('Content-Type','').split(';')[0]!='application/x-www-form-urlencoded':self.send_error(415);return
  try:
   n=int(self.headers.get('Content-Length','0'))
   if not 0<n<=8192:raise ValueError()
   q=parse_qs(self.rfile.read(n).decode(),keep_blank_values=True,max_num_fields=8)
   get=lambda k:q.get(k,[''])[0]
  except (ValueError,UnicodeError):self.send_error(400);return
  if self.path=='/review-login':
   if not re.fullmatch(r'[0-9]{8}',get('pin')) or not hmac.compare_digest(get('pin'),self.server.pin):self.send_error(403,'Wrong review PIN');return
   self.redirect(self.server.session);return
  if self.path!='/review':self.send_error(404);return
  if not self.authenticated() or not re.fullmatch(r'[A-Za-z0-9_-]+',get('csrf')) or not hmac.compare_digest(get('csrf'),self.server.csrf) or not re.fullmatch(r'[0-9a-f]{64}',get('digest')):self.send_error(403);return
  try:
   owner_review.submit(DATA,get('job'),get('decision'),get('note'),expected_hash=get('digest'))
   from build_animation_review import build
   build(DEFAULT)
   if not pipeline_ctl.running(pipeline_ctl.RUN) and not (pipeline_ctl.RUN/'STOP').exists():pipeline_ctl.schedule(pipeline_ctl.RUN)
  except ValueError as exc:self.send_error(409,str(exc));return
  except Exception as exc:self.send_error(500,'Review saved or processing unavailable; refresh and check status');return
  self.redirect()
 def decorate(self,page):
  page=page.decode()
  try:page=re.sub(r"<!--QUEUE_OVERVIEW_START-->.*?<!--QUEUE_OVERVIEW_END-->",lambda m:queue_overview.html(DATA,live=True),page,flags=re.S)
  except Exception:pass
  if self.authenticated():
   def form(m):
    jid,digest=m.groups()
    return '<form method="post" action="/review"><input type="hidden" name="job" value="'+jid+'"><input type="hidden" name="digest" value="'+digest+'"><input type="hidden" name="csrf" value="'+self.server.csrf+'"><label>Review note <textarea name="note" maxlength="1800" rows="2" style="width:95%;box-sizing:border-box"></textarea></label><p><button name="decision" value="VISUAL_APPROVED">Approve</button> <button name="decision" value="VISUAL_REJECTED">Reject &amp; correct</button></p></form>'
   page=page.replace('<h1>The Third Interface','<p>Owner review enabled. Reject with a specific correction; approve to advance technical validation.</p><h1>The Third Interface',1)
   return re.sub(r'<!--OWNER_REVIEW ([a-z0-9_]+) ([0-9a-f]{64})-->',form,page).encode()
  return page.replace('<h1>The Third Interface','<form method="post" action="/review-login"><label>Owner review PIN <input name="pin" type="password" inputmode="numeric" required></label> <button>Enable review</button></form><h1>The Third Interface',1).encode()
 def do_GET(self):self.send_review(True)
 def do_HEAD(self):self.send_review(False)
 def send_review(self,body):
  if ipaddress.ip_address(self.client_address[0]) not in self.server.network:
   self.send_error(403);return
  path=urlsplit(self.path).path
  try:page,assets=self.server.review.snapshot()
  except OSError:self.send_error(503,'Review not available');return
  f=None
  if path in ('/','/animation-review.html'):
   data=self.decorate(page);kind='text/html; charset=utf-8';size=len(data)
  elif path in assets:
   p=assets[path]
   if p.resolve()!=p or not p.is_relative_to(self.server.review.outputs):
    self.send_error(404);return
   try:f=p.open('rb');size=p.stat().st_size
   except OSError:self.send_error(404);return
   kind=mimetypes.guess_type(p.name)[0] or 'application/octet-stream'
  else:self.send_error(404);return
  try:
   self.send_response(200);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(size))
   self.send_header('Cache-Control','no-store' if path in ('/','/animation-review.html') else 'no-cache');self.send_header('X-Content-Type-Options','nosniff')
   self.send_header('Content-Security-Policy',"default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
   self.end_headers()
   if body:
    if f:shutil.copyfileobj(f,self.wfile)
    else:self.wfile.write(data)
  except (BrokenPipeError,ConnectionResetError):pass
  finally:
   if f:f.close()
def main():
 p=argparse.ArgumentParser();p.add_argument('--bind',required=True);p.add_argument('--network',required=True);p.add_argument('--port',type=int,default=8765);a=p.parse_args()
 net=ipaddress.ip_network(a.network);assert ipaddress.ip_address(a.bind) in net and net.is_private
 if not PIN_FILE.exists():
  fd=os.open(str(PIN_FILE),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(fd,'w') as f:f.write(f'{secrets.randbelow(100000000):08d}\n')
 server=ThreadingHTTPServer((a.bind,a.port),Handler);server.daemon_threads=True;server.network=net;server.review=Review()
 server.pin=PIN_FILE.read_text().strip();server.session=secrets.token_urlsafe(32);server.csrf=secrets.token_urlsafe(32);server.host=f'{a.bind}:{a.port}'
 print('Review: http://%s:%d/ LAN %s'%(a.bind,a.port,net),flush=True)
 server.serve_forever()
if __name__=='__main__':main()

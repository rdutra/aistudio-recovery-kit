import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from fastapi.testclient import TestClient
import app
from studio_jobs import Store
class RigReviewFiltersTests(unittest.TestCase):
 def setUp(self):
  t=TemporaryDirectory();self.addCleanup(t.cleanup);r=Path(t.name);self.store=Store(r,r/'state')
  p=patch.multiple(app,ROOT=r,STATE=r/'state',OUTPUTS=r/'outputs');p.start();self.addCleanup(p.stop)
  self.client=TestClient(app.app,base_url='http://localhost');self.addCleanup(self.client.close)
  with self.store.tx() as c:
   rows=[('old-review','rig','review',1,'2020'),('new-review','rig','review',1,'2026'),('import-review','rig_import','review',1,'2025'),('approved','rig','approved',1,'2026'),('rejected','rig','rejected',1,'2026'),('superseded','rig','superseded',1,'2026'),('queued','rig','queued',1,'2026'),('shared-review','rig','review',None,'2026'),('other-project','rig','review',2,'2026'),('other-kind','image','review',1,'2026')]
   rows.extend((f'legacy-{i}','production','completed',1,'2027') for i in range(220))
   for j,k,s,pid,t in rows:c.execute('insert into studio_jobs(id,lineage,attempt,project_id,title,kind,params,inputs,status,position,created_at,updated_at) values(?,?,1,?,?,?,\'{}\',\'[]\',?,0,?,?)',(j,j,pid,j,k,s,t,t))
 def get(self,**kw):
  r=self.client.get('/api/rig-editor/reviews',params=kw);self.assertEqual(r.status_code,200,r.text);return r.json()
 def test_default_not_limited_by_generic_history(self):
  d=self.get(project_id=1);self.assertEqual([j['id'] for j in d['jobs']],['new-review','import-review','old-review'])
  self.assertEqual(d['counts'],{'review':3,'approved':1,'rejected':1,'superseded':1,'in_progress':1,'all':7})
 def test_filters_and_scope(self):
  for status,j in [('approved','approved'),('rejected','rejected'),('superseded','superseded'),('in_progress','queued')]:
   self.assertEqual([x['id'] for x in self.get(project_id=1,status=status)['jobs']],[j])
  self.assertEqual(len(self.get(project_id=1,status='all')['jobs']),7)
  self.assertEqual(len(self.get()['jobs']),5)
  self.assertEqual(self.client.get('/api/rig-editor/reviews?status=bad').status_code,422)
 def test_review_disappears_after_decision(self):
  with self.store.tx() as c:c.execute("update studio_jobs set status='approved' where id='new-review'")
  self.assertEqual([j['id'] for j in self.get(project_id=1)['jobs']],['import-review','old-review'])
  self.assertEqual(self.get(project_id=1)['counts']['approved'],2)

import tempfile,unittest,subprocess
from pathlib import Path
from studio_jobs import Store,Review
from rig_atlas_import import register
from fastapi import HTTPException
ROOT=Path(__file__).resolve().parents[2]
class AtlasImportTests(unittest.TestCase):
 def test_import_review_idempotency_and_retry_guard(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp).resolve();(root/'tools').symlink_to(ROOT/'tools',target_is_directory=True);game=root/'game';game.mkdir();store=Store(root,root/'.studio')
   with store.tx() as c:c.execute("insert into projects(id,name,root,created_at) values(1,'Game',?,'test')",(str(game),))
   p=game/'atlas.png'
   subprocess.run([str(ROOT/'tools/sprite-processor/.venv/bin/python'),'-c',"from PIL import Image; import sys; a=Image.new('RGBA',(768,576));a.paste((100,50,20,255),(10,10,30,40));a.paste((100,50,20,255),(400,10,420,40));a.save(sys.argv[1])",str(p)],check=True)
   r=register(store,1,'Motion',p,2,12);self.assertEqual(r['status'],'review');self.assertEqual(r['qa_status'],'PASS')
   self.assertEqual(register(store,1,'Motion',p,2,12)['id'],r['id'])
   other=register(store,1,'Reverse',p,2,12,True);self.assertNotEqual(other['id'],r['id'])
   store.review(r['id'],Review(decision='reject',artifact_digest=r['artifact_digest'],notes='test'))
   with self.assertRaises(HTTPException):store.retry(r['id'])
   store.review(other['id'],Review(decision='approve',artifact_digest=other['artifact_digest']));self.assertEqual(store.get(other['id'])['status'],'approved')

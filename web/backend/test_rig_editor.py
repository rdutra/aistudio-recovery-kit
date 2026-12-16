import json,unittest,subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from studio_jobs import Store
import rig_editor
ROOT=Path(__file__).resolve().parents[2]
class RigEditorTests(unittest.TestCase):
 def setUp(self):
  self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.store=Store(self.root,self.root/'.studio');self.demo=self.root/'outputs/demo'
  (self.root/'tools').symlink_to(ROOT/'tools',target_is_directory=True)
  subprocess.run([str(ROOT/'tools/sprite-processor/.venv/bin/python'),str(ROOT/'tools/rig-animation/examples/create_synthetic_demo.py'),str(self.demo)],check=True,capture_output=True)
 def test_catalog_save_submit_and_stale_source(self):
  source=self.demo/'clip.json';self.assertEqual(len(rig_editor.catalog(self.store,None)),1)
  d=rig_editor.load(self.store,None,str(source));before=source.read_bytes()
  result=rig_editor.save(self.store,None,str(source),d['source_digest'],{'id':'new_motion'},'New motion',True)
  self.assertEqual(result['job']['kind'],'rig');self.assertEqual(result['job']['status'],'queued');self.assertEqual(source.read_bytes(),before)
  self.assertTrue(Path(result['path']).is_file());self.assertEqual(len(rig_editor.catalog(self.store,None)),2)
  with self.assertRaisesRegex(ValueError,'Source changed'):rig_editor.save(self.store,None,str(source),'0'*64,{},'Test',False)
  with self.assertRaisesRegex(ValueError,'Unsupported'):rig_editor.save(self.store,None,str(source),d['source_digest'],{'rig':'/etc/passwd'},'Test',False)
 def test_invalid_keyframes(self):
  source=self.demo/'clip.json';d=rig_editor.load(self.store,None,str(source))
  with self.assertRaises(ValueError):rig_editor.save(self.store,None,str(source),d['source_digest'],{'keyframes':[]},'Test',False)
 def test_catalog_tracks_exact_revision_and_latest(self):
  source=self.demo/'clip.json';d=rig_editor.load(self.store,None,str(source));result=rig_editor.save(self.store,None,str(source),d['source_digest'],{},'Same motion new revision',True)
  items=rig_editor.catalog(self.store,None);self.assertEqual(len(items),2)
  latest=next(i for i in items if i['latest']);self.assertEqual(latest['path'],result['path']);self.assertEqual(latest['status'],'queued')
  old=next(i for i in items if not i['latest']);self.assertEqual(old['status'],'needs_rendering')
  # Changed source bytes must not inherit a previous render/approval.
  clip=Path(result['path']);c=json.loads(clip.read_text());c['fps']=c['fps']+1;clip.write_text(json.dumps(c))
  latest=next(i for i in rig_editor.catalog(self.store,None) if i['latest']);self.assertEqual(latest['status'],'needs_rendering')
 def test_queue_saved_exact_revision(self):
  source=self.demo/'clip.json';d=rig_editor.load(self.store,None,str(source))
  before=source.read_bytes()
  first=rig_editor.queue_saved(self.store,None,str(source),d['source_digest'],'Walk')
  self.assertFalse(first['existing']);self.assertEqual(first['job']['status'],'queued')
  second=rig_editor.queue_saved(self.store,None,str(source),d['source_digest'],'Walk')
  self.assertTrue(second['existing']);self.assertEqual(first['job']['id'],second['job']['id'])
  self.assertEqual(source.read_bytes(),before);self.assertEqual(len(rig_editor.catalog(self.store,None)),1)
  with self.assertRaisesRegex(ValueError,'Source changed'):rig_editor.queue_saved(self.store,None,str(source),'0'*64,'Walk')

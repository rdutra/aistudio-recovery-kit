import sys,unittest
from pathlib import Path
import numpy as np
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),str(Path(__file__).resolve().parents[2]/'sprite-processor')]
import finalize_registered_motion as f
class FinalizerTests(unittest.TestCase):
 def test_strategy(self):
  for action,mode in [('idle','canonical_loop'),('seated_typing','canonical_loop'),('walking','gait'),('talking_gesturing','one_shot'),('object_interaction','one_shot')]:
   self.assertEqual(f.route({'action':action,'loop_behavior':'loop'}),mode)
  self.assertEqual(f.route({'action':'walking','loop_behavior':'one_shot'}),'one_shot')
 def test_exact_both_ends_without_intermediate_mask_changes(self):
  pal=[[30,40,50],[31,41,51]];a=np.zeros((32,32,4),np.uint8);a[5:25,8:24]=[30,40,50,255];b=a.copy();b[5:25,8:24,:3]=pal[1]
  fs=[b.copy() for _ in range(9)]
  fixed,r=f.lock_ends(fs,a,a,pal)
  self.assertTrue(np.array_equal(fixed[0],a) and np.array_equal(fixed[-1],a))
  self.assertTrue(all(np.array_equal(x[:,:,3],y[:,:,3]) for x,y in zip(fs,fixed)))
  self.assertTrue(np.array_equal(fs[0],b))
 def test_bad_endpoint_is_not_snapped(self):
  a=np.zeros((32,32,4),np.uint8);a[5:25,8:24]=[30,40,50,255];b=np.roll(a,15,axis=1)
  with self.assertRaisesRegex(ValueError,'Incompatible canonical'):
   f.lock_ends([a.copy() for _ in range(8)],a,b,[[30,40,50]])
 def test_export_idempotent_and_rejects_tampered_terminal(self):
  import tempfile,json
  from PIL import Image
  from hashlib import sha256
  with tempfile.TemporaryDirectory() as tmp:
   rev=Path(tmp);sprite=rev/'sprite';sprite.mkdir()
   a=np.zeros((32,32,4),np.uint8);a[5:25,8:24]=[30,40,50,255]
   pose=rev/'pose.png';Image.fromarray(a).save(pose)
   sheet=Image.new('RGBA',(32*8,32))
   for i in range(8):sheet.paste(Image.fromarray(a),(i*32,0))
   sheet.save(sprite/'idle_rgba.png')
   m={'animation':{'id':'idle','cell_size':[32,32],'columns':8,'fps':12,'frame_count':8,'frames':[{'source_index':i} for i in range(8)]},'palette':{'version':'test','colors':[[30,40,50]]},'transform':{'cell_anchor_px':[16,25]}}
   (sprite/'manifest.json').write_text(json.dumps(m))
   qa=rev/'qa.json';qa.write_text(json.dumps({'checks':[]}))
   (rev/'generation-manifest.json').write_text(json.dumps({'sprite_revision':str(sprite),'qa_report':str(qa)}))
   spec={'starting_image':str(pose),'end_image':str(pose),'action':'idle','loop_behavior':'loop'}
   dest=f.finalize(rev,spec,lambda c,n:False);report=f.verify(dest)
   self.assertEqual(report['clips']['idle_loop']['frame_count'],7)
   self.assertEqual(f.finalize(rev,spec,lambda c,n:False),dest)
   self.assertFalse(report['production_approval'])
   Image.fromarray(np.roll(a,1,axis=1)).save(dest/'terminal_pose.png')
   with self.assertRaisesRegex(ValueError,'Actual loop handoff'):f.verify(dest)
 def test_bounded_tail_trim_preserves_main_action(self):
  pal=[[30,40,50]]
  a=np.zeros((32,32,4),np.uint8);a[5:25,8:24]=[30,40,50,255]
  b=np.roll(a,12,axis=1)
  frames=[a.copy() for _ in range(13)]+[b.copy() for _ in range(3)]
  frames[5]=np.roll(a,2,axis=1)
  fixed,indices,report=f.recover_ends(frames,a,a,pal,'one_shot')
  self.assertEqual(report['strategy'],'trimmed_return')
  self.assertEqual(indices,list(range(13)))
  self.assertTrue(np.array_equal(fixed[5],frames[5]))
  self.assertTrue(np.array_equal(fixed[-1],a))
  # No trimming of distinct-pose actions.
  with self.assertRaises(ValueError):f.recover_ends([a.copy() for _ in range(16)],a,b,pal,'one_shot')
 def test_gait_alternate_requires_strong_recurrence_and_seam(self):
  a=np.zeros((32,32,4),np.uint8);a[5:25,8:24]=[30,40,50,255]
  frames=[np.roll(a,i%4,axis=1) for i in range(16)]
  candidate={'start':4,'end_exclusive':12,'score':.7,'seam_ratio':1.0}
  result=list(f.gait_options(frames,[candidate],lambda c,n:False))
  self.assertEqual(result[0][1]['selection'],'strong_absolute_recurrence')
  self.assertFalse(list(f.gait_options(frames,[{**candidate,'seam_ratio':2.0}],lambda c,n:False)))
  self.assertFalse(list(f.gait_options(frames,[{**candidate,'end_exclusive':13}],lambda c,n:False)))

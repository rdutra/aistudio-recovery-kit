import unittest,tempfile,sys
from pathlib import Path
from PIL import Image,ImageDraw
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import generate_game_animation as ga
class RegisteredKeyframeTests(unittest.TestCase):
 def test_sit_stand_scale_and_anchor_preserved(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d)
   for name,box in [('sit',(10,30,23,59)),('stand',(10,5,23,59))]:
    im=Image.new('RGBA',(64,64));ImageDraw.Draw(im).rectangle(box,fill=(200,50,30,255));im.save(root/(name+'.png'))
   spec={'starting_image':'sit.png','end_image':'stand.png','output_requirements':{'frame_size':[64,64],'anchor':{'px':[32,60]}}}
   a,b,ma,mb=ga.prepare_keyframe_images(spec,root,(128,128))
   self.assertEqual(ma['prepared_anchor_px'],mb['prepared_anchor_px']);self.assertEqual(ma['subject_scale'],1)
   self.assertEqual(sum(p==(200,50,30) for p in a.getdata()),14*30)
   self.assertEqual(sum(p==(200,50,30) for p in b.getdata()),14*55)

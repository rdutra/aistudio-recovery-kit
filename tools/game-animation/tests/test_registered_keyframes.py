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

 def test_portrait_draft_selection_preserves_native_pixels_and_duration(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d)
   for name,box in [('start',(80,50,280,520)),('end',(90,60,290,520))]:
    im=Image.new('RGBA',(384,576));ImageDraw.Draw(im).rectangle(box,fill=(200,50,30,255));im.save(root/(name+'.png'))
   spec={'starting_image':'start.png','end_image':'end.png','duration_seconds':3,'output_requirements':{'frame_size':[384,576],'anchor':{'px':[192,521]}}}
   tiers=[{'quality':q,'length':l,'width':w,'height':h,'frames':73 if l=='3s' else 124,'available':True} for q,w,h in [('draft',640,384),('standard',768,448),('high',1024,576)] for l in ('3s','5s')]
   caps={'available':True,'idle':True,'h3':{'available':True,'installed':True,'keyframes':True,'modes':['keyframe'],'tiers':tiers}}
   selection=ga.shortest_h3_preset(spec,caps,root);self.assertEqual(selection,{'h3_quality':'draft','h3_length':'3s','h3_orientation':'portrait'})
   a,b,ma,mb=ga.prepare_keyframe_images(spec,root,(384,640));self.assertEqual(ma['subject_scale'],1);self.assertEqual(ma['prepared_anchor_px'],mb['prepared_anchor_px'])
   self.assertEqual(sum(px==(200,50,30) for px in a.getdata()),201*471)
   ga.check_capability(caps,{**spec,'generation':{'engine':'h3',**selection}},(384,640))
   with self.assertRaises(ga.AnimationError):ga.check_capability(caps,{**spec,'generation':{'engine':'h3',**selection}},(640,384))
   self.assertEqual(ga.shortest_h3_preset(spec,caps,root,min_quality='standard')['h3_quality'],'standard')
   self.assertEqual(ga.shortest_h3_preset({**spec,'duration_seconds':4},caps,root)['h3_length'],'5s')
   for t in tiers:
    if t['quality']=='draft':t['available']=False
   self.assertEqual(ga.shortest_h3_preset(spec,caps,root)['h3_quality'],'standard')

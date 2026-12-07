import sys,unittest
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import sprite_processor as sp
from loop_selection import rank_cycles
class RegressionTests(unittest.TestCase):
 def test_upscaled_delivery(self):
  c={'anchor':{'source_image_px':[512,544],'source_image_size_px':[1024,576]}}
  g=sp.resolve_source_geometry(c,(1280,720))
  self.assertEqual(g['scale_multiplier'],.8);self.assertEqual(g['source_anchor_px'],[640,680])
 def test_letterbox_mapping(self):
  c={'anchor':{'source_image_px':[512,544],'source_image_size_px':[1024,576]},'source_crop':{'x':0,'y':40,'width':1280,'height':720}}
  self.assertEqual(sp.resolve_source_geometry(c,(1280,800))['source_anchor_px'],[640,680])
 def test_mismatch_fails(self):
  with self.assertRaises(sp.ProcessingError):sp.resolve_source_geometry({'anchor':{'source_image_px':[512,544],'source_image_size_px':[1024,576]}},(1024,720))
 def test_screen_hole_and_olive(self):
  a=np.full((40,40,3),(0,220,0),np.uint8);a[8:32,8:32]=(77,91,39);a[16:24,16:24]=(0,220,0);a[10:14,10:14]=(25,85,32)
  c={'chroma_rgb':[0,255,0],'matte':dict(method='screen_v2',min_green=135,green_excess=45,exact_color_distance=8,min_component_area=4,thin_feature_span=8,spill_excess=30,spill_limit=12)}
  rgb,alpha=sp.matte(a,c);self.assertEqual(alpha[20,20],0);self.assertEqual(alpha[9,9],255);self.assertEqual(tuple(rgb[11,11]),(25,85,32))
 def test_cycle_ranking_excludes_stationary(self):
  still=np.zeros((48,48,4),np.uint8);still[8:40,10:20]=(80,40,20,255)
  self.assertEqual(rank_cycles([still]*32,12,{}),[])
  seq=[]
  for i in range(32):
   a=np.zeros_like(still);x=12+int(round(5*np.sin(i*np.pi/4)));a[8:40,x:x+10]=(80,40,20,255);seq.append(a)
  r=rank_cycles(seq,12,{'min_seconds':.6,'max_seconds':.8});self.assertTrue(r);self.assertEqual(r[0]['end_exclusive']-r[0]['start'],8)

import sys,tempfile,json,unittest
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import temporal_evidence as t

class TemporalTests(unittest.TestCase):
 def test_all_frames_ordered_and_metrics(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);a=np.zeros((32,32,4),np.uint8);a[4:20,8:20]=[20,40,60,255];frames=[np.roll(a,i%3,axis=1) for i in range(13)]
   assets,summary=t.frame_evidence(frames,12,p,'idle',True);self.assertEqual(len(assets),2);self.assertEqual(summary['frame_count'],13);self.assertEqual(summary['repeat_seam']['silhouette_iou'],1);self.assertLess(summary['min_adjacent_silhouette_iou'],1);self.assertEqual(Image.open(assets[0]['path']).size,(96,168));self.assertEqual([x['frame'] for x in json.loads((p/'idle-metrics.json').read_text())['frames']],list(range(13)))
 def test_empty_foreground_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   with self.assertRaises(ValueError):t.frame_evidence([np.zeros((32,32,4),np.uint8)],12,Path(d),'bad')

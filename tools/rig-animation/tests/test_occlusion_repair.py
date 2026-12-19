import sys
import unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from occlusion_repair import complete_torso

class OcclusionRepairTests(unittest.TestCase):
    def test_repair_only_known_covered_pixels_preserves_palette(self):
        tile=np.zeros((40,40,4),np.uint8)
        tile[5:35,8:32]=[60,46,40,255]
        tile[8:29,18:28]=0
        covered=np.zeros((40,40),bool)
        covered[8:29,18:28]=True
        covered[:5,:]=True
        result=complete_torso(tile,covered)
        self.assertTrue(np.array_equal(result[tile[:,:,3]>0],tile[tile[:,:,3]>0]))
        added=(result[:,:,3]>0)&(tile[:,:,3]==0)
        self.assertEqual(added.sum(),210)
        self.assertTrue(np.all(covered[added]))
        self.assertTrue(np.all(result[added]==[60,46,40,255]))
        self.assertFalse(np.any(result[:5]))
    def test_uncovered_transparency_is_not_filled(self):
        tile=np.zeros((30,30,4),np.uint8)
        tile[2:28,5:25]=[40,50,60,255]
        tile[7:23,12:15]=0
        self.assertTrue(np.array_equal(tile,complete_torso(tile,np.zeros((30,30),bool))))

if __name__=="__main__":unittest.main()

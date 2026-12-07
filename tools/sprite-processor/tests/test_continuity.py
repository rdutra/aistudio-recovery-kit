import unittest,sys
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from continuity import fit_transform, reconcile
from sprite_processor import map_palette

class ContinuityTests(unittest.TestCase):
    def test_actual_resolution_registration(self):
        r=np.zeros((48,48,4),np.uint8);r[12:36,14:30]=[80,80,80,255]
        src=np.repeat(np.repeat(r,2,axis=0),2,axis=1)
        fit=fit_transform(src,r,[24,40]);self.assertGreater(fit['silhouette_iou'],.95);self.assertAlmostEqual(fit['scale'],.5,delta=.03)
    def test_exact_handoff_palette_and_motion_preserved(self):
        r=np.zeros((24,24,4),np.uint8);r[4:20,6:18]=[80,80,80,255]
        frames=[];pal=[(80,80,80),(90,90,90),(100,100,100)]
        for i in range(17):
            a=r.copy();a[a[:,:,3]>0,:3]=100
            if 3<=i<=12:a[4:8,18:19]=[100,100,100,255]
            frames.append(a)
        result,report=reconcile(frames,r,pal,map_palette,3,True)
        self.assertEqual(report['status'],'APPLIED');np.testing.assert_array_equal(result[0],r)
        for i in range(1,len(frames)):
            np.testing.assert_array_equal(result[i][:,:,3],frames[i][:,:,3])
            self.assertTrue(set(map(tuple,result[i][result[i][:,:,3]>0,:3]))<=set(pal))
        np.testing.assert_array_equal(result[8],frames[8]);self.assertTrue(report['loop_tail_reconciled'])
    def test_incompatible_pose_not_hidden(self):
        r=np.zeros((24,24,4),np.uint8);r[4:12,4:12]=[80,80,80,255];a=np.roll(r,10,axis=1)
        result,report=reconcile([a,a],r,[(80,80,80)],map_palette,3,False);self.assertEqual(report['status'],'SKIPPED');np.testing.assert_array_equal(result[0],a)
    def test_invalid_endpoint_palette_not_hidden(self):
        r=np.zeros((24,24,4),np.uint8);r[4:12,4:12]=[80,80,80,255]
        _,report=reconcile([r,r],r,[(100,100,100)],map_palette,3,False);self.assertEqual(report['status'],'SKIPPED')

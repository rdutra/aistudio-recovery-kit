import tempfile, unittest, sys
from pathlib import Path
from unittest.mock import patch
import numpy as np
import cv2
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import recover_animation as ra
import sprite_processor as sp

class RecoveryTests(unittest.TestCase):
    def test_fixed_bars_verified_and_mapping(self):
        with tempfile.TemporaryDirectory() as d:
            paths=[]
            for i in range(3):
                a=np.zeros((160,90,3),np.uint8)
                a[12:148,:,1]=255
                a[45:100,30+i:50+i]=(20,40,80)
                p=Path(d)/f"{i}.png";cv2.imwrite(str(p),a);paths.append(p)
            crop=sp.verified_letterbox_crop(paths)
            self.assertEqual(crop,dict(x=0,y=12,width=90,height=136))
            a[0:12,:,1]=255
            cv2.imwrite(str(paths[2]),a)
            with self.assertRaisesRegex(sp.ProcessingError,"geometry changes"):
                sp.verified_letterbox_crop(paths)

    def test_no_bars_does_not_invent_crop(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"frame.png"
            a=np.zeros((90,90,3),np.uint8);a[:,:,1]=255
            cv2.imwrite(str(p),a)
            self.assertIsNone(sp.verified_letterbox_crop([p]))

    def test_reject_completed_and_missing(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/"generation-manifest.json").write_text("{}")
            with self.assertRaisesRegex(ValueError,"Already exported"):
                ra.source_details(p)

import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import auto_rig_front as auto
import render_rig_animation as renderer


class AutoRigTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        im=Image.new("RGB",(260,420),(125,199,95))
        d=ImageDraw.Draw(im)
        d.ellipse((100,25,160,100),fill=(193,139,104))
        d.polygon([(92,100),(168,100),(180,205),(80,205)],fill=(66,78,96))
        d.polygon([(92,104),(80,106),(58,225),(75,232),(98,149)],fill=(66,78,96))
        d.polygon([(168,104),(180,106),(202,225),(185,232),(162,149)],fill=(66,78,96))
        d.polygon([(81,202),(179,202),(170,300),(90,300)],fill=(53,50,57))
        d.rectangle((94,298,119,380),fill=(193,139,104))
        d.rectangle((141,298,166,380),fill=(193,139,104))
        d.rectangle((90,379,120,393),fill=(42,35,38))
        d.rectangle((140,379,170,393),fill=(42,35,38))
        self.source=self.root/"source.png";im.save(self.source)

    def test_skirt_proposal_renders_exact_neutral_and_loop(self):
        analysis=auto.analyze(self.source)
        self.assertEqual(analysis["size"],[260,420])
        out=self.root/"draft"
        auto.build(self.source,out,"test","skirt",analysis["landmarks"])
        job=renderer.load_job(out/"idle.json")
        first,_,clipped=renderer.render_frame(job,0)
        terminal,_,_=renderer.render_frame(job,job["count"])
        expected=np.array(Image.open(out/"reference.png"))
        self.assertFalse(clipped)
        self.assertTrue(np.array_equal(first,expected))
        self.assertTrue(np.array_equal(first,terminal))
        self.assertEqual(job["rig"]["schema_version"],"1.1")
        self.assertTrue(job["meshes"])
        self.assertEqual(json.loads((out/"proposal.json").read_text())["status"],"REVIEW_REQUIRED")

    def test_flat_background_and_artist_mask(self):
        from flat_mask import foreground
        im=Image.open(self.source).convert("RGB")
        pixels=np.array(im)
        green=(pixels[:,:,1].astype(int)-np.maximum(pixels[:,:,0],pixels[:,:,2])>18)
        pixels[green]=[220,211,198]
        flat=self.root/"flat.png"
        Image.fromarray(pixels).save(flat)
        rgba,box,method=foreground(flat)
        self.assertEqual(method,"grabcut")
        self.assertGreater(int((rgba[:,:,3]>0).sum()),100)
        self.assertLess(box[0],130)
        mask=self.root/"mask.png"
        Image.fromarray(rgba[:,:,3]).save(mask)
        corrected,_,method=foreground(flat,mask)
        self.assertEqual(method,"artist_mask")
        self.assertTrue(np.array_equal(rgba,corrected))
        Image.new("L",(20,20),255).save(mask)
        with self.assertRaises(ValueError):
            foreground(flat,mask)

    def test_invalid_landmarks_and_non_chroma_rejected(self):
        points=auto.analyze(self.source)["landmarks"]
        points["knee_left"]=[-1,0]
        with self.assertRaises(ValueError):
            auto.build(self.source,self.root/"bad","test","trousers",points)
        plain=self.root/"plain.png"
        Image.new("RGB",(100,100),(180,180,180)).save(plain)
        with self.assertRaises(ValueError):
            auto.analyze(plain)


if __name__=="__main__":
    unittest.main()

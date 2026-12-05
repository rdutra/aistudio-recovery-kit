import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import sprite_processor as sp


class MatteTests(unittest.TestCase):
    def setUp(self):
        self.cfg = {"chroma_rgb": [0,255,0], "matte": {"min_green":135,"green_excess":45,"exact_color_distance":8,
            "min_component_area":4,"thin_feature_span":8,"spill_excess":30,"spill_limit":12}}

    def test_green_background_removed_and_transparent_rgb_zero(self):
        image = np.zeros((24,24,3), dtype=np.uint8); image[:] = (0,255,0); image[5:19,10:13] = (200,30,30)
        clean, alpha = sp.matte(image, self.cfg)
        self.assertTrue(np.all(alpha[:2] == 0)); self.assertTrue(np.all(alpha[5:19,10:13] == 255))
        self.assertTrue(np.all(clean[alpha == 0] == 0))

    def test_thin_foreground_component_is_preserved(self):
        image = np.zeros((24,24,3), dtype=np.uint8); image[:] = (0,255,0); image[4:20,11:12] = (120,80,60)
        _, alpha = sp.matte(image, self.cfg)
        self.assertEqual(int(alpha[:,11].max()),255)

    def test_loop_selection_uses_timestamps_and_keeps_endpoints(self):
        times = [0, .03, .08, .12, .2]
        self.assertEqual(sp.sample_indices(times, 10), [0,3,4])

    def test_palette_mapping_is_exact_and_keeps_alpha(self):
        rgb = np.array([[[105,105,105],[0,0,0]]],dtype=np.uint8)
        alpha = np.array([[255,0]],dtype=np.uint8)
        out = sp.map_palette(rgb, alpha, [(100,100,100),(0,0,0)])
        self.assertEqual(tuple(out[0,0]),(100,100,100)); self.assertEqual(tuple(out[0,1]),(0,0,0))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg tools unavailable")
class IntegrationTests(unittest.TestCase):
    def test_full_pipeline_on_synthetic_green_screen_video(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp); frames=base/"frames"; frames.mkdir()
            for i in range(5):
                arr=np.zeros((64,64,3),dtype=np.uint8); arr[:]=(0,255,0); arr[14:52,22+i:40+i]=(160,80,64)
                Image.fromarray(arr).save(frames/f"{i:03}.png")
            video=base/"source.mp4"
            subprocess.run(["ffmpeg","-v","error","-framerate","10","-i",str(frames/"%03d.png"),"-c:v","ffv1","-pix_fmt","rgb24",str(video)],check=True)
            pal=base/"palette.json"; pal.write_text(json.dumps({"version":"test","colors":[[160,80,64],[0,0,0]]}))
            cfg={"schema_version":"1.0","id":"walk","character":"test","source_video":str(video),"animation_type":"transition","target_fps":5,
                "frame_size":[32,48],"columns":2,"loop":False,"palette":{"path":"palette.json","version":"test"},"chroma_rgb":[0,255,0],
                "matte":{"min_green":135,"green_excess":45,"exact_color_distance":8,"min_component_area":4,"thin_feature_span":8,"spill_excess":30,"spill_limit":12},
                "anchor":{"type":"ground_contact","px":[16,47]},"require_review":True}
            config=base/"config.json"; config.write_text(json.dumps(cfg))
            output=sp.process(config,base/"out")
            self.assertTrue((output/"manifest.json").is_file())
            self.assertTrue((output/"qc_report.json").is_file())
            sheet=np.asarray(Image.open(output/"walk_chroma.png"))
            manifest=json.loads((output/"manifest.json").read_text())
            self.assertEqual(manifest["animation"]["frame_count"],3)
            self.assertTrue(np.all(sheet[~np.any(sheet != [0,255,0],axis=2)] == [0,255,0]))
            with self.assertRaises(FileExistsError): sp.process(config,base/"out")


if __name__ == "__main__": unittest.main()

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from normalize_character import palette_mapper, run, transform


class CorrectionTests(unittest.TestCase):
    def test_palette_and_transparency(self):
        a = np.array([[[99, 52, 29, 255], [23, 42, 5, 0]]], dtype=np.uint8)
        out = palette_mapper([[100, 50, 30], [10, 20, 30]])(a.copy())
        self.assertEqual(out[0, 0].tolist(), [100, 50, 30, 255])
        out = transform(out, {"scale": 1, "dx": 0, "dy": 0}, [0, 0], (2, 1))
        self.assertEqual(out[0, 1].tolist(), [0, 0, 0, 0])

    def test_handoff_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            Image.new("RGBA", (16, 16), (100, 50, 30, 255)).save(root / "a.png")
            Image.new("RGBA", (16, 16), (10, 20, 30, 255)).save(root / "b.png")
            (root / "palette.json").write_text(json.dumps({"colors": [[100,50,30],[10,20,30]]}))
            identity = {"scale": 1, "dx": 0, "dy": 0}
            profile = {"cell": [16,16], "columns": 1, "anchor": [8,8], "source_root": ".",
                "palette": "palette.json", "entries": [
                    {"path": p, "frames": 1, "start": identity} for p in ("a.png","b.png")],
                "handoffs": [[{"path":"a.png","frame":0},{"path":"b.png","frame":0}]]}
            spec = root / "profile.json"
            spec.write_text(json.dumps(profile))
            with self.assertRaisesRegex(ValueError, "Handoff mismatch"):
                run(spec, root / "output")

    def test_rejects_clipping(self):
        a = np.full((16, 16, 4), 255, dtype=np.uint8)
        with self.assertRaisesRegex(ValueError, "crop"):
            transform(a, {"scale": 2, "dx": 0, "dy": 0}, [8,8], (16,16))


if __name__ == "__main__":
    unittest.main()

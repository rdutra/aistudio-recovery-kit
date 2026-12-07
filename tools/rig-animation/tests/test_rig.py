import json, sys, tempfile, unittest
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from render_rig_animation import render, RigError

def save(p,x):
    p.write_text(json.dumps(x))

def fixture(base):
    # Synthetic geometry only, not production character art.
    a=np.zeros((9,9,4),np.uint8); a[1:8,2:7]=[70,60,50,255]
    Image.fromarray(a).save(base/"part.png")
    save(base/"palette.json",{"colors":[[70,60,50]]})
    bones=[{"id":"root","joint":[0,0]},{"id":"left","parent":"root","joint":[-5,8],"allow_translation":True},{"id":"right","parent":"root","joint":[5,8],"allow_translation":True}]
    rig={"schema_version":"1.0","character":"synthetic","direction":"right","canvas":[64,64],"anchor":[32,40],"root_origin":[32,25],"palette":"palette.json","references":["part.png"],"prop_ownership":"character_only","bones":bones,"parts":[{"id":b["id"],"bone":b["id"],"image":"part.png","pivot":[4,4],"z":i} for i,b in enumerate(bones)]}
    save(base/"rig.json",rig)
    def pose(frame,x): return {"frame":frame,"bones":{"root":{},"left":{"offset":[x,0]},"right":{"offset":[-x,0]}}}
    clip={"schema_version":"1.0","id":"test_walk","revision":"r001","rig":"rig.json","action":"walking","fps":12,"frame_count":8,"columns":3,"loop":True,"keyframes":[pose(0,0),pose(4,4),pose(8,0)],"contacts":[{"bone":"left","point":[0,0],"start":0,"end":3,"ground_y":33,"x_per_frame":1,"tolerance_px":0.01},{"bone":"right","point":[0,0],"start":4,"end":7,"ground_y":33,"x_per_frame":1,"tolerance_px":0.01}]}
    save(base/"clip.json",clip)
    return clip,rig

class RigTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.b=Path(self.tmp.name); self.clip,self.rig=fixture(self.b)
    def tearDown(self): self.tmp.cleanup()
    def run_job(self,root="out"): return render(self.b/"clip.json",self.b/root)
    def test_exports_and_determinism(self):
        a=self.run_job(); b=self.run_job("other"); self.assertEqual(a["status"],"PASS")
        x,y=Path(a["output"]),Path(b["output"])
        m=json.loads((x/"manifest.json").read_text()); n=json.loads((y/"manifest.json").read_text())
        self.assertEqual(m["frame_sha256"],n["frame_sha256"]); self.assertFalse(m["production_approval"])
        with Image.open(x/"sheet_rgba.png") as im: rgba=np.array(im); self.assertEqual(im.size,(192,192))
        with Image.open(x/"sheet_chroma.png") as im: rgb=np.array(im)
        self.assertTrue(np.all(rgb[rgba[:,:,3]==0]==[0,255,0]))
        self.assertTrue(np.all(rgba[rgba[:,:,3]==0,:3]==0)); self.assertTrue(np.isin(rgba[:,:,3],[0,255]).all())
        self.assertFalse(rgba[128:,128:,3].any())
        with Image.open(x/"preview.gif") as im: self.assertEqual(im.n_frames,8)
        with self.assertRaises(RigError): self.run_job()
    def test_dry_run(self):
        self.assertEqual(render(self.b/"clip.json",self.b/"out",True)["status"],"DRY_RUN")
        self.assertFalse((self.b/"out").exists())
    def test_loop_mismatch(self):
        self.clip["keyframes"][-1]["bones"]["root"]={"angle":3}; save(self.b/"clip.json",self.clip)
        with self.assertRaises(RigError): self.run_job()
    def test_foot_contact_required(self):
        self.clip["contacts"]=[]; save(self.b/"clip.json",self.clip)
        with self.assertRaises(RigError): self.run_job()
    def test_bad_foot_contact_fails(self):
        self.clip["contacts"][0]["ground_y"]=50; save(self.b/"clip.json",self.clip)
        self.assertEqual(self.run_job()["status"],"FAIL")
    def test_clip_bounds(self):
        self.rig["root_origin"]=[1,1]; save(self.b/"rig.json",self.rig)
        self.assertEqual(self.run_job()["status"],"FAIL")
    def test_endpoint_exact(self):
        d=Path(self.run_job()["output"])
        self.clip["previous_endpoint"]=str(d/"first_frame_rgba.png"); save(self.b/"clip.json",self.clip)
        self.assertEqual(self.run_job("second")["status"],"PASS")
        self.clip["previous_endpoint"]=str(d/"last_frame_rgba.png"); save(self.b/"clip.json",self.clip)
        self.assertEqual(self.run_job("third")["status"],"FAIL")
    def test_palette_violation(self):
        save(self.b/"palette.json",{"colors":[[1,2,3]]})
        with self.assertRaises(RigError): self.run_job()
    def test_fixed_joint_rejects_translation(self):
        self.rig["bones"][1].pop("allow_translation"); save(self.b/"rig.json",self.rig)
        with self.assertRaises(RigError): self.run_job()
    def test_angle_limits(self):
        self.rig["bones"][1]["angle_limits"]=[-5,5]; save(self.b/"rig.json",self.rig)
        self.clip["keyframes"][1]["bones"]["left"]["angle"]=20; save(self.b/"clip.json",self.clip)
        with self.assertRaises(RigError): self.run_job()
    def test_one_shot(self):
        self.clip["loop"]=False; self.clip["action"]="turning"; self.clip["keyframes"][-1]["frame"]=7
        self.clip["contacts"]=[]; save(self.b/"clip.json",self.clip)
        d=Path(self.run_job()["output"])
        with Image.open(d/"preview.gif") as im: self.assertNotIn("loop",im.info)
if __name__=="__main__": unittest.main()

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"tools/game-animation"))
sys.path.insert(0,str(ROOT/"tools/sprite-processor"))
import generate_game_animation as ga
import sprite_processor


def write_fixture(base: Path, *, image_mode="RGBA", padding=None, factor=1, action="walking", loop="loop"):
    image=Image.new(image_mode,(128,128),(0,255,0,0) if image_mode=="RGBA" else (0,255,0))
    if image_mode=="RGBA":
        for y in range(24,110):
            for x in range(48,81): image.putpixel((x,y),(200,40,40,255))
    else:
        for y in range(24,110):
            for x in range(48,81): image.putpixel((x,y),(200,40,40))
    start=base/"start.png"; image.save(start)
    palette=base/"palette.json"; palette.write_text(json.dumps({"version":"test","colors":[[200,40,40],[0,0,0]]}))
    spec={"schema_version":"1.0","id":"walk_test","character":"test_character","revision":"r001",
          "starting_image":str(start),"starting_pose":"standing, arms relaxed","orientation":"front view",
          "action":action,"movement_mode":"in_place","camera":{"locked":True,"movement":"none","view":"front","framing":"full body","perspective":"fixed"},
          "palette":{"path":str(palette),"version":"test"},"duration_seconds":0.34,"loop_behavior":loop,
          "prop_ownership":"character only","intended_endpoint":"same orientation, gait phase returns to start",
          "generation":{"quality":"balanced","seed":7,"job_timeout_seconds":60,"poll_interval_seconds":0.1},
          "preparation":{"upscale_factor":factor,"padding_px":padding or {"top":0,"right":0,"bottom":0,"left":0}},
          "output_requirements":{"frame_size":[64,64],"columns":3,"target_fps":12,"anchor":{"type":"ground_contact","px":[32,62]},"prop_mode":"character_only"}}
    path=base/"spec.json"; path.write_text(json.dumps(spec)); return path,spec,start


def idle_status():
    return {"running":False,"current":None,"queue":[],"gpu":{"busy":False},
            "tier":{"key":"base","label":"Compact","i2v_max_dim":768,"allows_q8":False,"allows_keyframe":False,
                     "allows_extend":False,"times":{"high":None}}}


class PreparationTests(unittest.TestCase):
    def test_chained_processing_defaults_and_opt_out(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); _,spec,start=write_fixture(root)
            config=ga._processor_config(spec,root/"video.mp4",root/"config.json",root)
            self.assertNotIn("continuity",config)
            spec["previous_endpoint"]=str(start)
            config=ga._processor_config(spec,root/"video.mp4",root/"config.json",root)
            self.assertEqual(config["continuity"],{"auto_register":True,"lock_endpoint":True,"blend_frames":6})
            self.assertTrue(config["detect_letterbox"])
            self.assertEqual(config["qa"]["handoff"]["allowed_different_pixels"],0)
            spec["output_requirements"]["continuity"]={"lock_endpoint":False}
            config=ga._processor_config(spec,root/"video.mp4",root/"config.json",root)
            self.assertFalse(config["continuity"]["lock_endpoint"])
            self.assertTrue(config["continuity"]["auto_register"])

    def test_integer_upscale_and_green_padding_preserve_source_pixels(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); spec_path,spec,start=write_fixture(root,padding={"left":32,"right":0,"top":0,"bottom":32},factor=2)
            spec,base=ga.load_spec(spec_path); prepared,metadata=ga.prepare_start_image(spec,base)
            self.assertEqual(prepared.size,(288,288))
            self.assertEqual(prepared.getpixel((32+48*2,24*2)),(200,40,40))
            self.assertEqual(prepared.getpixel((0,0)),(0,255,0))
            self.assertEqual(metadata["source_sha256"],ga._sha(start))
            self.assertEqual(metadata["upscale_factor"],2)

    def test_exact_previous_endpoint_is_mandatory_and_byte_identical(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); spec_path,spec,start=write_fixture(root)
            duplicate=root/"exact-copy.png"; duplicate.write_bytes(start.read_bytes())
            spec["starting_image"]=str(duplicate); spec["previous_endpoint"]=str(start)
            valid=root/"chained.json"; valid.write_text(json.dumps(spec))
            loaded,base=ga.load_spec(valid); prepared,meta=ga.prepare_start_image(loaded,base)
            self.assertEqual(meta["source_sha256"],ga._sha(start))
            fake=root/"approx.png"; approximate=Image.open(start).convert("RGBA"); approximate.putpixel((49,24),(199,40,40,255)); approximate.save(fake)
            # A visually similar but altered image cannot substitute for the endpoint.
            loaded["starting_image"]=str(fake)
            with self.assertRaisesRegex(ga.AnimationError,"byte-identical"):
                ga.prepare_start_image(loaded,base)

    def test_partial_alpha_and_non_green_opaque_start_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); spec_path,spec,start=write_fixture(root)
            image=Image.open(start).convert("RGBA"); image.putpixel((2,2),(100,50,20,128)); image.save(start)
            loaded,base=ga.load_spec(spec_path)
            with self.assertRaisesRegex(ga.AnimationError,"binary"):
                ga.prepare_start_image(loaded,base)

    def test_frame_count_and_game_prompt_specifics(self):
        self.assertEqual(ga.frame_count_for_duration(0.34),9)
        _,spec,_=write_fixture(Path(tempfile.mkdtemp()))
        prompt=ga.build_prompt(spec)
        self.assertIn("gait in place",prompt)
        self.assertIn("Camera is completely locked",prompt)
        self.assertIn("#00FF00",prompt)


class OrchestrationTests(unittest.TestCase):
    def test_dry_run_print_plan_without_output_or_render_command(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); spec,_,_=write_fixture(root); output=root/"out"
            runner=lambda *a,**k: self.fail("dry run must not launch scheduler/client")
            result=ga.execute(spec,output,dry_run=True,status_provider=idle_status,command_runner=runner)
            self.assertEqual(result["generation"]["frame_count"],9)
            self.assertIn("gpu_job_scheduler.py", " ".join(result["generation_command"]))
            self.assertIn("phosphene_client.py", " ".join(result["generation_command"]))
            self.assertIn("sprite processor export", result["processing_stages"])
            self.assertFalse(output.exists())

    def test_busy_phosphene_is_rejected_before_output_or_submission(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); spec,_,_=write_fixture(root); output=root/"out"
            busy=lambda:{**idle_status(),"current":{"id":"busy"},"gpu":{"busy":True}}
            with self.assertRaisesRegex(ga.AnimationError,"busy"):
                ga.execute(spec,output,status_provider=busy,command_runner=lambda *a,**k:self.fail("must not submit"))
            self.assertFalse(output.exists())

    def test_live_resolution_limits_are_enforced(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); spec,_,_=write_fixture(root,factor=8)
            loaded,base=ga.load_spec(spec); image,_=ga.prepare_start_image(loaded,base)
            self.assertEqual(image.size,(1024,1024))
            with self.assertRaisesRegex(ga.AnimationError,"max side"):
                ga.check_capability(ga.live_capabilities(idle_status),loaded,image.size)

    def test_mocked_render_then_automatic_sprite_and_qa(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); spec,_,start=write_fixture(root); output=root/"out"; calls=[]
            qa_dir=root/"fake-qa"; qa_dir.mkdir(); (qa_dir/"qa_report.json").write_text(json.dumps({"overall_status":"REVIEW_REQUIRED","production_approval":"BLOCKED"}))
            sprites=root/"fake-sprites"; sprites.mkdir()
            def runner(command,**kwargs):
                calls.append((command,kwargs)); video_dir=Path(kwargs["env"]["PHOSPHENE_OUTPUT_DIR"]); video_dir.mkdir(parents=True,exist_ok=True)
                video=video_dir/"mock.mp4"; video.write_bytes(b"mock mp4")
                meta=video.with_suffix(".json"); meta.write_text(json.dumps({"job_id":"mock","ffprobe":{"streams":[{"codec_type":"video","width":128,"height":128}]}}))
                return SimpleNamespace(returncode=0,stdout=f"video={video}\nmetadata={meta}\n",stderr="")
            def fake_process(*args,**kwargs): return sprites
            def fake_qa(*args,**kwargs): return qa_dir
            with patch.object(sprite_processor,"process",side_effect=fake_process), patch("quality_assurance.run_qa",side_effect=fake_qa):
                result=ga.execute(spec,output,status_provider=idle_status,command_runner=runner)
            self.assertEqual(result["qa_status"],"REVIEW_REQUIRED")
            self.assertEqual(len(calls),1)
            command,options=calls[0]
            self.assertEqual(command[command.index("--")-2],"--wait-timeout")
            self.assertIn(str(ga.SCHEDULER),command)
            self.assertIn(str(ga.PHOSPHENE_DIR/"phosphene_client.py"),command)
            self.assertNotIn("--command-timeout",command)
            self.assertEqual((Path(result["output_revision"])/"source"/"start-original.png").read_bytes(),start.read_bytes())
            self.assertTrue((Path(result["output_revision"])/"source"/"start-prepared.png").is_file())
            manifest=json.loads((Path(result["output_revision"])/"generation-manifest.json").read_text())
            self.assertEqual(manifest["video_sha256"],ga._sha(Path(result["video"])))
            self.assertEqual(manifest["requested_dimensions_px"],[128,128])
            self.assertEqual(manifest["returned_video_dimensions_px"],[128,128])
            self.assertEqual(options["env"]["PHOSPHENE_OUTPUT_DIR"],str(Path(result["output_revision"])/"source"/"generated-video"))

    def test_revision_collisions_are_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); spec,_,_=write_fixture(root); output=root/"out"/"test_character"/"walk_test"/"r001"
            output.mkdir(parents=True); sentinel=output/"keep.txt"; sentinel.write_text("keep")
            with self.assertRaisesRegex(ga.AnimationError,"refusing to overwrite"):
                ga.execute(spec,root/"out",dry_run=False,status_provider=idle_status)
            self.assertEqual(sentinel.read_text(),"keep")


if __name__=="__main__": unittest.main()

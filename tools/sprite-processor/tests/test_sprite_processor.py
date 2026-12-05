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
import quality_assurance as qa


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

    def test_gif_centisecond_quantization_has_no_cumulative_drift(self):
        delays=sp.gif_delays([1/12]*12)
        self.assertEqual(sum(delays),1000)
        self.assertEqual(set(delays),{80,90})

    def test_historical_regression_fixture_catalog_is_explicitly_synthetic(self):
        fixture=json.loads((ROOT/"tests/fixtures/historical_regressions.json").read_text())
        self.assertIn("synthetic",fixture["fixture_source"])
        expected={"per_frame_resize_wobble","green_spill_on_dark_background","adaptive_palette_corruption","clipped_feet_at_video_edge","intentional_chair_movement","incompatible_state_handoff","false_loop_from_held_pose","camera_translation_and_zoom"}
        self.assertEqual({f["id"] for f in fixture["cases"]},expected)

    def test_historical_wobble_green_spill_palette_and_clipping_signals(self):
        frames=[]
        for width in (8,9,12):
            frame=np.zeros((20,20,4),dtype=np.uint8); frame[4:16,4:4+width]=(40,80,60,255); frames.append(frame)
        spread,_=qa._dimension_spread(frames,[0,0,20,20])
        self.assertGreater(spread,0.02)
        spill=np.array([[[20,100,30,255]]],dtype=np.uint8)
        self.assertEqual(qa._green_spill_count(spill[:,:,:3],spill[:,:,3],20),1)
        self.assertEqual(qa._palette_mismatch_count(spill[:,:,:3],spill[:,:,3],{(0,0,0)}),1)
        alpha=np.zeros((10,10),dtype=np.uint8); alpha[8:10,4:6]=255
        self.assertTrue(qa._source_edge_contact(alpha))

    def test_intentional_chair_motion_is_measured_without_modifying_pixels(self):
        frames=[]
        for x in (12,14,17):
            frame=np.zeros((16,24,4),dtype=np.uint8); frame[2:13,x:x+3]=(80,80,80,255); frames.append(frame)
        original=[f.copy() for f in frames]
        metrics=qa._measure_roi_drift(frames,[8,0,16,16])
        self.assertGreater(metrics["max_drift_px"],2)
        for before,after in zip(original,frames): np.testing.assert_array_equal(before,after)

    def test_camera_translation_measured_only_from_stationary_roi(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); rng=np.random.default_rng(3); first=np.zeros((80,80),dtype=np.uint8)
            first[10:65,10:65]=rng.integers(0,255,(55,55),dtype=np.uint8)
            affine=np.float32([[1,0,4],[0,1,2]]); second=cv2.warpAffine(first,affine,(80,80))
            a=root/"a.png"; b=root/"b.png"; cv2.imwrite(str(a),first); cv2.imwrite(str(b),second)
            measured=qa._camera_drift([a,b],[5,5,65,65])
            self.assertEqual(measured["status"],"MEASURED")
            self.assertGreater(measured["max_translation_px"],2)
            zoom=cv2.warpAffine(first,np.float32([[1.05,0,-2],[0,1.05,-2]]),(80,80))
            c=root/"c.png"; cv2.imwrite(str(c),zoom)
            zoom_result=qa._camera_drift([a,c],[5,5,65,65])
            self.assertGreater(zoom_result["max_abs_zoom_fraction"],0.02)
            unconfigured=qa._camera_drift([a,b],None)
            self.assertEqual(unconfigured["status"],"REVIEW_REQUIRED")

    def test_character_threshold_overrides_animation_and_global_values(self):
        cfg={"character":"coworker","animation_type":"loop","qa":{"thresholds":{"anchor_drift_px":4},
              "animation_types":{"loop":{"thresholds":{"anchor_drift_px":3}}},
              "characters":{"coworker":{"thresholds":{"anchor_drift_px":1}}}}}
        self.assertEqual(qa._effective_thresholds(cfg,cfg["qa"])["anchor_drift_px"],1)

    def test_missing_sprite_sheet_returns_machine_readable_fail_report(self):
        with tempfile.TemporaryDirectory() as temp:
            asset=Path(temp); (asset/"source").mkdir()
            config={"schema_version":"1.0","id":"missing","character":"x","source_video":"none.mp4","animation_type":"transition","target_fps":12,
                    "frame_size":[8,8],"columns":1,"loop":False,"palette":{"path":"palette.json"},"chroma_rgb":[0,255,0],"anchor":{"type":"ground_contact"}}
            manifest={"animation":{"id":"missing","frame_count":1,"columns":1,"rows":1,"cell_size":[8,8],"frames":[]},"source":{}}
            (asset/"source"/"config.json").write_text(json.dumps(config)); (asset/"manifest.json").write_text(json.dumps(manifest))
            out=qa.run_qa(asset,asset/"qa")
            report=json.loads((out/"qa_report.json").read_text())
            self.assertEqual(report["overall_status"],"FAIL")
            self.assertEqual(report["checks"][0]["name"],"sprite_files_decode")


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
            self.assertEqual([round(f["duration_sec"],2) for f in manifest["animation"]["frames"]],[0.2,0.2,0.2])
            self.assertTrue(np.all(sheet[~np.any(sheet != [0,255,0],axis=2)] == [0,255,0]))
            qa_out=qa.run_qa(output,base/"qa-out")
            report=json.loads((qa_out/"qa_report.json").read_text())
            self.assertIn(report["overall_status"],["REVIEW_REQUIRED","WARN","PASS"],report)
            self.assertTrue((qa_out/"anchor_overlay.png").is_file())
            self.assertTrue((qa_out/"loop_seam.png").is_file())
            gif_check=next(c for c in report["checks"] if c["name"]=="gif_timing_and_decoded_pixels")
            self.assertEqual(gif_check["status"],"PASS",gif_check)
            with self.assertRaises(FileExistsError): sp.process(config,base/"out")

    def test_qa_flags_constant_pose_as_false_loop_candidate(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp); frames_dir=base/"frames"; frames_dir.mkdir()
            for i in range(5):
                img=np.zeros((48,48,3),dtype=np.uint8); img[:]=(0,255,0); img[10:40,16:32]=(160,80,64)
                Image.fromarray(img).save(frames_dir/f"{i:03}.png")
            video=base/"static.mkv"
            subprocess.run(["ffmpeg","-v","error","-framerate","10","-i",str(frames_dir/"%03d.png"),"-c:v","ffv1","-pix_fmt","rgb24",str(video)],check=True)
            (base/"palette.json").write_text(json.dumps({"colors":[[160,80,64],[0,0,0]]}))
            cfg={"schema_version":"1.0","id":"false_loop","character":"test","source_video":str(video),"animation_type":"loop","target_fps":5,
                 "frame_size":[24,32],"columns":3,"loop":True,"palette":{"path":"palette.json"},"chroma_rgb":[0,255,0],"anchor":{"type":"ground_contact","px":[12,31]},
                 "qa":{"character_scale_roi":[0,0,24,32]}}
            conf=base/"config.json"; conf.write_text(json.dumps(cfg)); output=sp.process(conf,base/"out")
            report=json.loads((qa.run_qa(output,base/"qa")/"qa_report.json").read_text())
            loop=next(c for c in report["checks"] if c["name"]=="loop_cycle_temporal_analysis")
            self.assertEqual(loop["status"],"REVIEW_REQUIRED")
            self.assertEqual(loop["metrics"]["first_last_silhouette_iou"],1.0)

    def test_qa_handoff_exact_pixels_and_documented_prop_exclusion(self):
        current=np.zeros((8,8,4),dtype=np.uint8); current[2:6,2:6]=(100,80,60,255)
        previous=current.copy(); previous[0,0]=(240,20,20,255)  # prop pixel intentionally separated from character
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); prev=root/"previous.png"; Image.fromarray(previous).save(prev)
            bad=qa._compare_handoff(root,{"previous_endpoint":str(prev)},[current])
            self.assertEqual(bad["status"],"FAIL")
            excluded=qa._compare_handoff(root,{"previous_endpoint":str(prev),"exclude_regions":[[0,0,1,1]]},[current])
            self.assertEqual(excluded["status"],"PASS")

    def test_qa_character_and_prop_motion_are_warnings_not_corrections(self):
        frames=[]
        for x in (0,1,3):
            f=np.zeros((12,20,4),dtype=np.uint8); f[3:7,2:5]=(120,80,60,255); f[2:10,12+x:14+x]=(80,80,80,255); frames.append(f)
        # The prop ROI is measured, while the character can move outside it without correction.
        cfg={"character":"test","animation_type":"transition","qa":{"thresholds":{"stationary_prop_drift_px":1}}}
        thresholds=qa._effective_thresholds(cfg,cfg["qa"])
        before=[f.copy() for f in frames]
        metrics=qa._measure_roi_drift(frames,[10,1,9,10])
        self.assertGreater(metrics["max_drift_px"],thresholds.get("stationary_prop_drift_px",1))
        for a,b in zip(before,frames): np.testing.assert_array_equal(a,b)


if __name__ == "__main__": unittest.main()

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("vision_validator", HERE / "vision_validator.py")
vv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vv)
FIXTURES = HERE / "tests" / "fixtures"
EXAMPLE = HERE / "examples" / "designated-smoke-video.json"


def response(checks):
    return {"summary": "Review from supplied still images.", "corrective_prompt": None, "checks": [{"name": name, "status": "PASS", "evidence": ["Visible in supplied frame."], "confidence": 0.9, "detected_issues": [], "severity": "INFO", "recommended_action": "None.", "corrective_generation_instructions": ""} for name in checks]}


class VisualValidationTests(unittest.TestCase):
    def test_omitted_check_and_low_confidence_pass_become_review(self):
        spec_obj = {"asset_id": "x"}
        names = ["character_identity", "facial_structure"]
        raw = response(names[:1])
        raw["checks"][0]["confidence"] = 0.4
        report = vv.validate_report(raw, spec_obj, names, "mock", "fixture", [], [], False, 0)
        self.assertEqual([c["status"] for c in report["checks"]], ["REVIEW_REQUIRED", "REVIEW_REQUIRED"])
        self.assertEqual(report["outcome"], "REVIEW_REQUIRED")

    def test_matching_still_samples_cannot_pass_loop_playback(self):
        raw = response(["loop_playback_and_seam"])
        report = vv.validate_report(raw, {"asset_id": "loop"}, ["loop_playback_and_seam"], "mock", "fixture", [], [], False, 0)
        self.assertEqual(report["checks"][0]["status"], "REVIEW_REQUIRED")

    def test_corrective_prompts_stop_at_configured_attempt_limit(self):
        raw = response(["character_identity"])
        raw["corrective_prompt"] = "Preserve the original design and correct the called-out issue."
        spec_obj = {"asset_id": "x"}
        first = vv.validate_report(raw, spec_obj, ["character_identity"], "mock", "fixture", [], [], True, 1, correction_attempt=0)
        exhausted = vv.validate_report(raw, spec_obj, ["character_identity"], "mock", "fixture", [], [], True, 1, correction_attempt=1)
        self.assertIsNotNone(first["corrective_prompt"])
        self.assertIsNone(exhausted["corrective_prompt"])

    def test_real_designated_video_fixture_samples_transitions_and_boundary(self):
        with tempfile.TemporaryDirectory() as td:
            entries, _ = vv.resolve_inputs(vv.read_spec(EXAMPLE), EXAMPLE)
            spec_obj = vv.read_spec(EXAMPLE)
            prepared, samples, limits = vv.build_inputs(spec_obj, entries, Path(td))
            sheet = next(e for e in prepared if e["role"] == "ordered_video_contact_sheet")
            self.assertTrue(Path(sheet["path"]).is_file())
            self.assertGreaterEqual(len(samples), 5)
            self.assertEqual(samples, sorted(samples, key=lambda x: x["timestamp_seconds"]))
            self.assertEqual(samples[0]["timestamp_seconds"], 0.0)
            self.assertTrue(any(sample["timestamp_seconds"] > 0.32 for sample in samples))
            self.assertTrue(any("did not inspect continuous playback" in item for item in limits))

    def test_mocked_video_evaluation_preserves_timestamped_inputs_and_report(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "mock-video-review"
            names = vv.TASK_CHECKS["video"]
            fake = response(names)
            with patch.object(vv.CodexCLIProvider, "available", return_value=(True, "mock Terra available")), patch.object(vv.CodexCLIProvider, "version", return_value="mock codex"), patch.object(vv.CodexCLIProvider, "evaluate", return_value=(fake, "mock response trace")):
                report = vv.run(EXAMPLE, out, provider_name="codex_cli")
            self.assertTrue((out / "ordered-video-contact-sheet.png").is_file())
            self.assertTrue((out / "validation-request.json").is_file())
            self.assertTrue((out / "prompt.txt").is_file())
            self.assertGreaterEqual(len(report["sampling"]), 5)
            self.assertTrue(all("sha256" in sample and "timestamp_seconds" in sample for sample in report["sampling"]))
            self.assertTrue(any("did not inspect continuous playback" in item for item in report["limitations"]))

    def test_mock_provider_writes_immutable_provenance_report(self):
        spec_obj = {"schema_version": "1.0", "asset_id": "fixture-review", "task_type": "sprite", "references": [{"path": str(FIXTURES / "designated-smoke-character.png"), "role": "approved_reference"}], "assets": [{"path": str(FIXTURES / "designated-smoke-generated-contact-sheet.png"), "role": "sprite_sheet"}], "specification": {"character": "synthetic test character", "action": "idle"}}
        with tempfile.TemporaryDirectory() as td:
            spec_path = Path(td) / "spec.json"
            out = Path(td) / "report"
            spec_path.write_text(json.dumps(spec_obj))
            names = vv.TASK_CHECKS["sprite"]
            fake = response(names)
            with patch.object(vv.CodexCLIProvider, "available", return_value=(True, "mock available")), patch.object(vv.CodexCLIProvider, "evaluate", return_value=(fake, "mock trace")) as evaluate:
                report = vv.run(spec_path, out, provider_name="codex_cli", corrective=True, retry_limit=2)
            self.assertEqual(report["outcome"], "PASS")
            self.assertTrue(report["corrective_prompt"] is None)
            self.assertEqual(report["corrective_round_limit"], 2)
            self.assertEqual(len(evaluate.call_args.args[1]), 2)
            self.assertTrue((out / "visual-validation-report.json").is_file())
            with self.assertRaises(vv.ValidationError):
                vv.run(spec_path, out, provider_name="codex_cli")

    def test_dry_run_is_read_only_and_reports_provider_and_checks(self):
        spec_obj = {"schema_version": "1.0", "asset_id": "fixture-review", "task_type": "starting_image", "references": [{"path": str(FIXTURES / "designated-smoke-character.png"), "role": "approved_reference"}], "assets": [{"path": str(FIXTURES / "designated-smoke-generated-contact-sheet.png"), "role": "candidate"}], "specification": {"character": "synthetic geometric figure"}}
        with tempfile.TemporaryDirectory() as td:
            spec_path = Path(td) / "spec.json"
            out = Path(td) / "does-not-exist"
            spec_path.write_text(json.dumps(spec_obj))
            with patch.object(vv.CodexCLIProvider, "available", return_value=(True, "account available")):
                result = vv.run(spec_path, out, provider_name="codex_cli", dry_run=True)
            self.assertFalse(out.exists())
            self.assertIn("character_identity", result["checks"])
            self.assertIn("No files were written", result["note"])

    def test_spec_requires_reference_and_output_collision_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "bad.json"
            path.write_text(json.dumps({"schema_version": "1.0", "asset_id": "x", "task_type": "sprite"}))
            with self.assertRaises(vv.ValidationError):
                vv.read_spec(path)
            spec_obj = {"schema_version": "1.0", "asset_id": "x", "task_type": "starting_image", "references": [{"path": str(FIXTURES / "designated-smoke-character.png")}], "assets": [], "specification": {}}
            path.write_text(json.dumps(spec_obj))
            out = Path(td) / "existing"
            out.mkdir()
            (out / "keep.txt").write_text("keep")
            with self.assertRaises(vv.ValidationError):
                vv.run(path, out, provider_name="codex_cli", dry_run=True)


if __name__ == "__main__":
    unittest.main()

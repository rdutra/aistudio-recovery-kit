import subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import vision_validator as vv

class CodexNoninteractiveTests(unittest.TestCase):
    def test_closed_stdin_and_structured_events(self):
        def run(cmd,**kw):
            self.assertEqual(kw["stdin"],subprocess.DEVNULL)
            self.assertIn("--json",cmd)
            self.assertIn("--ignore-user-config",cmd)
            self.assertIn('model_reasoning_effort="medium"',cmd)
            self.assertLess(cmd.index("review this"),cmd.index("--image"))
            Path(cmd[cmd.index("--output-last-message")+1]).write_text('{"summary":"ok"}')
            return subprocess.CompletedProcess(cmd,0,'{"type":"turn.completed"}',"")
        with patch.object(vv.shutil,"which",return_value="/fake/codex"),patch.object(vv.subprocess,"run",side_effect=run):
            raw,trace=vv.CodexCLIProvider().evaluate("review this",[Path("/tmp/fixture.png")],Path("/tmp/schema.json"),30)
        self.assertEqual(raw["summary"],"ok")
        self.assertIn("turn.completed",trace)

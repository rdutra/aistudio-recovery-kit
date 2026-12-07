import contextlib, io, json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pipeline_ctl as ctl
class ControlTests(unittest.TestCase):
 def test_pause_cancels_scheduled_resume(self):
  with tempfile.TemporaryDirectory() as d:
   r=Path(d);(r/'resume-request').write_text('old')
   with contextlib.redirect_stdout(io.StringIO()):ctl.pause(r)
   self.assertTrue((r/'STOP').exists());self.assertFalse((r/'resume-request').exists())
 def test_resume_running_is_noop(self):
  with tempfile.TemporaryDirectory() as d, patch.object(ctl,'running',return_value=True), patch.object(ctl.subprocess,'Popen') as spawn:
   with contextlib.redirect_stdout(io.StringIO()):ctl.schedule(Path(d))
   spawn.assert_not_called()
 def test_reload_sets_boundary_and_schedules(self):
  with tempfile.TemporaryDirectory() as d, patch.object(ctl,'running',return_value=True), patch.object(ctl.subprocess,'Popen') as spawn:
   r=Path(d)
   with contextlib.redirect_stdout(io.StringIO()):ctl.schedule(r,True)
   self.assertTrue((r/'STOP').exists());self.assertTrue((r/'resume-request').exists());spawn.assert_called_once()
 def test_stale_worker_does_not_launch(self):
  with tempfile.TemporaryDirectory() as d, patch.object(ctl.subprocess,'Popen') as spawn:
   r=Path(d);(r/'resume-request').write_text('new')
   ctl.worker(r,'old');spawn.assert_not_called()
 def test_crashed_controller_requires_investigation(self):
  with tempfile.TemporaryDirectory() as d, patch.object(ctl,'running',return_value=False), patch.object(ctl.subprocess,'Popen') as spawn:
   r=Path(d);(r/'resume-request').write_text('token');(r/'status.json').write_text(json.dumps({'jobs':{'_controller':{'status':'RUNNING'}}}))
   with contextlib.redirect_stdout(io.StringIO()):ctl.worker(r,'token')
   spawn.assert_not_called()

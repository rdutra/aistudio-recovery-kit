import hashlib,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import phosphene_client as pc
@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg required')
class VideoOnlyTests(unittest.TestCase):
 def test_remux_preserves_video_packets_and_removes_audio(self):
  with tempfile.TemporaryDirectory() as t:
   p=Path(t)/'source.mp4'
   subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=128x96:rate=12:duration=1','-f','lavfi','-i','sine=frequency=440:duration=1','-c:v','libx264','-c:a','aac','-shortest',str(p)],check=True)
   def video_hash():
    return subprocess.check_output(['ffmpeg','-v','error','-i',str(p),'-map','0:v:0','-c','copy','-f','hash','-hash','sha256','-'])
   before=video_hash()
   self.assertTrue(any(s['codec_type']=='audio' for s in pc.validate(p)['streams']))
   probe,changed=pc.video_only_export(p)
   self.assertTrue(changed);self.assertEqual([s['codec_type'] for s in probe['streams']],['video'])
   self.assertEqual(before,video_hash())
   _,changed=pc.video_only_export(p);self.assertFalse(changed)

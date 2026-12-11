import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from external_queues import snapshots, action, dispatch_hold

class ExternalControlTests(unittest.TestCase):
    def test_capabilities_and_dispatch(self):
        with TemporaryDirectory() as tmp:
            s=Path(tmp);(s/"adapters").mkdir()
            a=s/"adapters"/"adapter.py"
            a.write_text("import json,sys\nif len(sys.argv)>1:\n p=json.load(sys.stdin); print(json.dumps({'ok':True,'message':p['action']}))\nelse: print(json.dumps({'mode':'RUNNING','running':True,'rows':[],'resume':False}))\n")
            (s/"external-queues.json").write_text(json.dumps([{"id":"test","adapter":"adapter.py","actions":["pause"]}]))
            self.assertEqual(snapshots(s)["sources"][0]["capabilities"],["pause"])
            self.assertIn("Waiting",dispatch_hold(s))
            self.assertEqual(action(s,"test",{"action":"pause"})["message"],"pause")
            with self.assertRaises(ValueError):action(s,"test",{"action":"resume"})
            with self.assertRaises(LookupError):action(s,"unknown",{"action":"pause"})
            a.write_text("print('{\"mode\":\"PAUSED\",\"running\":false,\"resume\":false,\"rows\":[]}')")
            self.assertIsNone(dispatch_hold(s))
            a.write_text("print('{\"mode\":\"PAUSED\",\"running\":false,\"resume\":true,\"rows\":[]}')")
            self.assertIn("Waiting",dispatch_hold(s))
            a.unlink();self.assertIn("unavailable",dispatch_hold(s))
    def test_unconfigured_allows_dispatch(self):
        with TemporaryDirectory() as tmp:self.assertIsNone(dispatch_hold(Path(tmp)))

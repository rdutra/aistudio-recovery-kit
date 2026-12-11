import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from external_queues import snapshots, sanitize, local_url

class ExternalQueueTests(unittest.TestCase):
    def test_snapshot_uses_registered_adapter_and_preserves_order(self):
        with TemporaryDirectory() as tmp:
            state=Path(tmp);(state/"adapters").mkdir()
            raw={"mode":"RUNNING","running":True,"rows":[{"id":"second","group":"Queued","status":"QUEUED"},{"id":"first","group":"Queued","status":"QUEUED"}]}
            (state/"adapters"/"example.py").write_text("print("+repr(json.dumps(raw))+")")
            (state/"external-queues.json").write_text(json.dumps([{"id":"test","adapter":"example.py","name":"Example","review_url":"http://127.0.0.1:8765/"}]))
            s=snapshots(state)["sources"][0]
            self.assertTrue(s["reachable"]);self.assertEqual([r["id"] for r in s["rows"]],["second","first"]);self.assertEqual(s["counts"],{"Queued":2})
    def test_escape_and_invalid_snapshot_are_not_empty_success(self):
        with TemporaryDirectory() as tmp:
            state=Path(tmp);(state/"adapters").mkdir()
            (state/"outside.py").write_text("raise Exception('must not run')")
            (state/"external-queues.json").write_text(json.dumps([{"id":"test","adapter":"../outside.py"}]))
            self.assertFalse(snapshots(state)["sources"][0]["reachable"])
    def test_allowlist(self):
        r=sanitize({"rows":[{"id":"x","group":"Active","status":"RUNNING","secret":"hidden"}]})
        self.assertNotIn("secret",r["rows"][0])
        self.assertIsNone(local_url("https://example.com"))
        self.assertIsNone(local_url("http://127.0.0.1:8765@evil.example"))
        self.assertEqual(local_url("http://localhost:8765/operations"),"http://localhost:8765/operations")

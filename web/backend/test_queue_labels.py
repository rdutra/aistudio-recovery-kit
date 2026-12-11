import unittest,json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from studio_jobs import Store
from queue_labels import direct_info,production_info,enrich

class QueueLabelTests(unittest.TestCase):
    def test_direct_types(self):
        for kind,params,engine in [("image",{},"flux"),("music",{},"ace"),("sfx",{},"audiogen"),("video",{"mode":"keyframe"},"h3"),("video",{"mode":"i2v"},"ltx")]:
            self.assertEqual(direct_info({"kind":kind,"params":params})["engine"],engine)
        with TemporaryDirectory() as t:
            p=Path(t)/"spec.json";p.write_text('{"generation":{"engine":"h3"}}')
            self.assertEqual(direct_info({"kind":"animation","params":{"spec_path":str(p)}})["engine"],"h3")
    def test_production_planned_not_old_actual(self):
        row={"generation_engine":"ltx","actual_engine":"h3","group":"Owner actions"}
        self.assertEqual(production_info(row,{"operation":"CORRECTION_PENDING"})["engine"],"ltx")
        row["group"]="Active"
        self.assertEqual(production_info(row,{},True)["engine"],"h3")
        self.assertEqual(production_info({},{"phase":"pose"})["asset_type"],"pose")
        self.assertEqual(production_info(row,{"operation":"APPROVAL_PENDING"})["engine"],"cpu")
    def test_stale_identity_not_relabelled(self):
        with TemporaryDirectory() as t:
            store=Store(Path(t),Path(t)/"state")
            data={"jobs":[{"kind":"production","status":"queued","params":{"source":"s","job_id":"a","work_key":"old"}}]}
            with patch("external_queues.snapshots",return_value={"sources":[{"id":"s","reachable":True,"rows":[{"id":"a","work_key":"new","generation_engine":"h3"}]}]}):
                self.assertEqual(enrich(store,data)["jobs"][0]["generation"]["engine"],"unknown")

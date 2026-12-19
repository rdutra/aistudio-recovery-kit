import io,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import phosphene_image_client as image_client

class ImageClientTests(unittest.TestCase):
    def test_text_to_image_and_reference_payloads(self):
        self.assertEqual(json.loads(image_client.payload_for(None,"test",41,image_client.PRESET,"1:1s","test")["refs"]),[])
        self.assertEqual(len(json.loads(image_client.payload_for(Path("reference.png"),"test",41,image_client.PRESET,"1:1s","test")["refs"])),1)

    def test_mock_text_to_image_preserves_receipt_and_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);server=root/"server.png";out=root/"r001"/"candidate.png"
            buf=io.BytesIO();Image.new("RGB",(512,512),(50,60,70)).save(buf,format="PNG")
            data=buf.getvalue();server.write_bytes(data)
            server.with_suffix(".png.json").write_text(json.dumps({"refs":[],"refs_ignored":False}))
            client=Mock();client.json.side_effect=[{"engines":[{"engine":image_client.PRESET,"fits_mac":True,"cached":True}]},{"ok":True,"id":"job-test"}]
            client.status.return_value={"current":None,"queue":[]}
            client.wait.return_value={"status":"done","params":{"engine":"flux3","engine_override":image_client.PRESET},"output_path":str(server)}
            client.request.return_value=data
            self.assertEqual(image_client.generate(None,"test",out,41,client=client),out.resolve())
            submitted=client.json.call_args_list[1].args[1]
            self.assertEqual(submitted["download_ok"],"1")
            self.assertEqual(out.read_bytes(),data)
            self.assertEqual(json.loads(out.with_suffix(".json").read_text())["seed"],41)
            self.assertEqual(json.loads((out.parent/"phosphene-job.json").read_text())["job_id"],"job-test")
            with self.assertRaisesRegex(image_client.ClientError,"overwrite"):
                image_client.generate(None,"test",out,41,client=client)

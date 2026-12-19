from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import base64
from fastapi.testclient import TestClient
import app

class ReferenceImportTests(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        patcher=patch.multiple(app,ROOT=root,STATE=root/'state',OUTPUTS=root/'outputs')
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client=TestClient(app.app,base_url='http://localhost')
        self.addCleanup(self.client.close)
    def test_import_and_queue(self):
        image=BytesIO(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII='))
        response=self.client.post('/api/reference-images/import?name=pose.png',content=image.getvalue(),headers={'X-AIStudio':'1'})
        self.assertEqual(response.status_code,201,response.text)
        path=response.json()['path']
        self.assertEqual(Path(path).read_bytes(),image.getvalue())
        result=self.client.post('/api/queue/submit',json={'title':'Pose','kind':'image','params':{'prompt':'Test','reference':path}},headers={'X-AIStudio':'1'})
        self.assertEqual(result.status_code,201,result.text)
        self.assertEqual(Path(result.json()['params']['reference']).read_bytes(),image.getvalue())
    def test_invalid_and_cross_origin(self):
        self.assertEqual(self.client.post('/api/reference-images/import?name=pose.png',content=b'bad',headers={'X-AIStudio':'1'}).status_code,422)
        self.assertEqual(self.client.post('/api/reference-images/import?name=pose.png',content=b'bad').status_code,403)

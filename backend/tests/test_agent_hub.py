import base64
import hashlib
import io
import json
from pathlib import Path
import time
import unittest
import uuid
import zipfile

from backend.agent_hub import install_routes
from backend import main
from app.agents.hub import AgentHub
from app.agents.protocol import identity,public,sign
from app.agents.runner import MOCK_HASH
from app.agents.store import Node,Device
from app.config import GPUDevice
import test_gpu_console


class AgentHubAPITests(unittest.TestCase):
    def setUp(self):
        self.fixture=test_gpu_console.GPUConsoleTests()
        self.fixture.setUp()
        self.client=self.fixture.client
        self.root=self.fixture.root
        self.hub=AgentHub(self.root/'hub',advertise=False)
        self.fixture.app.state.gpu_console=self.fixture.console
        install_routes(self.fixture.app,main.current,self.hub)

    def tearDown(self):
        self.hub.store.engine.dispose()
        self.fixture.tearDown()

    def enroll(self):
        self.key=identity(self.root/'node.key')
        node_id=str(uuid.uuid4())
        g=GPUDevice(id='test-gpu',node_id=node_id,gpu_uuid='GPU-API-TEST',mode='shared',monitor={'source':'mock'},
                    comfyui_url='http://mock.invalid',shared_policy={'idle_seconds':0})
        self.hub.store.register({'node_id':node_id,'public_key':public(self.key),'name':'API node','boot_id':str(uuid.uuid4()),
            'platform':'Test OS','capabilities':{'mock_enabled':True,'workflows':{'mock-v1':{'hash':MOCK_HASH}}},'gpus':[g.model_dump(mode='json')]})
        return node_id

    def proof(self,node_id,path,method,payload):
        return base64.b64encode(json.dumps(sign(self.key,{'node_id':node_id,'path':path,'method':method,
            'timestamp':time.time(),'payload':payload})).encode()).decode()

    def test_node_management_requires_admin_csrf_and_has_config_ack(self):
        self.assertEqual(self.client.get('/api/gpu/nodes').status_code,401)
        headers=self.fixture.login();node=self.enroll()
        self.assertEqual(self.client.post(f'/api/gpu/nodes/{node}/approval',json={'approved':True}).status_code,403)
        self.assertEqual(self.client.post(f'/api/gpu/nodes/{node}/approval',headers=headers,json={'approved':True}).status_code,200)
        n=self.client.get('/api/gpu/nodes').json()['items'][0]
        self.assertTrue(n['approved'])
        self.assertNotIn('public_key',n)
        r=self.client.put(f'/api/gpu/nodes/{node}/config',headers=headers,json={'revision':1,'enabled':False,'gpus':n['gpus']})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()['status'],'pending_application')
        self.assertEqual(self.client.put(f'/api/gpu/nodes/{node}/config',headers=headers,json={'revision':1,'enabled':True,'gpus':n['gpus']}).status_code,409)

    def test_signed_result_upload_and_protected_download(self):
        headers=self.fixture.login();node=self.enroll();self.hub.store.approve(node)
        with self.hub.store.sessions.begin() as s:
            n=s.get(Node,node);n.applied_revision=1
            d=s.get(Device,'GPU-API-TEST');d.snapshot={'dispatch_eligible':True,'status':'idle'};d.received_at=time.time()
        self.hub.channels[node]=object()
        body={'workflow':'mock-v1','parameters':{},'node_id':node,'idempotency_key':'api-task-idempotency'}
        r=self.client.post('/api/gpu/tasks',headers=headers,json=body)
        self.assertEqual(r.status_code,202,r.text)
        task=r.json()['id'];self.hub.allocate()
        content=b'{"mock":true}'
        metadata={'task_id':task,'allocation_version':1,'slot':'result','filename':'result.json','media_type':'application/json',
                  'sha256':hashlib.sha256(content).hexdigest(),'size':len(content)}
        path='/api/gpu/agents/artifacts/reserve'
        self.assertEqual(self.client.post(path,json=metadata).status_code,401)
        proof=self.proof(node,path,'POST',metadata)
        r=self.client.post(path,json=metadata,headers={'X-Kaka-Proof':proof})
        self.assertEqual(r.status_code,200,r.text)
        artifact=r.json()['id'];path='/api/gpu/agents/artifacts/'+artifact
        proof=self.proof(node,path,'PUT',{'sha256':metadata['sha256'],'size':metadata['size']})
        r=self.client.put(path,content=content,headers={'X-Kaka-Proof':proof})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.client.put(path,content=b'wrong payload',headers={'X-Kaka-Proof':proof}).status_code,422)
        self.hub.receive(node,'task.event',{'event_id':str(uuid.uuid4()),'task_id':task,'allocation_version':1,
            'state':'succeeded','result':{'artifacts':[{'id':artifact}]}})
        result=self.client.get('/api/gpu/artifacts/'+artifact+'/content')
        self.assertEqual(result.content,content)
        self.assertEqual(result.headers['X-Content-SHA256'],metadata['sha256'])

    def test_agent_package_contains_pinned_config_but_no_runtime_secrets(self):
        self.fixture.login()
        self.fixture.console.root=Path(__file__).resolve().parents[1]/'gpu-manager'
        r=self.client.get('/api/gpu/agents/package')
        self.assertEqual(r.status_code,200,r.text[:100])
        with zipfile.ZipFile(io.BytesIO(r.content)) as bundle:
            names=bundle.namelist()
            self.assertIn('kaka-agent/app/agents/client.py',names)
            self.assertIn('kaka-agent/start_agent.py',names)
            self.assertIn('kaka-agent/app/launcher.py',names)
            self.assertIn('kaka-agent/docs/ONE_CLICK_START.md',names)
            self.assertIn('kaka-agent/scripts/install-agent.sh',names)
            self.assertIn('kaka-agent/docs/AGENT_INSTALL.md',names)
            self.assertFalse(any('.runtime' in name or name.endswith('.key') for name in names))
            self.assertIn(self.hub.fingerprint,bundle.read('kaka-agent/agent.yaml').decode())


if __name__=='__main__':unittest.main()

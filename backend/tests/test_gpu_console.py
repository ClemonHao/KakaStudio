import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import yaml

from backend import database, main
from backend.database import db, initialize, now, password_hash
from backend.gpu_console import GPUConsole, install_routes

PASSWORD = 'GPU-console-testing-2026'
HASHED = password_hash(PASSWORD)


class GPUConsoleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db_patch = patch.object(database, 'DB_PATH', self.root/'portal.sqlite')
        self.surface_patch = patch.object(main, 'SURFACE', 'gpu')
        self.cookie_patch = patch.object(main, 'COOKIE', 'kaka_gpu_session')
        for patcher in (self.db_patch, self.surface_patch, self.cookie_patch):
            patcher.start()
        initialize()
        with db(write=True) as connection:
            for role in ('admin', 'operator'):
                connection.execute('INSERT INTO users(id,username,display_name,password_hash,status,role,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)',
                    (role,role,role,HASHED,'active',role,now(),now()))
        self.config_file = self.root/'config.yaml'
        self.config_file.write_text(yaml.safe_dump({'backend':'mock','mock_api_enabled':True,
            'database_url':'sqlite:///untouched.db','clients':[{'id':'portal','token_file':'secret-token'}], 'gpus':[]}))
        self.console = GPUConsole(self.config_file, self.root, self.root/'agent-token')
        self.app = FastAPI()
        self.app.middleware('http')(main.request_policy)
        self.app.add_api_route('/api/auth/login', main.login, methods=['POST'])
        self.app.add_api_route('/api/auth/me', main.me, methods=['GET'])
        self.app.add_api_route('/api/auth/logout', main.logout, methods=['POST'])
        install_routes(self.app, main.current, self.console)
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None,None,None)
        for patcher in (self.cookie_patch,self.surface_patch,self.db_patch):
            patcher.stop()
        self.tmp.cleanup()

    def login(self):
        response = self.client.post('/api/auth/login',json={'username':'admin','password':PASSWORD})
        self.assertEqual(response.status_code,200,response.text)
        self.assertIn('kaka_gpu_session',response.cookies)
        self.assertNotIn('kaka_user_session',response.cookies)
        return {'X-CSRF-Token':response.json()['csrf_token']}

    def body(self):
        cfg=self.client.get('/api/gpu/config').json()
        return {'revision':cfg['revision'],'poll_seconds':5,'gpus':[{'id':'shared-card','node_id':'computer-a',
            'gpu_uuid':'GPU-TEST-A1','mode':'shared','monitor_source':'mock','enabled':True,
            'shared_policy':{'idle_seconds':60,'max_utilization_percent':5,'max_memory_used_mib':1024,'min_memory_free_mib':8192}}]}

    def test_requires_admin_and_csrf_and_blocks_other_surfaces(self):
        self.assertEqual(self.client.get('/api/gpu/config').status_code,401)
        self.assertEqual(self.client.post('/api/auth/login',json={'username':'operator','password':PASSWORD}).status_code,403)
        headers=self.login()
        self.assertEqual(self.client.put('/api/gpu/config',json=self.body()).status_code,403)
        self.assertEqual(self.client.put('/api/gpu/config',headers={**headers,'Origin':'http://other-host'},json=self.body()).status_code,403)
        for path in ('/api/users','/api/projects','/admin.html','/content.js','/app.js'):
            self.assertEqual(self.client.get(path).status_code,404,path)

    def test_save_preserves_private_settings_and_uses_optimistic_revision(self):
        headers=self.login()
        body=self.body()
        first=self.client.put('/api/gpu/config',headers=headers,json=body)
        self.assertEqual(first.status_code,200,first.text)
        self.assertEqual(self.client.put('/api/gpu/config',headers=headers,json=body).status_code,409)
        stored=yaml.safe_load(self.config_file.read_text())
        self.assertEqual(stored['database_url'],'sqlite:///untouched.db')
        self.assertEqual(stored['clients'][0]['token_file'],'secret-token')
        self.assertTrue(self.config_file.with_suffix('.yaml.previous').exists())
        self.assertEqual(self.config_file.stat().st_mode & 0o777,0o600)
        self.assertNotIn('secret-token',first.text)
        self.assertNotIn('token_file',first.text)
        status=self.client.get('/api/gpu/status').json()
        self.assertEqual(status['items'][0]['mode'],'shared')
        self.assertEqual(status['items'][0]['status'],'unbound')
        self.assertEqual(status['revision'],first.json()['revision'])
        with db() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM audit WHERE action='gpu.config_saved'").fetchone()[0],1)

    def test_invalid_or_duplicate_gpu_does_not_write(self):
        headers=self.login(); body=self.body(); original=self.config_file.read_bytes()
        body['gpus'].append(dict(body['gpus'][0],id='another'))
        self.assertEqual(self.client.put('/api/gpu/config',headers=headers,json=body).status_code,422)
        self.assertEqual(self.config_file.read_bytes(),original)
        body=self.body();body['gpus'][0]['mode']='monitor_only'
        self.assertEqual(self.client.put('/api/gpu/config',headers=headers,json=body).status_code,422)

    def test_remote_token_paths_are_server_owned_and_secret_free(self):
        self.console.agent_token.write_text('x'*64)
        headers=self.login(); body=self.body()
        body['gpus'][0].update(monitor_source='remote',agent_url='http://agent.local:8090')
        response=self.client.put('/api/gpu/config',headers=headers,json=body)
        self.assertEqual(response.status_code,200,response.text)
        self.assertNotIn('x'*64,response.text)
        self.assertNotIn(str(self.console.agent_token),response.text)
        stored=yaml.safe_load(self.config_file.read_text())
        self.assertEqual(stored['gpus'][0]['monitor']['token_file'],str(self.console.agent_token))
        body=self.body();body['gpus'][0]['token_file']='/any/arbitrary/path'
        self.assertEqual(self.client.put('/api/gpu/config',headers=headers,json=body).status_code,422)

    def test_revoked_role_and_logout_stop_access(self):
        headers=self.login()
        with db(write=True) as connection:
            connection.execute("UPDATE users SET role='operator' WHERE id='admin'")
        self.assertEqual(self.client.get('/api/gpu/config').status_code,403)
        with db(write=True) as connection:
            connection.execute("UPDATE users SET role='admin' WHERE id='admin'")
        self.assertEqual(self.client.post('/api/auth/logout',headers=headers).status_code,200)
        self.assertEqual(self.client.get('/api/gpu/config').status_code,401)


if __name__=='__main__':
    unittest.main()

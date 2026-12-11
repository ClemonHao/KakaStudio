"""Personal preset persistence, validation and isolation using disposable databases."""
import asyncio
import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.database import db, initialize
from backend.main import app


async def idle_worker():
    await asyncio.Event().wait()


class CreationPresetsTest(unittest.TestCase):
    def setUp(self):
        import test_accounts
        self.fixture = test_accounts.AccountsTest()
        self.worker = patch('backend.main.notification_worker', idle_worker)
        self.worker.start()
        self.fixture.setUp()
        self.client = self.fixture.client
        self.headers = self.fixture.login()

    def tearDown(self):
        self.fixture.tearDown()
        self.worker.stop()

    def create(self, name='闭馆夜景', values=None, client=None, headers=None):
        return (client or self.client).post('/api/creation-presets', headers=headers or self.headers,
            json={'name': name, 'values': values if values is not None else {
                'environment': '夜晚，无游客', 'dialogue': '终于闭馆了！', 'overlay': '下班啦',
                'background': 'local-asset:bg-1', 'steps': 36, 'seed': 0}})

    def test_snapshot_survives_restart_and_is_not_changed_by_later_project_edits(self):
        result = self.create()
        self.assertEqual(result.status_code, 201, result.text)
        saved = result.json()
        self.assertTrue(saved['id'].startswith('custom-'))
        self.assertEqual(saved['values']['seed'], 0)
        self.assertEqual(saved['values']['sound'], '')
        initialize()
        self.assertEqual(self.client.get('/api/creation-presets').json()['items'], [saved])
        with db() as con:
            row = con.execute('SELECT * FROM creation_presets WHERE id=?', (saved['id'],)).fetchone()
            self.assertEqual(json.loads(row['values_json']), saved['values'])
            record = con.execute("SELECT * FROM audit WHERE action='creation_preset.created'").fetchone()
            self.assertEqual(record['target'], saved['id'])
            self.assertNotIn('终于闭馆了', record['detail'])

    def test_each_account_has_an_independent_library_and_duplicate_names_do_not_overwrite(self):
        saved = self.create().json()
        self.assertEqual(self.create(' 闭馆夜景 ').status_code, 409)
        uid = self.fixture.apply(username='preset-operator').json()['id']
        self.fixture.approve(uid, self.headers, role='operator')
        with TestClient(app) as other:
            headers = self.fixture.login('preset-operator', other)
            self.assertEqual(other.get('/api/creation-presets').json()['items'], [])
            independent = self.create(client=other, headers=headers)
            self.assertEqual(independent.status_code, 201, independent.text)
            self.assertNotEqual(saved['id'], independent.json()['id'])
            self.assertEqual(len(other.get('/api/creation-presets').json()['items']), 1)
        self.assertEqual(self.client.get('/api/creation-presets').json()['items'], [saved])

    def test_authentication_csrf_and_readonly_permissions_are_enforced(self):
        self.assertEqual(self.client.post('/api/creation-presets', json={'name':'x','values':{}}).status_code, 403)
        self.assertEqual(self.client.post('/api/creation-presets', headers={**self.headers, 'Origin':'https://other.test'}, json={'name':'x','values':{}}).status_code, 403)
        uid = self.fixture.apply(username='preset-viewer').json()['id']
        self.fixture.approve(uid, self.headers, role='viewer')
        with TestClient(app) as viewer:
            headers = self.fixture.login('preset-viewer', viewer)
            self.assertEqual(viewer.get('/api/creation-presets').status_code, 200)
            self.assertEqual(self.create(client=viewer, headers=headers).status_code, 403)
            viewer.post('/api/auth/logout', headers=headers)
            self.assertEqual(viewer.get('/api/creation-presets').status_code, 401)
            self.assertEqual(self.create(client=viewer, headers=headers).status_code, 401)

    def test_only_supported_advanced_values_are_accepted(self):
        invalid = [{'seconds':5}, {'content':'do not save action'}, {'owner_id':'other'},
                   {'seed':-1}, {'seed':True}, {'steps':'50'}, {'seed':9007199254740992},
                   {'steps':101}, {'environment':'x'*1001}, {'dialogue':'x'*4001}]
        for values in invalid:
            result = self.create(values=values)
            self.assertEqual(result.status_code, 422, result.text)
        for name in ['', '   ', 'x'*61]:
            self.assertEqual(self.create(name=name).status_code, 422)
        self.assertEqual(self.client.get('/api/creation-presets').json()['items'], [])

    def test_names_are_unique_case_insensitively_and_sampling_is_optional_for_storyboards(self):
        response = self.create('Night', {'camera':'平稳推进'})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertNotIn('seed', response.json()['values'])
        self.assertNotIn('steps', response.json()['values'])
        self.assertEqual(self.create('night').status_code, 409)
        with db() as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM creation_presets').fetchone()[0], 1)

    def test_edit_rename_and_conflicts_preserve_existing_project_snapshots(self):
        saved = self.create().json()
        project = self.client.post('/api/projects', headers=self.headers, json={'engineering_id':'aquarium',
            'payload':{'name':'已应用预设', 'storyboard':[{'preset':saved['id'], 'dialogue':'原台词'}]}}).json()
        body = {'revision':saved['revision'], 'name':'更名夜景', 'values':{'environment':'修改后的环境','dialogue':'新台词','seed':0}}
        result = self.client.put('/api/creation-presets/'+saved['id'], headers=self.headers, json=body)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['name'], '更名夜景')
        self.assertEqual(result.json()['revision'], 2)
        self.assertEqual(result.json()['values']['seed'], 0)
        self.assertEqual(self.client.put('/api/creation-presets/'+saved['id'], headers=self.headers, json=body).status_code, 409)
        duplicate = self.create(name='其他预设').json()
        body.update(revision=2,name=duplicate['name'])
        self.assertEqual(self.client.put('/api/creation-presets/'+saved['id'], headers=self.headers, json=body).status_code, 409)
        self.assertEqual(self.client.get('/api/projects/'+project['id']).json()['storyboard'][0]['dialogue'], '原台词')
        initialize()
        records = self.client.get('/api/creation-presets').json()['items']
        self.assertEqual(next(p for p in records if p['id']==saved['id'])['name'], '更名夜景')

    def test_delete_restore_and_name_reuse_are_revision_checked_and_reversible(self):
        saved = self.create().json()
        path = '/api/creation-presets/'+saved['id']
        deleted = self.client.request('DELETE', path, headers=self.headers, json={'revision':1})
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(self.client.get('/api/creation-presets').json()['items'], [])
        self.assertEqual(self.client.put(path, headers=self.headers, json={'revision':1,'name':'旧请求','values':{}}).status_code, 404)
        self.assertEqual(self.client.post(path+'/restore', headers=self.headers, json={'revision':1}).status_code, 409)
        newer = self.create().json()
        self.assertEqual(self.client.post(path+'/restore', headers=self.headers, json={'revision':2}).status_code, 409)
        self.assertEqual(self.client.put('/api/creation-presets/'+newer['id'], headers=self.headers,
            json={'revision':1,'name':'另一份夜景','values':newer['values']}).status_code, 200)
        restored = self.client.post(path+'/restore', headers=self.headers, json={'revision':2})
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()['revision'], 3)
        self.assertEqual(restored.json()['values'], saved['values'])
        self.assertEqual(self.client.request('DELETE', path, headers=self.headers, json={'revision':1}).status_code, 409)

    def test_management_never_exposes_or_changes_another_accounts_presets(self):
        saved = self.create().json()
        uid = self.fixture.apply(username='preset-outsider').json()['id']
        self.fixture.approve(uid, self.headers, role='operator')
        with TestClient(app) as other:
            headers = self.fixture.login('preset-outsider', other)
            path = '/api/creation-presets/'+saved['id']
            self.assertEqual(other.put(path, headers=headers, json={'revision':1,'name':'越权','values':{}}).status_code, 404)
            self.assertEqual(other.request('DELETE', path, headers=headers, json={'revision':1}).status_code, 404)
            self.assertEqual(other.post(path+'/restore', headers=headers, json={'revision':1}).status_code, 404)
        self.assertEqual(self.client.get('/api/creation-presets').json()['items'], [saved])

    def test_readonly_and_csrf_rules_also_cover_updates_and_deletion(self):
        saved = self.create().json()
        path = '/api/creation-presets/'+saved['id']
        self.assertEqual(self.client.put(path, json={'revision':1,'name':'x','values':{}}).status_code, 403)
        self.assertEqual(self.client.request('DELETE', path, json={'revision':1}).status_code, 403)
        uid = self.fixture.apply(username='preset-readonly').json()['id']
        self.fixture.approve(uid, self.headers, role='viewer')
        with TestClient(app) as viewer:
            headers = self.fixture.login('preset-readonly', viewer)
            self.assertEqual(viewer.put(path, headers=headers, json={'revision':1,'name':'x','values':{}}).status_code, 403)
            self.assertEqual(viewer.request('DELETE', path, headers=headers, json={'revision':1}).status_code, 403)
            self.assertEqual(viewer.post(path+'/restore', headers=headers, json={'revision':1}).status_code, 403)

    def test_v10_migration_preserves_ids_names_values_and_creation_time(self):
        saved = self.create().json()
        with db(write=True) as con:
            con.execute('DROP TABLE creation_presets')
            con.execute('''CREATE TABLE creation_presets(id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL REFERENCES users(id),name TEXT NOT NULL COLLATE NOCASE,
                values_json TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(owner_id,name))''')
            con.execute('INSERT INTO creation_presets VALUES (?,?,?,?,?)',
                (saved['id'],'admin-id',saved['name'],json.dumps(saved['values']),saved['created_at']))
        initialize();initialize()
        current = self.client.get('/api/creation-presets?kind=candidate').json()['items'][0]
        for key in ['id','name','values','created_at']:
            self.assertEqual(current[key], saved[key])
        self.assertEqual(current['revision'], 1)
        self.assertEqual(current['updated_at'], saved['created_at'])
        self.assertEqual(current['kind'], 'candidate')
        with db() as con:
            self.assertIsNone(con.execute("SELECT 1 FROM sqlite_master WHERE name='creation_presets_v10'").fetchone())

    def test_storyboard_and_candidate_libraries_are_independent_including_duplicate_names(self):
        story=self.create('相同名称',{'camera':'分镜配置'}).json()
        response=self.client.post('/api/creation-presets',headers=self.headers,json={'name':'相同名称','kind':'candidate','values':{'camera':'抽卡配置','steps':30}})
        self.assertEqual(response.status_code,201,response.text)
        candidate=response.json()
        self.assertEqual(self.client.get('/api/creation-presets?kind=storyboard').json()['items'],[story])
        self.assertEqual(self.client.get('/api/creation-presets?kind=candidate').json()['items'],[candidate])
        self.assertEqual(self.client.put('/api/creation-presets/'+candidate['id'],headers=self.headers,json={'revision':1,'kind':'storyboard','name':'相同名称','values':{}}).status_code,422)
        initialize();initialize()
        self.assertEqual(self.client.get('/api/creation-presets?kind=candidate').json()['items'][0]['values']['camera'],'抽卡配置')

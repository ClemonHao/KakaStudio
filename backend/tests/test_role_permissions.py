"""Role defaults persist and authorize every request, without touching custom overrides."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from unittest.mock import patch
import unittest

from fastapi.testclient import TestClient
from backend.database import db, initialize, PERMISSIONS, ROLES
from backend.main import app


async def idle_worker():
    await asyncio.Event().wait()


class RolePermissionsTest(unittest.TestCase):
    def setUp(self):
        import test_accounts
        self.fixture=test_accounts.AccountsTest()
        self.worker_patch=patch('backend.main.notification_worker',idle_worker)
        self.worker_patch.start();self.fixture.setUp()
        self.client=self.fixture.client;self.headers=self.fixture.login()

    def tearDown(self):
        self.fixture.tearDown();self.worker_patch.stop()

    def change(self,role,permission,enabled,revision=None,client=None,headers=None):
        if revision is None:revision=self.client.get('/api/permissions').json()['roles'][role]['revision']
        return (client or self.client).patch('/api/roles/'+role+'/permissions',headers=headers or self.headers,
            json={'revision':revision,'permission':permission,'enabled':enabled})

    def member(self,name,role='viewer',permissions=None):
        uid=self.fixture.apply(username=name).json()['id']
        result=self.fixture.approve(uid,self.headers,role=role,permissions=permissions)
        self.assertEqual(result.status_code,200,result.text)
        return uid

    def test_role_cell_immediately_changes_existing_session_authorization(self):
        uid=self.member('viewer-one')
        self.fixture.members('aquarium',[uid],self.headers)
        with TestClient(app) as worker:
            headers=self.fixture.login('viewer-one',worker)
            payload={'engineering_id':'aquarium','payload':{'name':'权限即时生效'}}
            self.assertEqual(worker.post('/api/projects',headers=headers,json=payload).status_code,403)
            granted=self.change('viewer','projects.write',True)
            self.assertEqual(granted.status_code,200,granted.text)
            self.assertEqual(granted.json()['affected_users'],1)
            self.assertEqual(worker.post('/api/projects',headers=headers,json=payload).status_code,201)
            self.assertIn('projects.write',worker.get('/api/auth/me').json()['user']['permissions'])
            revoked=self.change('viewer','projects.write',False)
            self.assertEqual(revoked.status_code,200,revoked.text)
            self.assertEqual(worker.post('/api/projects',headers=headers,json=payload).status_code,403)
            self.assertNotIn('projects.write',worker.get('/api/auth/me').json()['user']['permissions'])
            self.assertFalse(worker.get('/api/permissions').json()['can_edit_roles'])

    def test_custom_overrides_and_user_revision_conflicts_are_preserved(self):
        inherited=self.member('inherited')
        custom=self.member('custom-one',permissions=['projects.read','assets.read'])
        before={u['id']:u for u in self.client.get('/api/users').json()['items']}
        response=self.change('viewer','assets.write',True)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['affected_users'],1)
        after={u['id']:u for u in self.client.get('/api/users').json()['items']}
        self.assertIn('assets.write',after[inherited]['permissions'])
        self.assertEqual(after[custom]['permissions'],['projects.read','assets.read'])
        self.assertEqual(after[custom]['revision'],before[custom]['revision'])
        self.assertEqual(after[inherited]['revision'],before[inherited]['revision']+1)
        old=before[inherited]
        stale=self.client.patch('/api/users/'+inherited,headers=self.headers,json={
            'revision':old['revision'],'display_name':old['display_name'],'status':'active','role':'viewer'})
        self.assertEqual(stale.status_code,409)
        with TestClient(app) as worker:
            self.fixture.login('custom-one',worker)
            self.assertNotIn('assets.write',worker.get('/api/auth/me').json()['user']['permissions'])

    def test_initialize_never_resets_saved_role_defaults(self):
        self.assertEqual(self.change('reviewer','generation.submit',True).status_code,200)
        expected=self.client.get('/api/permissions').json()['roles']['reviewer']
        initialize();initialize()
        actual=self.client.get('/api/permissions').json()['roles']['reviewer']
        self.assertEqual(actual,expected)
        self.assertNotIn('generation.submit',ROLES['reviewer']['permissions'])
        uid=self.member('new-reviewer',role='reviewer')
        current=next(user for user in self.client.get('/api/users').json()['items'] if user['id']==uid)
        self.assertIn('generation.submit',current['permissions'])

    def test_admin_recovery_and_existing_admin_only_engineering_rule(self):
        self.assertEqual(self.change('admin','users.manage',False).status_code,403)
        self.assertEqual(self.change('admin','projects.read',False).status_code,403)
        self.assertEqual(self.change('operator','engineering.manage',True).status_code,403)
        catalog=self.client.get('/api/permissions').json()
        self.assertEqual(set(catalog['roles']['admin']['permissions']),set(PERMISSIONS))
        self.assertFalse(catalog['roles']['admin']['editable'])
        self.assertIn('engineering.manage',catalog['roles']['operator']['locked_permissions'])
        self.assertNotIn('engineering.manage',catalog['roles']['operator']['permissions'])

    def test_only_admin_can_edit_roles_and_writes_require_csrf_and_same_origin(self):
        self.member('delegated',role='operator',permissions=['users.manage','projects.read'])
        with TestClient(app) as worker:
            headers=self.fixture.login('delegated',worker)
            response=self.change('viewer','assets.write',True,client=worker,headers=headers)
            self.assertEqual(response.status_code,403)
            self.assertFalse(worker.get('/api/permissions').json()['can_edit_roles'])
        payload={'revision':1,'permission':'assets.write','enabled':True}
        url='/api/roles/viewer/permissions'
        self.assertEqual(self.client.patch(url,json=payload).status_code,403)
        self.assertEqual(self.client.patch(url,json=payload,headers={**self.headers,'Origin':'https://foreign.example'}).status_code,403)
        self.client.post('/api/auth/logout',headers=self.headers)
        self.assertEqual(self.client.patch(url,json=payload,headers=self.headers).status_code,401)

    def test_concurrent_edits_conflict_and_noop_does_not_duplicate_audit(self):
        revision=self.client.get('/api/permissions').json()['roles']['viewer']['revision']
        def change(permission):return self.change('viewer',permission,True,revision=revision)
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses=list(pool.map(change,['projects.write','assets.write']))
        self.assertEqual(sorted(response.status_code for response in responses),[200,409])
        successful=next(response.json() for response in responses if response.status_code==200)
        permission=next(p for p in ['projects.write','assets.write'] if p in successful['definition']['permissions'])
        self.assertEqual(self.change('viewer',permission,True).json()['affected_users'],0)
        with db() as con:
            rows=con.execute("SELECT * FROM audit WHERE action='role.permission_updated'").fetchall()
        self.assertEqual(len(rows),1)
        detail=json.loads(rows[0]['detail'])
        self.assertEqual(detail['permission'],permission)
        self.assertFalse(detail['before']);self.assertTrue(detail['enabled'])

    def test_owner_qualification_removal_clears_only_inherited_assignments(self):
        inherited=self.member('role-owner',role='lead')
        custom=self.member('custom-owner',role='lead',permissions=['engineering.owner','projects.read'])
        ids=[]
        for index,owner in enumerate([inherited,custom]):
            response=self.client.post('/api/engineering-projects',headers=self.headers,json={
                'name':'工程'+str(index),'theme':'资格变更','owner_user_id':owner})
            self.assertEqual(response.status_code,201,response.text)
            ids.append(response.json()['id'])
        response=self.change('lead','engineering.owner',False)
        self.assertEqual(response.status_code,200,response.text)
        projects={project['id']:project for project in self.client.get('/api/engineering-projects').json()['items']}
        self.assertIsNone(projects[ids[0]]['owner_user_id'])
        self.assertEqual(projects[ids[0]]['owner'],'')
        self.assertEqual(projects[ids[1]]['owner_user_id'],custom)
        candidates={user['id'] for user in self.client.get('/api/engineering-projects/owner-candidates').json()['items']}
        self.assertNotIn(inherited,candidates);self.assertIn(custom,candidates)

    def test_invalid_permissions_and_roles_cannot_mutate_catalog(self):
        before=self.client.get('/api/permissions').json()
        for changes in [{'permission':'unknown'},{'revision':0},{'enabled':'true'}]:
            response=self.client.patch('/api/roles/viewer/permissions',headers=self.headers,json={
                'permission':'assets.write','revision':1,'enabled':True,**changes})
            self.assertEqual(response.status_code,422,response.text)
        response=self.client.patch('/api/roles/unknown/permissions',headers=self.headers,json={
            'permission':'assets.write','revision':1,'enabled':True})
        self.assertEqual(response.status_code,404)
        self.assertEqual(self.client.get('/api/permissions').json(),before)

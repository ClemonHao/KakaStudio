import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend import database
from backend.database import db, initialize, now, password_hash
from backend.main import app
from backend import main

PASSWORD = 'Testing-password-2026'
HASHED = password_hash(PASSWORD)

class AccountsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'test.sqlite3'
        self.group_env = patch.dict(os.environ, {
            'KAKA_NOTIFICATION_GROUPS_CONFIG':str(Path(self.temp.name)/'groups.yaml'),
            'KAKA_EMAIL_CONFIG':str(Path(self.temp.name)/'email.yaml'), 'SERVERCHAN_SENDKEY':'','KAKA_NOTIFICATION_ROUTING':'groups'})
        self.group_env.start()
        self.patch = patch.object(database, 'DB_PATH', self.path)
        self.patch.start()
        self.surface_patch = patch.object(main, 'SURFACE', 'combined')
        self.surface_patch.start()
        initialize()
        with db(write=True) as c:
            c.execute('INSERT INTO users(id,username,display_name,password_hash,status,role,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)', ('admin-id','admin','Admin',HASHED,'active','admin',now(),now()))
        self.client = TestClient(app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None,None,None)
        self.group_env.stop()
        self.surface_patch.stop()
        self.patch.stop()
        self.temp.cleanup()

    def test_only_director_document_allows_same_origin_framing(self):
        director = self.client.get('/director/index.html')
        self.assertEqual(director.status_code, 200)
        self.assertEqual(director.headers['x-frame-options'], 'SAMEORIGIN')
        self.assertEqual(director.headers['content-security-policy'], "frame-ancestors 'self'")
        for path in ('/index.html', '/admin.html', '/api/health', '/director/missing.html'):
            self.assertEqual(self.client.get(path).headers['x-frame-options'], 'DENY')

    def login(self, username='admin', client=None):
        client = client or self.client
        r = client.post('/api/auth/login',json={'username':username,'password':PASSWORD})
        self.assertEqual(r.status_code,200,r.text)
        return {'X-CSRF-Token':r.json()['csrf_token']}

    def test_project_status_notification_is_transactional_and_secret_free(self):
        from backend import notifications
        h=self.login()
        with patch.object(notifications,'configured',return_value=True), patch.object(notifications,'claim_next',return_value=None):
            p=self.client.post('/api/projects',headers=h,json={'engineering_id':'aquarium','payload':{'name':'通知验收'}}).json()
            with db() as con:
                self.assertEqual(con.execute('SELECT COUNT(*) FROM notification_outbox').fetchone()[0],0)
            body={'engineering_id':'aquarium','revision':p['_serverRevision'],'payload':{**p,'status':'待审核'}}
            r=self.client.put('/api/projects/'+p['id'],headers=h,json=body)
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(self.client.put('/api/projects/'+p['id'],headers=h,json=body).status_code,409)
            body['revision']=r.json()['_serverRevision']
            self.assertEqual(self.client.put('/api/projects/'+p['id'],headers=h,json=body).status_code,200)
            with db() as con:
                rows=con.execute('SELECT * FROM notification_outbox').fetchall()
                self.assertEqual(len(rows),1)
                self.assertIn('草稿 → 待审核',rows[0]['body'])
                self.assertIn('Admin',rows[0]['body'])
            result=self.client.get('/api/integrations/serverchan/status')
            self.assertEqual(result.status_code,200)
            self.assertNotIn('body',result.json()['items'][0])
            self.client.post('/api/auth/logout',headers=h)
            self.assertEqual(self.client.get('/api/integrations/serverchan/status').status_code,401)

    def apply(self, username='worker', **extra):
        data={'username':username,'display_name':'Worker','password':PASSWORD,'reason':'制作首月视频'}
        data.update(extra)
        return self.client.post('/api/auth/applications',json=data)

    def approve(self, uid, headers, permissions=None, role='operator'):
        u=next(x for x in self.client.get('/api/users').json()['items'] if x['id']==uid)
        return self.client.patch('/api/users/'+uid,headers=headers,json={'revision':u['revision'],'display_name':u['display_name'],'status':'active','role':role,'permissions':permissions,'admin_note':'Approved'})

    def members(self,eid,uids,headers):
        revision=self.client.get('/api/engineering-projects/'+eid+'/members').json()['revision']
        r=self.client.put('/api/engineering-projects/'+eid+'/members',headers=headers,json={'revision':revision,'member_user_ids':uids})
        self.assertEqual(r.status_code,200,r.text)
        return r.json()

    def test_nonmember_cannot_read_write_or_import_engineering_content(self):
        uid=self.apply().json()['id'];h=self.login();self.approve(uid,h,role='operator')
        p=self.client.get('/api/projects').json()['items'][0]
        with TestClient(app) as worker:
            wh=self.login('worker',worker)
            self.assertEqual(worker.get('/api/engineering-projects').json()['items'],[])
            self.assertEqual(worker.get('/api/projects').json()['items'],[])
            for path in ['/api/projects/'+p['id'],'/api/projects?engineering_id=aquarium','/api/engineering-projects/aquarium/access']:
                self.assertEqual(worker.get(path).status_code,404,path)
            self.assertEqual(worker.post('/api/projects',headers=wh,json={'engineering_id':'aquarium','payload':{'name':'越权'}}).status_code,404)
            self.assertEqual(worker.put('/api/projects/'+p['id'],headers=wh,json={'engineering_id':'aquarium','revision':1,'payload':{'name':'越权'}}).status_code,404)
            self.assertEqual(worker.post('/api/projects/import-legacy',headers=wh,json={'id':p['id'],'engineering_id':'aquarium','payload':{'name':'越权'}}).status_code,404)
            self.assertEqual(worker.post('/api/generation/jobs',headers=wh,json=self.job_body()).status_code,404)
            self.assertEqual(worker.get('/api/engineering-projects/member-candidates').status_code,403)
            self.assertEqual(worker.get('/api/engineering-projects/aquarium/characters').status_code,404)
            self.assertEqual(worker.get('/assets/characters/lele.png').status_code,404)
            self.assertEqual(worker.put('/api/engineering-projects/aquarium/members',headers=wh,json={'revision':1,'member_user_ids':[uid]}).status_code,403)

    def test_private_demo_content_is_not_in_public_static_files(self):
        body=self.client.get('/content.js').text
        self.assertNotIn('AQ-M01-E01',body)
        self.assertNotIn('personality',body)
        self.assertEqual(self.client.get('/assets/characters/lele.png').status_code,401)
        h=self.login()
        self.assertEqual(self.client.get('/assets/characters/lele.png').status_code,200)
        self.assertEqual(len(self.client.get('/api/engineering-projects/aquarium/characters').json()['items']),6)
        self.assertEqual(self.client.get('/assets/characters/../characters/lele.png').status_code,200)

    def test_membership_intersects_role_permissions_and_revokes_live(self):
        uid=self.apply().json()['id'];h=self.login();self.approve(uid,h,role='operator')
        self.members('aquarium',[uid],h)
        e=self.client.post('/api/engineering-projects',headers=h,json={'name':'私有工程','theme':'隐藏主题'}).json()
        hidden=self.client.post('/api/projects',headers=h,json={'engineering_id':e['id'],'payload':{'name':'隐藏项目'}}).json()
        with TestClient(app) as worker:
            wh=self.login('worker',worker)
            self.assertEqual(worker.get('/api/auth/me').json()['user']['engineering_ids'],['aquarium'])
            self.assertEqual([x['id'] for x in worker.get('/api/engineering-projects').json()['items']],['aquarium'])
            self.assertNotIn(hidden['id'],[x['id'] for x in worker.get('/api/projects').json()['items']])
            self.assertEqual(worker.get('/api/projects/'+hidden['id']).status_code,404)
            created=worker.post('/api/projects',headers=wh,json={'engineering_id':'aquarium','payload':{'name':'授权制作'}})
            self.assertEqual(created.status_code,201,created.text)
            job=worker.post('/api/generation/jobs',headers=wh,json=self.job_body())
            self.assertEqual(job.status_code,201,job.text)
            jid=job.json()['id']
            self.members('aquarium',[],h)
            initialize()
            self.assertEqual(worker.get('/api/auth/me').json()['user']['engineering_ids'],[])
            self.assertEqual(worker.get('/api/projects').json()['items'],[])
            self.assertEqual(worker.get('/api/generation/jobs').json()['items'],[])
            for path in ['/api/generation/jobs/'+jid,'/api/generation/jobs/'+jid+'/candidates','/api/generation/jobs?engineering_id=aquarium']:
                self.assertEqual(worker.get(path).status_code,404)
            for operation in ['cancel','dispatch','retry']:
                self.assertEqual(worker.post('/api/generation/jobs/'+jid+'/'+operation,headers=wh).status_code,404)
            self.assertEqual(worker.post('/api/generation/jobs',headers=wh,json=self.job_body()).status_code,404)
        self.members('aquarium',[uid],h)
        self.approve(uid,h,role='viewer')
        with TestClient(app) as viewer:
            vh=self.login('worker',viewer)
            self.assertTrue(viewer.get('/api/projects').json()['items'])
            self.assertEqual(viewer.post('/api/projects',headers=vh,json={'engineering_id':'aquarium','payload':{'name':'只读越权'}}).status_code,403)

    def test_generation_manager_and_system_permissions_do_not_bypass_scope(self):
        uid=self.apply().json()['id'];h=self.login()
        self.approve(uid,h,permissions=['projects.read','projects.write','generation.read','generation.submit','generation.manage','reviews.write','system.manage'])
        self.members('aquarium',[uid],h)
        e=self.client.post('/api/engineering-projects',headers=h,json={'name':'保密工程','theme':'保密'}).json()
        p=self.client.post('/api/projects',headers=h,json={'engineering_id':e['id'],'payload':{'name':'保密视频'}}).json()
        body={**self.job_body(),'project_id':p['id'],'engineering_id':e['id']}
        j=self.client.post('/api/generation/jobs',headers=h,json=body).json()
        with TestClient(app) as worker:
            wh=self.login('worker',worker)
            self.assertNotIn(j['id'],[x['id'] for x in worker.get('/api/generation/jobs').json()['items']])
            self.assertEqual(worker.get('/api/generation/jobs/'+j['id']).status_code,404)
            self.assertEqual(worker.post('/api/generation/jobs/'+j['id']+'/selection',headers=wh,json={'candidate_id':'any'}).status_code,404)
            self.assertEqual(worker.get('/api/integrations/serverchan/status').json()['items'],[])
            audits=worker.get('/api/audit').json()['items']
            self.assertFalse(any(x['target'] in [e['id'],p['id'],j['id']] for x in audits))
            self.assertEqual(worker.post('/api/generation/jobs',headers=wh,json=body).status_code,404)
            self.assertEqual(worker.post('/api/projects/import-legacy',headers=wh,json={'id':p['id'],'engineering_id':'aquarium','payload':{'name':'绕过工程检查'}}).status_code,404)
        self.members(e['id'],[uid],h)
        with TestClient(app) as worker:
            self.login('worker',worker)
            self.assertEqual(worker.get('/api/generation/jobs/'+j['id']).status_code,200)
        # Moving a project transfers task scope, including when the job owner
        # remains a member only of the source engineering group.
        p2=self.client.get('/api/projects/'+p['id']).json()
        self.client.put('/api/projects/'+p['id'],headers=h,json={'engineering_id':'aquarium','revision':p2['_serverRevision'],'payload':{'name':p2['name']}})
        self.members(e['id'],[],h)
        with TestClient(app) as worker:
            self.login('worker',worker)
            self.assertEqual(worker.get('/api/generation/jobs/'+j['id']).status_code,200)

    def test_member_management_conflicts_and_owner_access(self):
        uid=self.apply().json()['id'];h=self.login();self.approve(uid,h,role='lead')
        e=self.client.post('/api/engineering-projects',headers=h,json={'name':'负责人范围','theme':'测试','owner_user_id':uid}).json()
        with TestClient(app) as worker:
            wh=self.login('worker',worker)
            self.assertEqual(worker.get('/api/engineering-projects/'+e['id']+'/access').status_code,200)
            self.assertEqual(worker.get('/api/engineering-projects/'+e['id']+'/members').status_code,403)
        rev=self.client.get('/api/engineering-projects/'+e['id']+'/members').json()['revision']
        self.assertEqual(self.client.put('/api/engineering-projects/'+e['id']+'/members',headers=h,json={'revision':rev,'member_user_ids':['missing']}).status_code,422)
        self.assertEqual(self.client.put('/api/engineering-projects/'+e['id']+'/members',headers=h,json={'revision':rev,'member_user_ids':[uid,uid]}).status_code,422)
        self.assertEqual(self.client.put('/api/engineering-projects/'+e['id']+'/members',json={'revision':rev,'member_user_ids':[]}).status_code,403)
        self.members(e['id'],[],h)
        self.assertEqual(self.client.put('/api/engineering-projects/'+e['id']+'/members',headers=h,json={'revision':rev,'member_user_ids':[uid]}).status_code,409)
        # Changing the owner removes implicit access from the previous owner.
        latest=self.client.get('/api/engineering-projects/'+e['id']+'/members').json()['revision']
        self.assertEqual(self.client.patch('/api/engineering-projects/'+e['id']+'/owner',headers=h,json={'revision':latest,'owner_user_id':'admin-id'}).status_code,200)
        with TestClient(app) as worker:
            self.login('worker',worker)
            self.assertEqual(worker.get('/api/engineering-projects/'+e['id']+'/access').status_code,404)

    def test_member_migration_is_once_and_disabled_accounts_are_rejected(self):
        uid=self.apply(username='hao').json()['id'];h=self.login();self.approve(uid,h,role='operator')
        # Simulate the upgrade from schema 5 in this isolated database.
        with db(write=True) as con:
            con.execute('DROP TABLE engineering_members')
        initialize()
        self.assertIn(uid,[u['id'] for u in self.client.get('/api/engineering-projects/aquarium/members').json()['items']])
        self.members('aquarium',[],h)
        initialize()
        self.assertEqual(self.client.get('/api/engineering-projects/aquarium/members').json()['items'],[])
        user=next(u for u in self.client.get('/api/users').json()['items'] if u['id']==uid)
        self.client.patch('/api/users/'+uid,headers=h,json={'revision':user['revision'],'display_name':'Hao','role':'operator','status':'disabled'})
        rev=self.client.get('/api/engineering-projects/aquarium/members').json()['revision']
        self.assertEqual(self.client.put('/api/engineering-projects/aquarium/members',headers=h,json={'revision':rev,'member_user_ids':[uid]}).status_code,422)

    def test_registration_cannot_escalate_and_requires_approval(self):
        self.assertEqual(self.apply(role='admin').status_code,422)
        r=self.apply();self.assertEqual(r.status_code,201)
        uid=r.json()['id']
        self.assertEqual(self.client.post('/api/auth/login',json={'username':'worker','password':PASSWORD}).status_code,403)
        h=self.login();r=self.approve(uid,h)
        self.assertEqual(r.status_code,200,r.text)
        self.client.post('/api/auth/logout',headers=h)
        h=self.login('worker')
        self.assertEqual(self.client.get('/api/users').status_code,403)
        self.assertEqual(self.client.get('/api/auth/me').json()['user']['role'],'operator')
        with db() as c:
            stored=c.execute('SELECT password_hash FROM users WHERE id=?',(uid,)).fetchone()[0]
            self.assertNotEqual(stored,PASSWORD)

    def test_csrf_origin_and_last_admin_protection(self):
        h=self.login()
        admin=self.client.get('/api/users').json()['items'][0]
        body={'revision':admin['revision'],'display_name':'Admin','status':'disabled','role':'admin'}
        self.assertEqual(self.client.patch('/api/users/admin-id',json=body).status_code,403)
        self.assertEqual(self.client.patch('/api/users/admin-id',json=body,headers=h).status_code,409)
        self.assertEqual(self.client.post('/api/auth/logout',headers={**h,'Origin':'https://foreign.example'}).status_code,403)
        self.assertEqual(self.client.post('/api/auth/login',json={'username':'admin','password':PASSWORD},headers={'Origin':'https://foreign.example'}).status_code,403)

    def test_permissions_persist_revision_conflicts_and_live_changes(self):
        uid=self.apply().json()['id'];h=self.login()
        r=self.approve(uid,h,permissions=['projects.read','generation.read'])
        self.assertEqual(r.status_code,200,r.text)
        updated=r.json()
        self.assertEqual(updated['permission_mode'],'custom')
        body={'revision':1,'display_name':'Worker','status':'active','role':'viewer'}
        self.assertEqual(self.client.patch('/api/users/'+uid,json=body,headers=h).status_code,409)
        initialize()  # Reopen storage; initialization never resets existing users/permissions.
        with TestClient(app) as worker:
            wh=self.login('worker',worker)
            self.assertEqual(worker.get('/api/auth/me').json()['user']['permissions'],['projects.read','generation.read'])
            self.assertEqual(worker.post('/api/generation/jobs',json=self.job_body(),headers=wh).status_code,403)
            body={'revision':updated['revision'],'display_name':'Worker','status':'disabled','role':'operator'}
            self.assertEqual(self.client.patch('/api/users/'+uid,json=body,headers=h).status_code,200)
            self.assertEqual(worker.get('/api/auth/me').status_code,401)

    def job_body(self):
        return {'project_id':'AQ-M01-E01','candidate_count':4,'parameters':{'prompt':'卡卡静静坐在池边','steps':50,'seed':100,'duration_seconds':10},'idempotency_key':'test-job-key-123'}

    def test_job_contract_idempotency_ownership_and_disabled_dispatch(self):
        uid=self.apply().json()['id'];h=self.login();self.approve(uid,h)
        r=self.client.post('/api/generation/jobs',headers=h,json=self.job_body())
        self.assertEqual(r.status_code,201,r.text);j=r.json()
        self.assertEqual(j['status'],'awaiting_configuration')
        same=self.client.post('/api/generation/jobs',headers=h,json=self.job_body())
        self.assertEqual(same.json()['id'],j['id'])
        changed=self.job_body();changed['candidate_count']=3
        self.assertEqual(self.client.post('/api/generation/jobs',headers=h,json=changed).status_code,409)
        self.assertEqual(self.client.post('/api/generation/jobs/'+j['id']+'/dispatch',headers=h).status_code,501)
        self.assertEqual(self.client.get('/api/generation/jobs/'+j['id']+'/candidates').json()['items'],[])
        with TestClient(app) as worker:
            self.login('worker',worker)
            self.assertEqual(worker.get('/api/generation/jobs/'+j['id']).status_code,404)
        self.assertEqual(self.client.post('/api/generation/jobs/'+j['id']+'/cancel',headers=h).json()['status'],'cancelled')
        self.assertEqual(self.client.post('/api/generation/jobs/'+j['id']+'/dispatch',headers=h).status_code,409)

    def test_password_change_revokes_sessions(self):
        h=self.login()
        with TestClient(app) as other:
            self.login(client=other)
            r=self.client.post('/api/auth/password',headers=h,json={'current_password':PASSWORD,'new_password':'Changed-password-2026'})
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(other.get('/api/auth/me').status_code,401)
            self.assertEqual(self.client.get('/api/auth/me').status_code,401)

    def test_rate_limit_rejects_repeated_password_guesses(self):
        for _ in range(10):
            self.assertEqual(self.client.post('/api/auth/login',json={'username':'admin','password':'incorrect'}).status_code,401)
        self.assertEqual(self.client.post('/api/auth/login',json={'username':'admin','password':PASSWORD}).status_code,429)

    def test_user_and_admin_surfaces_are_separate(self):
        uid=self.apply().json()['id'];h=self.login();self.approve(uid,h,role='viewer')
        with patch.object(main,'SURFACE','user'):
            self.assertNotIn('data-surface="admin"',self.client.get('/').text)
            self.assertEqual(self.client.get('/api/users').status_code,404)
            self.assertEqual(self.client.get('/admin.html').status_code,404)
        with patch.object(main,'SURFACE','admin'):
            self.assertIn('data-surface="admin"',self.client.get('/').text)
            self.assertIn('data-surface="admin"',self.client.get('/index.html').text)
            self.assertEqual(self.apply(username='another').status_code,404)
            self.assertEqual(self.client.post('/api/auth/login',json={'username':'worker','password':PASSWORD}).status_code,403)
            self.assertEqual(self.client.get('/api/users').status_code,200)

    def test_public_static_does_not_expose_database_or_credentials(self):
        self.assertEqual(self.client.get('/api/users').status_code,401)
        self.assertEqual(self.client.get('/api/auth/me').status_code,401)
        for path in ['/.local/bootstrap-admin.txt','/.local/kaka.sqlite3','/backend/main.py','/../.local/kaka.sqlite3']:
            self.assertEqual(self.client.get(path).status_code,404)
        self.assertEqual(self.client.get('/api/not-real').status_code,404)
        spec=self.client.get('/api/openapi.json').json()
        for path in ['/api/users/{uid}','/api/generation/jobs','/api/generation/assets','/api/integrations/comfyui/status']:
            self.assertIn(path,spec['paths'])


    def test_engineering_hierarchy_and_project_conflicts(self):
        h=self.login()
        groups=self.client.get('/api/engineering-projects').json()['items']
        self.assertEqual(groups[0]['id'],'aquarium')
        self.assertEqual(groups[0]['project_count'],4)
        e=self.client.post('/api/engineering-projects',headers=h,json={'name':'品牌工程','theme':'品牌宣传'}).json()
        self.assertEqual(self.client.get('/api/projects',params={'engineering_id':e['id']}).json()['items'],[])
        p=self.client.post('/api/projects',headers=h,json={'engineering_id':e['id'],'payload':{'name':'品牌第一集'}}).json()
        self.assertNotIn('script',p)
        self.assertEqual(p['engineering_id'],e['id'])
        data={'engineering_id':e['id'],'revision':p['_serverRevision'],'payload':{'name':'修改后的项目'}}
        self.assertEqual(self.client.put('/api/projects/'+p['id'],headers=h,json=data).status_code,200)
        self.assertEqual(self.client.put('/api/projects/'+p['id'],headers=h,json=data).status_code,409)
        e=self.client.patch('/api/engineering-projects/'+e['id'],headers=h,json={'name':e['name'],'theme':e['theme'],'status':'archived','revision':e['revision']}).json()
        self.assertEqual(self.client.post('/api/projects',headers=h,json={'engineering_id':e['id'],'payload':{'name':'不应创建'}}).status_code,409)
        self.assertEqual(self.client.patch('/api/engineering-projects/'+e['id'],headers=h,json={'name':e['name'],'theme':e['theme'],'status':'active','revision':e['revision']}).status_code,200)

    def test_legacy_import_is_idempotent_and_preserves_script(self):
        h=self.login()
        p=self.client.get('/api/projects').json()['items'][0]
        self.assertTrue(p['script'])
        payload={k:v for k,v in p.items() if k not in ['id','engineering_id','_serverRevision']}
        payload['name']='本机已修改的原项目'
        data={'id':p['id'],'engineering_id':'aquarium','payload':payload}
        r=self.client.post('/api/projects/import-legacy',headers=h,json=data).json()
        self.assertEqual(r['name'],payload['name'])
        payload['name']='另一台机器的旧数据'
        r2=self.client.post('/api/projects/import-legacy',headers=h,json=data).json()
        self.assertEqual(r2['name'],r['name'])
        initialize()
        self.assertEqual(len(self.client.get('/api/projects').json()['items']),4)

    def test_engineering_permissions_and_project_move(self):
        uid=self.apply().json()['id'];h=self.login();self.approve(uid,h,role='operator')
        e=self.client.post('/api/engineering-projects',headers=h,json={'name':'另一主题','theme':'产品展示'}).json()
        self.members('aquarium',[uid],h)
        self.members(e['id'],[uid],h)
        p=self.client.get('/api/projects').json()['items'][0]
        with TestClient(app) as operator:
            oh=self.login('worker',operator)
            self.assertEqual(operator.post('/api/engineering-projects',headers=oh,json={'name':'越权','theme':'越权'}).status_code,403)
            self.assertEqual(operator.put('/api/projects/'+p['id'],headers=oh,json={'engineering_id':e['id'],'revision':p['_serverRevision'],'payload':{'name':p['name']}}).status_code,403)
            self.assertEqual(operator.post('/api/projects',headers=oh,json={'engineering_id':e['id'],'payload':{'name':'授权创作'}}).status_code,201)
        data={'engineering_id':e['id'],'revision':p['_serverRevision'],'payload':{k:v for k,v in p.items() if k not in ['id','engineering_id','_serverRevision']}}
        self.assertEqual(self.client.put('/api/projects/'+p['id'],headers=h,json=data).status_code,200)
        self.assertEqual(len(self.client.get('/api/projects',params={'engineering_id':'aquarium'}).json()['items']),3)
        self.assertEqual(self.client.post('/api/projects',headers=h,json={'engineering_id':'missing','payload':{'name':'无工程'}}).status_code,404)
        with patch.object(main,'SURFACE','user'):
            self.assertEqual(self.client.post('/api/engineering-projects',headers=h,json={'name':'用户端管理员工程','theme':'测试'}).status_code,201)

    def test_generation_engineering_contract(self):
        h=self.login()
        p=self.client.get('/api/projects').json()['items'][0]
        e=self.client.post('/api/engineering-projects',headers=h,json={'name':'其他','theme':'其他'}).json()
        data={'project_id':p['id'],'engineering_id':e['id'],'parameters':{'prompt':'测试画面'},'idempotency_key':'engineering-test-001'}
        self.assertEqual(self.client.post('/api/generation/jobs',headers=h,json=data).status_code,422)
        data['engineering_id']='aquarium'
        r=self.client.post('/api/generation/jobs',headers=h,json=data)
        self.assertEqual(r.status_code,201,r.text)
        self.assertEqual(r.json()['engineering_id'],'aquarium')
        self.assertEqual(self.client.get('/api/generation/jobs',params={'engineering_id':e['id']}).json()['items'],[])

    def test_assign_engineering_owner(self):
        h=self.login()
        e=self.client.get('/api/engineering-projects').json()['items'][0]
        uid=self.apply(username='leadperson',display_name='Xie').json()['id'];self.approve(uid,h,role='lead')
        data={'owner_user_id':uid,'revision':e['revision']}
        r=self.client.patch('/api/engineering-projects/aquarium/owner',headers=h,json=data)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()['owner'],'Xie')
        self.assertEqual(r.json()['name'],e['name'])
        self.assertEqual(self.client.patch('/api/engineering-projects/aquarium/owner',headers=h,json=data).status_code,409)
        data={'owner_user_id':'  ','revision':r.json()['revision']}
        self.assertEqual(self.client.patch('/api/engineering-projects/aquarium/owner',headers=h,json=data).status_code,422)
        self.assertEqual(self.client.patch('/api/engineering-projects/aquarium/owner',json={'owner_user_id':'missing-user','revision':r.json()['revision']}).status_code,403)
        uid=self.apply().json()['id'];self.approve(uid,h,role='operator')
        with TestClient(app) as operator:
            oh=self.login('worker',operator)
            self.assertEqual(operator.patch('/api/engineering-projects/aquarium/owner',headers=oh,json={'owner_user_id':'missing-user','revision':r.json()['revision']}).status_code,403)
        with patch.object(main,'SURFACE','user'):
            self.assertEqual(self.client.patch('/api/engineering-projects/aquarium/owner',headers=h,json={'owner_user_id':'missing-user','revision':r.json()['revision']}).status_code,422)

    def test_only_active_qualified_registered_users_can_be_owners(self):
        h=self.login()
        operator_id=self.apply(username='maker').json()['id'];self.approve(operator_id,h,role='operator')
        lead_id=self.apply(username='leader').json()['id'];self.approve(lead_id,h,role='lead')
        pending_id=self.apply(username='waiting').json()['id']
        candidates=self.client.get('/api/engineering-projects/owner-candidates').json()['items']
        ids={u['id'] for u in candidates}
        self.assertIn(lead_id,ids)
        self.assertNotIn(operator_id,ids)
        self.assertNotIn(pending_id,ids)
        e=self.client.get('/api/engineering-projects').json()['items'][0]
        url='/api/engineering-projects/aquarium/owner'
        for invalid in [operator_id,pending_id,'missing-user']:
            self.assertEqual(self.client.patch(url,headers=h,json={'owner_user_id':invalid,'revision':e['revision']}).status_code,422)
            self.assertEqual(self.client.post('/api/engineering-projects',headers=h,json={'name':'无效负责人','theme':'测试','owner_user_id':invalid}).status_code,422)
            self.assertEqual(self.client.patch('/api/engineering-projects/aquarium',headers=h,json={'name':e['name'],'theme':e['theme'],'revision':e['revision'],'owner_user_id':invalid}).status_code,422)
        self.assertEqual(self.client.patch(url,headers=h,json={'owner':'任意姓名','revision':e['revision']}).status_code,422)
        assigned=self.client.patch(url,headers=h,json={'owner_user_id':lead_id,'revision':e['revision']})
        self.assertEqual(assigned.status_code,200)
        self.approve(lead_id,h,role='viewer')
        e=self.client.get('/api/engineering-projects').json()['items'][0]
        self.assertIsNone(e['owner_user_id'])
        self.assertEqual(e['owner'],'')
        self.assertNotIn(lead_id,{u['id'] for u in self.client.get('/api/engineering-projects/owner-candidates').json()['items']})
        self.assertNotIn(operator_id,{u['id'] for u in self.client.get('/api/engineering-projects/owner-candidates').json()['items']})
        from backend.database import ROLES
        self.assertTrue(set(ROLES['viewer']['permissions']) < set(ROLES['operator']['permissions']) < set(ROLES['lead']['permissions']))

    def test_engineering_list_completion_and_delivery_counts(self):
        h=self.login()
        eid=self.client.post('/api/engineering-projects',headers=h,json={'name':'数量测试','theme':'测试'}).json()['id']
        for name,status,delivery in [('待审核','待审核',None),('完成待交付','已完成','pending'),('完成已交付','已完成','delivered'),('旧完成','已完成',None),('草稿','草稿',None)]:
            payload={'name':name,'status':status}
            if delivery:payload['delivery_status']=delivery
            r=self.client.post('/api/projects',headers=h,json={'engineering_id':eid,'payload':payload})
            self.assertEqual(r.status_code,201,r.text)
        e=next(e for e in self.client.get('/api/engineering-projects').json()['items'] if e['id']==eid)
        self.assertEqual((e['project_count'],e['pending_count'],e['completed_count'],e['pending_delivery_count']),(5,1,3,2))

    def test_engineering_management_requires_admin_role_on_both_surfaces(self):
        h=self.login()
        uid=self.apply(username='custommanager').json()['id']
        self.approve(uid,h,permissions=['engineering.manage','projects.read','projects.write'],role='operator')
        with TestClient(app) as worker:
            wh=self.login('custommanager',worker)
            with patch.object(main,'SURFACE','user'):
                self.assertEqual(worker.post('/api/engineering-projects',headers=wh,json={'name':'越权工程','theme':'测试'}).status_code,403)
                self.assertEqual(worker.get('/api/engineering-projects/owner-candidates').status_code,403)
                self.assertEqual(worker.patch('/api/engineering-projects/aquarium',headers=wh,json={'name':'越权修改','theme':'测试','revision':1}).status_code,403)
                self.assertEqual(worker.patch('/api/engineering-projects/aquarium/owner',headers=wh,json={'owner_user_id':'admin-id','revision':1}).status_code,403)
        for surface in ['user','admin']:
            with patch.object(main,'SURFACE',surface):
                self.assertEqual(self.client.post('/api/engineering-projects',headers=h,json={'name':surface+'工程','theme':'测试','owner_user_id':'admin-id'}).status_code,201)

    def test_move_preserves_video_document_and_reassigns_tasks(self):
        h=self.login()
        target=self.client.post('/api/engineering-projects',headers=h,json={'name':'目标工程','theme':'新主题'}).json()
        p=self.client.get('/api/projects',params={'engineering_id':'aquarium'}).json()['items'][0]
        payload={k:v for k,v in p.items() if k not in ['id','engineering_id','_serverRevision']}
        job=self.client.post('/api/generation/jobs',headers=h,json={'project_id':p['id'],'engineering_id':'aquarium','parameters':{'prompt':'移动关联任务验证'},'idempotency_key':'move-linked-job-001'}).json()
        body={'engineering_id':target['id'],'payload':payload,'revision':p['_serverRevision']}
        result=self.client.put('/api/projects/'+p['id'],headers=h,json=body)
        self.assertEqual(result.status_code,200,result.text)
        moved=result.json()
        self.assertEqual({k:v for k,v in moved.items() if k not in ['id','engineering_id','_serverRevision']},payload)
        self.assertEqual(self.client.get('/api/generation/jobs/'+job['id']).json()['engineering_id'],target['id'])
        self.assertEqual(self.client.get('/api/generation/jobs',params={'engineering_id':'aquarium'}).json()['items'],[])
        self.assertEqual(self.client.get('/api/projects',params={'engineering_id':target['id']}).json()['items'][0]['id'],p['id'])
        self.assertEqual(self.client.put('/api/projects/'+p['id'],headers=h,json=body).status_code,409)
        archived=self.client.patch('/api/engineering-projects/aquarium',headers=h,json={'name':'海底世界','theme':'海洋','status':'archived','revision':self.client.get('/api/engineering-projects').json()['items'][0]['revision']})
        self.assertEqual(archived.status_code,200)
        body.update(engineering_id='aquarium',revision=moved['_serverRevision'])
        self.assertEqual(self.client.put('/api/projects/'+p['id'],headers=h,json=body).status_code,409)

    def test_project_manage_rename_soft_delete_and_restore(self):
        h=self.login()
        p=self.client.get('/api/projects').json()['items'][0]
        job=self.client.post('/api/generation/jobs',headers=h,json={'project_id':p['id'],'engineering_id':'aquarium','parameters':{'prompt':'生命周期保留任务'},'idempotency_key':'lifecycle-preserve-001'}).json()
        renamed=self.client.patch('/api/projects/'+p['id']+'/name',headers=h,json={'name':'  重命名后的短剧  ','revision':p['_serverRevision']})
        self.assertEqual(renamed.status_code,200,renamed.text)
        r=renamed.json()
        self.assertEqual(r['name'],'重命名后的短剧')
        for field in ['script','storyboard','status','progress','duration']:
            self.assertEqual(r[field],p[field])
        self.assertIn('重命名项目',r['history'][0]['text'])
        self.assertEqual(self.client.patch('/api/projects/'+p['id']+'/name',headers=h,json={'name':'并发修改','revision':p['_serverRevision']}).status_code,409)
        self.assertEqual(self.client.request('DELETE','/api/projects/'+p['id'],headers=h,json={'revision':p['_serverRevision']}).status_code,409)
        deleted=self.client.request('DELETE','/api/projects/'+p['id'],headers=h,json={'revision':r['_serverRevision']})
        self.assertEqual(deleted.status_code,200,deleted.text)
        self.assertNotIn(p['id'],{x['id'] for x in self.client.get('/api/projects').json()['items']})
        self.assertEqual(self.client.get('/api/engineering-projects').json()['items'][0]['project_count'],3)
        trashed=self.client.get('/api/projects/trash').json()['items'][0]
        self.assertEqual(trashed['id'],p['id'])
        self.assertEqual(trashed['script'],p['script'])
        initialize()
        self.assertEqual(len(self.client.get('/api/projects').json()['items']),3)
        body={'engineering_id':'aquarium','payload':{'name':'绕过删除'},'revision':trashed['_serverRevision']}
        self.assertEqual(self.client.put('/api/projects/'+p['id'],headers=h,json=body).status_code,404)
        self.assertEqual(self.client.post('/api/generation/jobs',headers=h,json={'project_id':p['id'],'engineering_id':'aquarium','parameters':{'prompt':'不可提交'},'idempotency_key':'deleted-blocked-job'}).status_code,409)
        self.assertEqual(self.client.get('/api/generation/jobs/'+job['id']).status_code,200)
        restored=self.client.post('/api/projects/'+p['id']+'/restore',headers=h,json={'revision':trashed['_serverRevision']})
        self.assertEqual(restored.status_code,200,restored.text)
        self.assertEqual(restored.json()['name'],r['name'])
        self.assertEqual(restored.json()['script'],p['script'])
        self.assertEqual(len(self.client.get('/api/projects').json()['items']),4)
        self.assertEqual(self.client.get('/api/projects/trash').json()['items'],[])

    def test_project_lifecycle_is_admin_only(self):
        h=self.login()
        uid=self.apply().json()['id'];self.approve(uid,h,role='operator')
        p=self.client.get('/api/projects').json()['items'][0]
        with TestClient(app) as worker:
            wh=self.login('worker',worker)
            self.assertEqual(worker.get('/api/projects/trash').status_code,403)
            self.assertEqual(worker.patch('/api/projects/'+p['id']+'/name',headers=wh,json={'name':'越权名称','revision':p['_serverRevision']}).status_code,403)
            self.assertEqual(worker.request('DELETE','/api/projects/'+p['id'],headers=wh,json={'revision':p['_serverRevision']}).status_code,403)
            self.assertEqual(worker.post('/api/projects/'+p['id']+'/restore',headers=wh,json={'revision':p['_serverRevision']}).status_code,403)
        self.assertEqual(self.client.patch('/api/projects/'+p['id']+'/name',headers=h,json={'name':'  ','revision':p['_serverRevision']}).status_code,422)

if __name__=='__main__': unittest.main()

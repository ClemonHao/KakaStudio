"""Group routing and channel isolation. No test connects to real notification providers."""
import asyncio
import json
import os
from pathlib import Path
from unittest.mock import patch, MagicMock
import unittest

import httpx
import yaml

from backend import notification_groups as groups, notifications
from backend import notification_group_config as configuration
from backend.database import db


class NotificationGroupsTest(unittest.TestCase):
    def setUp(self):
        import test_email_notifications
        self.fixture=test_email_notifications.EmailAPITest()
        self.fixture.setUp()
        self.client=self.fixture.client
        self.headers=self.fixture.fixture.login()
        self.path=Path(self.fixture.fixture.temp.name)/'groups.yaml'
        self.env=patch.dict(os.environ,{'KAKA_NOTIFICATION_GROUPS_CONFIG':str(self.path),'SERVERCHAN_SENDKEY':''})
        self.env.start()
        self.sequence=0

    def tearDown(self):
        self.env.stop();self.fixture.tearDown()

    def listing(self):
        result=self.client.get('/api/notification-groups')
        self.assertEqual(result.status_code,200,result.text)
        return result.json()

    def create(self,**changes):
        self.sequence+=1
        body=dict(revision=self.listing()['revision'],name='组'+str(self.sequence),channels=['email'],mode='mock',
                  email_recipients=['team@example.invalid'],wechat_use_global=False)
        body.update(changes)
        result=self.client.post('/api/notification-groups',headers=self.headers,json=body)
        self.assertEqual(result.status_code,201,result.text)
        return result.json()['group']

    def update(self,group,**changes):
        body={key:group[key] for key in ('name','enabled','mode','channels','email_recipients','engineering_ids','wechat_use_global')}
        body.update(revision=self.listing()['revision'],**changes)
        return self.client.put('/api/notification-groups/'+group['id'],headers=self.headers,json=body)

    def send(self,ids,**changes):
        self.sequence+=1
        body=dict(group_ids=ids,title='分组通知',body='仅通知选择的团队',idempotency_key='group-send-'+str(self.sequence),
                  config_revision=self.listing()['revision'])
        body.update(changes)
        return self.client.post('/api/notifications/send',headers=self.headers,json=body)

    def rows(self):
        with db() as con:return [dict(row) for row in con.execute('SELECT * FROM notification_outbox')]

    def drain(self,cycles=5,handler=None):
        def no_network(request):raise AssertionError('No network permitted')
        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler or no_network)) as client:
                for _ in range(cycles):await groups.process_group_once(client)
        with patch('backend.email_notifications.smtplib.SMTP',side_effect=AssertionError('No SMTP permitted')), \
             patch('backend.email_notifications.smtplib.SMTP_SSL',side_effect=AssertionError('No SMTP permitted')):
            asyncio.run(run())

    def test_group_crud_external_secrets_and_conflicting_revisions(self):
        key='SCTprivate-key-never-show'
        group=self.create(channels=['email','wechat'],wechat_sendkeys=key+'\nSCTsecond-private')
        self.assertEqual(group['private_key_count'],2)
        self.assertTrue(group['wechat_configured'])
        raw=self.path.read_text()
        self.assertNotIn(key,raw)
        document=yaml.safe_load(raw)
        files=document['groups'][0]['wechat_key_files']
        self.assertEqual(len(files),2)
        self.assertEqual((self.path.parent/files[0]).read_text(),key)
        if os.name!='nt':self.assertEqual((self.path.parent/files[0]).stat().st_mode&0o777,0o600)
        for url in ['/api/notification-groups','/api/notifications/records','/api/audit']:
            result=self.client.get(url)
            self.assertNotIn(key,result.text)
            self.assertNotIn(files[0],result.text)
        result=self.update(group,name='制作组')
        self.assertEqual(result.status_code,200,result.text)
        stale={**group,'revision':'0'*64}
        for key in ['id','private_key_count','wechat_configured','wechat_recipient_count']:stale.pop(key)
        self.assertEqual(self.client.put('/api/notification-groups/'+group['id'],headers=self.headers,json=stale).status_code,409)
        self.assertEqual(self.listing()['items'][0]['name'],'制作组')
        self.assertEqual(yaml.safe_load(self.path.read_text())['groups'][0]['wechat_key_files'],files)

    def test_manual_target_groups_and_independent_channels(self):
        a=self.create(channels=['email','wechat'],email_recipients=['a@example.invalid','b@example.invalid'])
        b=self.create(email_recipients=['other@example.invalid'])
        response=self.send([a['id']])
        self.assertEqual(response.status_code,202,response.text)
        self.assertEqual(len(response.json()['notification_ids']),3)
        self.drain()
        rows=self.rows()
        self.assertEqual({row['group_id'] for row in rows},{a['id']})
        self.assertNotIn(b['id'],str(rows))
        self.assertEqual({row['status'] for row in rows},{'mock_sent'})
        self.assertEqual({row['channel'] for row in rows},{'group_email','group_wechat'})
        captures=self.client.get('/api/notifications/mock/messages?group_id='+a['id']).json()['items']
        self.assertEqual(len(captures),3)
        self.assertEqual({item['channel'] for item in captures},{'email','wechat'})
        self.assertTrue(all(item['mock'] for item in captures))
        self.assertEqual(self.client.get('/api/integrations/email/mock/messages').json()['items'],[])

    def test_whole_request_idempotency_including_changed_configuration(self):
        group=self.create()
        body=dict(group_ids=[group['id']],title='通知',body='内容',idempotency_key='unique-request-1',
                  config_revision=self.listing()['revision'],force_mock=True)
        first=self.client.post('/api/notifications/send',headers=self.headers,json=body)
        self.assertEqual(first.status_code,202,first.text)
        self.assertEqual(self.update(group,email_recipients=['new@example.invalid']).status_code,200)
        repeated=self.client.post('/api/notifications/send',headers=self.headers,json=body)
        self.assertEqual(repeated.json()['notification_ids'],first.json()['notification_ids'])
        self.assertEqual(len(self.rows()),1)
        conflict=self.client.post('/api/notifications/send',headers=self.headers,json={**body,'body':'changed'})
        self.assertEqual(conflict.status_code,409)
        self.assertEqual(self.send([group['id']],config_revision=body['config_revision']).status_code,409)

    def test_project_status_binding_replaces_global_delivery_and_disabled_group_suppresses_fallback(self):
        group=self.create(engineering_ids=['aquarium'],channels=['email','wechat'])
        h=self.headers
        p=self.client.post('/api/projects',headers=h,json={'engineering_id':'aquarium','payload':{'name':'分组路由'}}).json()
        def update(project,status):
            return self.client.put('/api/projects/'+project['id'],headers=h,json={'engineering_id':'aquarium',
                'revision':project['_serverRevision'],'payload':{**project,'status':status}})
        with patch.dict(os.environ,{'SERVERCHAN_SENDKEY':'SCTglobal'}):
            response=update(p,'待审核')
            self.assertEqual(response.status_code,200,response.text)
            rows=self.rows()
            self.assertEqual({row['group_id'] for row in rows},{group['id']})
            self.assertEqual(len(rows),2)
            self.assertNotIn('email',{r['channel'] for r in rows})
            self.assertNotIn('serverchan',{r['channel'] for r in rows})
            disabled=self.update(group,enabled=False)
            self.assertEqual(disabled.status_code,200)
            self.assertEqual(update(response.json(),'已完成').status_code,200)
            self.assertEqual(len(self.rows()),2)
        # A different, unbound engineering still uses the existing global email path.
        engineering=self.client.post('/api/engineering-projects',headers=h,json={'name':'未绑定工程','theme':'测试'}).json()
        other=self.client.post('/api/projects',headers=h,json={'engineering_id':engineering['id'],'payload':{'name':'全局通知'}}).json()
        response=self.client.put('/api/projects/'+other['id'],headers=h,json={'engineering_id':engineering['id'],
            'revision':other['_serverRevision'],'payload':{**other,'status':'待审核'}})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(len([r for r in self.rows() if r['channel']=='email']),1)

    def test_transaction_rollback_and_multi_group_auto_routing(self):
        a=self.create(engineering_ids=['aquarium'])
        b=self.create(engineering_ids=['aquarium'],channels=['wechat'])
        def enqueue(con):
            notifications.enqueue_status_change(con,'p',2,'草稿','待审核',{'name':'项目'},
                {'id':'aquarium','name':'工程'},{'display_name':'Admin'})
        with self.assertRaises(RuntimeError),db(write=True) as con:
            enqueue(con);raise RuntimeError('rollback')
        self.assertEqual(self.rows(),[])
        with db(write=True) as con:
            enqueue(con);enqueue(con)
        self.assertEqual(len(self.rows()),2)
        self.assertEqual({r['group_id'] for r in self.rows()},{a['id'],b['id']})

    def test_live_preflight_is_atomic_and_forced_mock_requires_no_provider(self):
        good=self.create()
        live=self.create(channels=['wechat'],mode='live')
        response=self.send([good['id'],live['id']])
        self.assertEqual(response.status_code,503)
        self.assertEqual(self.rows(),[])
        forced=self.send([live['id']],force_mock=True)
        self.assertEqual(forced.status_code,202,forced.text)
        self.drain()
        self.assertEqual(self.rows()[0]['status'],'mock_sent')
        self.assertEqual(self.rows()[0]['transport'],'mock')

    def test_configuration_changes_cannot_turn_queued_mock_into_real_send(self):
        group=self.create(channels=['wechat'])
        self.assertEqual(self.send([group['id']]).status_code,202)
        updated=self.update(group,mode='live',wechat_sendkeys='SCTnew-private')
        self.assertEqual(updated.status_code,200,updated.text)
        self.drain()
        self.assertEqual(self.rows()[0]['status'],'failed')
        self.assertEqual(self.rows()[0]['last_error'],'group_configuration_changed')

    def test_wechat_live_uses_group_keys_without_leaking_credentials(self):
        group=self.create(channels=['wechat'],mode='live',wechat_sendkeys='SCTone-private\nSCTtwo-private')
        self.assertEqual(self.send([group['id']]).status_code,202)
        calls=[]
        def handler(request):
            calls.append(request.url.path)
            return httpx.Response(200,json={'code':0})
        self.drain(handler=handler)
        self.assertEqual(set(calls),{'/SCTone-private.send','/SCTtwo-private.send'})
        self.assertEqual({row['status'] for row in self.rows()},{'sent'})
        self.assertNotIn('SCTone-private',json.dumps(self.rows()))
        self.assertNotIn('SCTtwo-private',self.client.get('/api/notifications/records').text)

    def test_mail_live_reuses_global_smtp_and_only_group_recipients(self):
        config=yaml.safe_load(self.fixture.path.read_text());config.update(mode='smtp',smtp_host='smtp.example.invalid')
        self.fixture.path.write_text(yaml.safe_dump(config))
        group=self.create(mode='live',email_recipients=['group-only@example.invalid'])
        self.assertEqual(self.send([group['id']]).status_code,202)
        client=MagicMock();client.ehlo.return_value=(250,b'ok');client.send_message.return_value={}
        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _:(_ for _ in ()).throw(AssertionError('No HTTP')))) as http:
                await groups.process_group_once(http)
        with patch('backend.email_notifications.smtplib.SMTP',return_value=client):asyncio.run(run())
        self.assertEqual(client.send_message.call_args.kwargs['to_addrs'],['group-only@example.invalid'])
        self.assertEqual(self.rows()[0]['status'],'sent')
        self.assertNotIn('fixed@example.invalid',str(self.rows()))

    def test_mock_failures_retries_and_uncertain_do_not_repeat_successful_recipients(self):
        group=self.create(channels=['email','wechat'])
        self.assertEqual(self.send([group['id']],mock_scenario='fail_once').status_code,202)
        self.drain(cycles=1)
        self.assertEqual({row['status'] for row in self.rows()},{'retry'})
        with db(write=True) as con:con.execute('UPDATE notification_outbox SET available_at=0')
        self.drain(cycles=3)
        self.assertEqual({row['status'] for row in self.rows()},{'mock_sent'})
        self.assertEqual({row['attempts'] for row in self.rows()},{2})
        self.assertEqual(self.send([group['id']],mock_scenario='uncertain').status_code,202)
        self.drain(cycles=3)
        uncertain=[row for row in self.rows() if row['status']=='uncertain']
        self.assertEqual(len(uncertain),2)
        self.assertEqual({row['attempts'] for row in uncertain},{1})

    def test_authorization_csrf_redaction_and_invalid_destinations(self):
        revision=self.listing()['revision']
        base=dict(name='测试组',channels=['wechat'],revision=revision,wechat_use_global=False)
        for changes in [dict(wechat_sendkeys='bad-secret-never-echo'),dict(wechat_key_files=['/tmp/not-allowed']),
                        dict(channels=['email'],email_recipients=['bad\r\nBcc: attacker']),dict(engineering_ids=['missing'])]:
            response=self.client.post('/api/notification-groups',headers=self.headers,json={**base,**changes})
            self.assertEqual(response.status_code,422,response.text)
            self.assertNotIn('bad-secret-never-echo',response.text)
        self.assertEqual(self.client.post('/api/notification-groups',json=base).status_code,403)
        with db(write=True) as con:
            con.execute("UPDATE users SET role='operator',permissions=? WHERE id='admin-id'",(json.dumps(['system.manage']),))
        for path in ['/api/notification-groups','/api/notifications/records','/api/notifications/mock/messages']:
            self.assertEqual(self.client.get(path).status_code,403,path)
        self.assertEqual(self.client.post('/api/notification-groups',headers=self.headers,json=base).status_code,403)

    def test_records_filters_pagination_and_read_only_config(self):
        a=self.create(channels=['email','wechat']);b=self.create()
        self.send([a['id'],b['id']]);self.drain()
        url='/api/notifications/records?group_id='+a['id']
        self.assertEqual(self.client.get(url).json()['total'],2)
        result=self.client.get(url+'&channel=wechat&status=mock_sent&limit=1').json()
        self.assertEqual(result['total'],1)
        self.assertEqual(len(result['items']),1)
        self.assertNotIn('body',result['items'][0])
        self.path.chmod(0o400)
        try:
            self.assertTrue(self.listing()['read_only'])
            self.assertEqual(self.update(a,name='只读修改').status_code,503)
        finally:self.path.chmod(0o600)

    def test_invalid_group_config_suppresses_legacy_and_never_blocks_project_save(self):
        self.path.write_text('groups: [bad YAML')
        self.assertEqual(self.client.get('/api/notification-groups').status_code,503)
        with self.assertLogs(groups.log,level='WARNING'),db(write=True) as con:
            notifications.enqueue_status_change(con,'p',2,'草稿','待审核',{'name':'项目'},
                {'id':'aquarium','name':'工程'},{'display_name':'Admin'})
        self.assertEqual(self.rows(),[])

    def test_unavailable_auto_mail_channel_does_not_block_wechat(self):
        self.fixture.path.write_text(yaml.safe_dump({'enabled':False}))
        group=self.create(engineering_ids=['aquarium'],mode='live',channels=['email','wechat'],wechat_sendkeys='SCTauto-private')
        with db(write=True) as con:
            notifications.enqueue_status_change(con,'p',2,'草稿','待审核',{'name':'项目'},
                {'id':'aquarium','name':'工程'},{'display_name':'Admin'})
        self.drain(handler=lambda _:httpx.Response(200,json={'code':0}))
        rows=self.rows()
        self.assertEqual({r['channel']:r['status'] for r in rows},{'group_email':'failed','group_wechat':'sent'})

    def test_group_config_failed_replace_cleans_new_secrets_and_retains_previous_file(self):
        group=self.create()
        original=self.path.read_bytes()
        with patch('backend.email_configuration.os.replace',side_effect=OSError('secret-location')):
            result=self.update(group,channels=['wechat'],wechat_sendkeys='SCTnew-secret')
        self.assertEqual(result.status_code,503)
        self.assertEqual(self.path.read_bytes(),original)
        self.assertEqual(list(self.path.parent.glob('.kaka-notification-*.secret')),[])
        self.assertNotIn('secret-location',result.text)

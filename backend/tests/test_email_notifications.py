"""Email channel contracts: real SMTP is always replaced with a test double."""
import asyncio
from email import policy
from email.parser import BytesParser
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import smtplib
import sqlite3
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from backend import database, email_notifications as email, notifications
from backend.database import db, initialize


class EmailTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_patch = patch.object(database, 'DB_PATH', self.root / 'test.sqlite3')
        self.db_patch.start()
        self.config_path = self.root / 'mail.yaml'
        self.env_patch = patch.dict(os.environ, {
            'KAKA_EMAIL_CONFIG': str(self.config_path), 'SERVERCHAN_SENDKEY': '',
            'KAKA_NOTIFICATION_GROUPS_CONFIG':str(self.root/'groups.yaml'),
            'KAKA_TEST_MAIL_PASSWORD': 'test-secret-never-log',
        })
        self.env_patch.start()
        self.settings = dict(enabled=True, mode='mock', sender='studio@example.invalid',
                             recipients=['first@example.invalid', 'second@example.invalid'], retry_seconds=.1)
        self.write_config()
        initialize()

    def tearDown(self):
        self.env_patch.stop()
        self.db_patch.stop()
        self.temp.cleanup()

    def write_config(self, **updates):
        self.settings.update(updates)
        self.config_path.write_text(json.dumps(self.settings), encoding='utf-8')
        return email.configured_settings()[0]

    def enqueue(self, scenario='success'):
        config, error = email.configured_settings()
        self.assertIsNone(error)
        with db(write=True) as con:
            return email.enqueue_email(con, config, 'event:1', 'project-1', '项目更新', '中文正文', scenario)

    def rows(self):
        with db() as con:
            return [dict(row) for row in con.execute('SELECT * FROM notification_outbox ORDER BY recipient')]

    def release_retries(self):
        with db(write=True) as con:
            con.execute('UPDATE notification_outbox SET available_at=0')

    def test_external_config_validation_and_secret_sources(self):
        self.write_config(mode='smtp', smtp_host='smtp.example.invalid', username='studio',
                          password_env='KAKA_TEST_MAIL_PASSWORD')
        config, error = email.configured_settings()
        self.assertIsNone(error)
        self.assertEqual(config.password(), 'test-secret-never-log')
        (self.root / 'secret').write_text('file-secret\n')
        self.settings.pop('password_env')
        self.write_config(password_file='secret')
        self.assertEqual(email.configured_settings()[0].password(), 'file-secret')
        (self.root / 'secret').unlink()
        self.assertEqual(email.configured_settings(), (None, 'email_configuration_unavailable'))
        self.write_config(enabled=False)
        self.assertEqual(email.configured_settings(), (None, None))
        for address in ['x@example.com\r\nBcc: other@example.com', 'Name <x@example.com>', '', 'x@', 'x@-bad.com']:
            with self.subTest(address=address), self.assertRaises(ValueError):
                email.mailbox(address)
        self.write_config(enabled=True, recipients=['first@example.invalid\nBcc: x@example.invalid'])
        self.assertEqual(email.configured_settings(), (None, 'email_configuration_unavailable'))
        with patch.dict(os.environ, {'KAKA_EMAIL_CONFIG': 'relative.yaml'}):
            self.assertEqual(email.configured_settings(), (None, 'email_configuration_unavailable'))

    def test_transactional_dedupe_and_channel_isolation(self):
        with self.assertRaises(RuntimeError):
            with db(write=True) as con:
                notifications.enqueue_status_change(con, 'p', 2, '草稿', '待审核',
                    {'name': '项目'}, {'name': '工程'}, {'display_name': 'Admin'})
                raise RuntimeError('rollback')
        self.assertEqual(self.rows(), [])
        with patch.dict(os.environ, {'SERVERCHAN_SENDKEY': 'SCTtest'}):
            with db(write=True) as con:
                for stamp in ['first time', 'second time']:
                    with patch.object(notifications, 'now', return_value=stamp):
                        notifications.enqueue_status_change(con, 'p', 2, '草稿', '待审核',
                            {'name': '项目'}, {'name': '工程'}, {'display_name': 'Admin'})
        self.assertEqual(len(self.rows()), 3)
        self.assertEqual(notifications.claim_next()['channel'], 'serverchan')
        self.assertEqual(notifications.claim_next('email')['channel'], 'email')
        self.assertIsNone(notifications.claim_next())

    def test_mock_network_free_and_independent_recipients(self):
        ids = self.enqueue()
        with patch.object(email.smtplib, 'SMTP', side_effect=AssertionError('network forbidden')), \
             patch.object(email.smtplib, 'SMTP_SSL', side_effect=AssertionError('network forbidden')):
            asyncio.run(email.process_email_once())
            self.assertEqual(sorted(row['status'] for row in self.rows()), ['mock_sent', 'pending'])
            asyncio.run(email.process_email_once())
        self.assertEqual({row['status'] for row in self.rows()}, {'mock_sent'})
        with db() as con:
            captures = [json.loads(row[0]) for row in con.execute('SELECT message FROM notification_email_mock')]
        self.assertEqual(len(captures), 2)
        self.assertIn('中文正文', captures[0]['body'])
        self.assertEqual(captures[0]['sender_name'], '卡卡工坊通知')
        self.assertEqual(captures[0]['sender_address'], 'studio@example.invalid')
        self.assertEqual(captures[0]['sender'], '卡卡工坊通知 <studio@example.invalid>')
        self.assertTrue(all(capture['mock'] for capture in captures))
        self.assertEqual(set(ids), {row['id'] for row in self.rows()})

    def test_mock_retries_uncertainty_and_attempt_limit(self):
        for scenario, expected in [('fail_once', 'mock_sent'), ('fail_always', 'failed'), ('uncertain', 'uncertain')]:
            with self.subTest(scenario=scenario):
                with db(write=True) as con:
                    con.execute('DELETE FROM notification_outbox')
                self.enqueue(scenario)
                for _ in range(8):
                    asyncio.run(email.process_email_once())
                    self.release_retries()
                rows = self.rows()
                self.assertEqual({r['status'] for r in rows}, {expected})
                self.assertEqual({r['attempts'] for r in rows}, {3 if scenario=='fail_always' else 2 if scenario=='fail_once' else 1})

    def test_concurrent_claim_and_abandoned_send(self):
        self.enqueue()
        with ThreadPoolExecutor(max_workers=4) as pool:
            claimed = list(pool.map(lambda _: notifications.claim_next('email'), range(4)))
        self.assertEqual(len([row for row in claimed if row]), 2)
        self.assertEqual(len({row['id'] for row in claimed if row}), 2)
        with db(write=True) as con:
            con.execute('UPDATE notification_outbox SET lease_until=0')
        self.assertIsNone(notifications.claim_next('email'))
        self.assertEqual({row['status'] for row in self.rows()}, {'uncertain'})
        notifications.finish(next(row for row in claimed if row), 'sent')
        self.assertEqual({row['status'] for row in self.rows()}, {'uncertain'})

    def test_configuration_changes_cannot_turn_mock_into_real_mail(self):
        self.enqueue()
        config = self.write_config(mode='smtp', smtp_host='smtp.example.invalid')
        item = notifications.claim_next('email')
        with patch.object(email, 'send_smtp', side_effect=AssertionError('must not send')):
            email.deliver_email(config, item)
        self.assertEqual(next(r for r in self.rows() if r['id']==item['id'])['last_error'], 'email_configuration_changed')
        config = self.write_config(mode='mock', smtp_host=None, recipients=['third@example.invalid'])
        item = notifications.claim_next('email')
        email.deliver_email(config, item)
        self.assertEqual(next(r for r in self.rows() if r['id']==item['id'])['last_error'], 'email_recipient_removed')

    def test_smtp_tls_auth_fixed_recipient_and_stable_message_id(self):
        config = self.write_config(mode='smtp', smtp_host='smtp.example.invalid', username='studio',
                                   password_env='KAKA_TEST_MAIL_PASSWORD',sender_name='卡卡工坊 · 制作团队')
        self.enqueue()
        item = notifications.claim_next('email')
        client = MagicMock()
        client.ehlo.return_value = (250, b'hello')
        client.send_message.return_value = {}
        with patch.object(email.smtplib, 'SMTP', return_value=client) as factory:
            self.assertEqual(email.send_smtp(config, item), ('sent', ''))
            factory.assert_called_once_with(config.smtp_host, 587, timeout=10)
            self.assertTrue(client.starttls.call_args.kwargs['context'].check_hostname)
            client.login.assert_called_once_with('studio', 'test-secret-never-log')
            args = client.send_message.call_args
            self.assertEqual(args.kwargs['from_addr'], config.sender)
            self.assertEqual(args.kwargs['to_addrs'], [item['recipient']])
            self.assertEqual(args.args[0]['From'].addresses[0].display_name, config.sender_name)
            self.assertEqual(args.args[0]['From'].addresses[0].addr_spec, config.sender)
            self.assertIn('中文正文', args.args[0].get_content())
            self.assertEqual(args.args[0]['Message-ID'], email.message_for(config, item)['Message-ID'])
            client.close.assert_called_once()
        config.security = 'ssl'; config.smtp_port = 465
        with patch.object(email.smtplib, 'SMTP_SSL', return_value=client) as factory:
            self.assertEqual(email.send_smtp(config, item), ('sent', ''))
            self.assertTrue(factory.call_args.kwargs['context'].check_hostname)

    def test_sender_names_round_trip_through_encoded_mail_headers(self):
        item = {'id':'header-test','recipient':'first@example.invalid','title':'通知','body':'中文正文'}
        for name, expected in [(None,'卡卡工坊通知'), ('  ','卡卡工坊通知'),
                               ('  团队通知  ','团队通知'), ('卡卡工坊, "制作团队"','卡卡工坊, "制作团队"')]:
            with self.subTest(name=name):
                config = self.write_config(sender_name=name)
                message = email.message_for(config,item)
                parsed = BytesParser(policy=policy.default).parsebytes(message.as_bytes())
                addresses = parsed['From'].addresses
                self.assertEqual(len(addresses),1)
                self.assertEqual(addresses[0].display_name,expected)
                self.assertEqual(addresses[0].addr_spec,config.sender)
                self.assertEqual(parsed.get_content(),'中文正文\n')
        for name in ['bad\r\nBcc: attacker@example.invalid','bad\0name','bad\tname','bad\x7fname','名'*101]:
            with self.subTest(invalid_name=repr(name)):
                self.write_config(sender_name=name)
                self.assertEqual(email.configured_settings(),(None,'email_configuration_unavailable'))

    def test_queued_mock_mail_uses_updated_display_name_without_invalidating_routing(self):
        previous,_ = email.configured_settings()
        self.enqueue()
        current = self.write_config(sender_name='卡卡工坊 · 审核通知')
        self.assertEqual(previous.routing_id(),current.routing_id())
        asyncio.run(email.process_email_once())
        with db() as con:
            capture=json.loads(con.execute('SELECT message FROM notification_email_mock').fetchone()[0])
        self.assertEqual(capture['sender_name'],'卡卡工坊 · 审核通知')
        self.assertEqual(capture['sender_address'],'studio@example.invalid')
        self.assertEqual(capture['sender'],'卡卡工坊 · 审核通知 <studio@example.invalid>')

    def test_smtp_retry_terminal_errors_and_ambiguous_data(self):
        config = self.write_config(mode='smtp', smtp_host='smtp.example.invalid')
        self.enqueue(); item = notifications.claim_next('email')
        client = MagicMock(); client.ehlo.return_value = (250, b'ok')
        for error, status in [(smtplib.SMTPDataError(451, b'test-secret-never-log'), 'retry'),
                              (smtplib.SMTPDataError(550, b'test-secret-never-log'), 'failed'),
                              (smtplib.SMTPRecipientsRefused({item['recipient']: (550, b'secret')}), 'failed'),
                              (TimeoutError('test-secret-never-log'), 'uncertain')]:
            with self.subTest(error=type(error).__name__), patch.object(email.smtplib, 'SMTP', return_value=client):
                client.send_message.side_effect = error
                result = email.send_smtp(config, item)
                self.assertEqual(result[0], status)
                self.assertNotIn('test-secret', str(result))
        with patch.object(email.smtplib, 'SMTP', side_effect=ConnectionRefusedError('secret')):
            self.assertEqual(email.send_smtp(config, item)[0], 'retry')
            self.assertEqual(email.send_smtp(config, {**item, 'attempts': 3})[0], 'failed')

    def test_additive_migration_preserves_old_serverchan_rows(self):
        legacy = self.root / 'legacy.sqlite3'
        with sqlite3.connect(legacy) as con:
            con.execute('''CREATE TABLE notification_outbox (id TEXT PRIMARY KEY,event_key TEXT UNIQUE,
                project_id TEXT,title TEXT,body TEXT,status TEXT DEFAULT 'pending',attempts INTEGER DEFAULT 0,
                available_at REAL DEFAULT 0,lease_until REAL DEFAULT 0,last_error TEXT DEFAULT '',created_at TEXT,sent_at TEXT)''')
            con.execute("INSERT INTO notification_outbox(id,event_key,project_id,title,body,status,created_at) VALUES ('old','event','p','title','body','sent','yesterday')")
        with patch.object(database, 'DB_PATH', legacy):
            initialize(); initialize()
            with db() as con:
                row = dict(con.execute('SELECT * FROM notification_outbox').fetchone())
            self.assertEqual((row['channel'], row['transport'], row['status']), ('serverchan','serverchan','sent'))

    def test_serverchan_failure_does_not_skip_email_worker(self):
        with patch.object(notifications, 'configured', return_value=True), \
             patch.object(notifications, 'claim_next', return_value={'id':'serverchan'}), \
             patch.object(notifications, 'deliver', new_callable=AsyncMock, side_effect=RuntimeError('provider failed')), \
             patch.object(email, 'process_email_once', new_callable=AsyncMock) as process, \
             patch('backend.notification_groups.process_group_once',new_callable=AsyncMock), \
             patch.object(notifications.asyncio, 'sleep', new_callable=AsyncMock, side_effect=asyncio.CancelledError), \
             self.assertLogs(notifications.log, level='WARNING'), self.assertRaises(asyncio.CancelledError):
            try:
                asyncio.run(notifications.notification_worker())
            finally:
                process.assert_awaited_once()


async def idle_worker():
    await asyncio.Event().wait()


class EmailAPITest(unittest.TestCase):
    def setUp(self):
        # Reuse real account/session/project fixtures, without its background sender.
        import test_accounts
        self.fixture = test_accounts.AccountsTest()
        self.worker_patch = patch('backend.main.notification_worker', idle_worker)
        self.worker_patch.start()
        self.fixture.setUp()
        self.path = Path(self.fixture.temp.name) / 'mail.json'
        self.path.write_text(json.dumps(dict(enabled=True, mode='mock', sender='studio@example.invalid',
            recipients=['fixed@example.invalid'])), encoding='utf-8')
        self.env_patch = patch.dict(os.environ, {'KAKA_EMAIL_CONFIG': str(self.path), 'SERVERCHAN_SENDKEY': ''})
        self.env_patch.start()
        self.client = self.fixture.client

    def tearDown(self):
        self.env_patch.stop()
        self.fixture.tearDown()
        self.worker_patch.stop()

    def test_mock_api_auth_csrf_idempotency_and_redaction(self):
        url = '/api/integrations/email/test'
        payload = {'idempotency_key': 'mock-test-001'}
        self.assertEqual(self.client.post(url, json=payload).status_code, 401)
        headers = self.fixture.login()
        self.assertEqual(self.client.post(url, json=payload).status_code, 403)
        response = self.client.post(url, headers=headers, json=payload)
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(self.client.post(url, headers=headers, json=payload).json()['notification_ids'], response.json()['notification_ids'])
        self.assertEqual(self.client.post(url, headers=headers, json={**payload, 'mock_scenario':'fail_once'}).status_code, 409)
        self.assertEqual(self.client.post(url, headers=headers, json={**payload, 'recipients':['attacker@example.invalid']}).status_code, 422)
        asyncio.run(email.process_email_once())
        captures = self.client.get('/api/integrations/email/mock/messages').json()['items']
        self.assertEqual(len(captures), 1)
        self.assertEqual(captures[0]['recipient'], 'fixed@example.invalid')
        status = self.client.get('/api/integrations/email/status').json()
        self.assertEqual(status['counts'], {'mock_sent':1})
        self.assertNotIn('fixed@example.invalid', json.dumps(status))
        self.assertNotIn(str(self.path), json.dumps(status))
        self.assertEqual(self.client.get('/api/integrations/serverchan/status').json()['items'], [])
        config = json.loads(self.path.read_text()); config.update(mode='smtp', smtp_host='smtp.example.invalid')
        self.path.write_text(json.dumps(config))
        self.assertEqual(self.client.get('/api/integrations/email/mock/messages').status_code, 404)
        self.assertEqual(self.client.post(url, headers=headers, json={**payload,'mock_scenario':'uncertain'}).status_code, 422)

    def test_email_only_project_status_event_and_non_admin_permissions(self):
        headers = self.fixture.login()
        p = self.client.post('/api/projects', headers=headers, json={'engineering_id':'aquarium','payload':{'name':'邮件验收'}}).json()
        body = {'engineering_id':'aquarium','revision':p['_serverRevision'],'payload':{**p,'status':'待审核'}}
        response = self.client.put('/api/projects/'+p['id'], headers=headers, json=body)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.put('/api/projects/'+p['id'], headers=headers, json=body).status_code, 409)
        body['revision'] = response.json()['_serverRevision']
        self.assertEqual(self.client.put('/api/projects/'+p['id'], headers=headers, json=body).status_code, 200)
        with db() as con:
            rows = con.execute('SELECT * FROM notification_outbox').fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['channel'], 'email')
        self.assertIn('草稿 → 待审核', rows[0]['body'])
        self.assertIn('Admin', rows[0]['body'])
        with db(write=True) as con:
            con.execute("UPDATE users SET role='operator',permissions=? WHERE id='admin-id'", (json.dumps(['system.manage']),))
        self.assertEqual(self.client.get('/api/integrations/email/status').status_code, 403)
        self.assertEqual(self.client.post('/api/integrations/email/test', headers=headers,json={'idempotency_key':'operator-test'}).status_code, 403)

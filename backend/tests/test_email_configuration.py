"""External configuration writes, credential handling and admin record queries."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from unittest.mock import patch
import unittest

import yaml
from backend import database, email_notifications as email
from backend import email_configuration as config
from backend.database import db


class EmailConfigurationAPITest(unittest.TestCase):
    def setUp(self):
        import test_email_notifications
        self.fixture = test_email_notifications.EmailAPITest()
        self.fixture.setUp()
        self.client = self.fixture.client
        self.headers = self.fixture.fixture.login()
        self.path = self.fixture.path
        self.url = '/api/integrations/email/config'

    def tearDown(self):
        self.fixture.tearDown()

    def get(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def payload(self, **updates):
        current = self.get()
        return {**current['settings'], 'revision':current['revision'], **updates}

    def save(self, body):
        return self.client.put(self.url, headers=self.headers, json=body)

    def test_smtp_password_stays_external_and_is_never_echoed_or_audited(self):
        secret = 'SMTP-authorization-secret-only'
        body = self.payload()
        body.update(enabled=True, mode='smtp', smtp_host='smtp.example.invalid', username='studio', password=secret)
        response = self.save(body)
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertTrue(data['password_configured'])
        self.assertEqual(data['password_source'], 'file')
        document = yaml.safe_load(self.path.read_text())
        password_file = self.path.parent/document['password_file']
        self.assertEqual(password_file.read_text(), secret)
        self.assertNotIn(secret, self.path.read_text())
        self.assertEqual(email.configured_settings()[0].password(), secret)
        if os.name != 'nt':
            self.assertEqual(password_file.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        for url in [self.url, '/api/integrations/email/status', '/api/integrations/email/records', '/api/audit']:
            text = self.client.get(url).text
            self.assertNotIn(secret, text)
            self.assertNotIn(str(self.path), text)
            self.assertNotIn(password_file.name, text)
        # Leaving the password blank preserves the existing source and secret.
        body = dict(data['settings'], revision=data['revision'], password='')
        self.assertEqual(self.save(body).status_code, 200)
        self.assertEqual(yaml.safe_load(self.path.read_text())['password_file'], document['password_file'])
        # A rotation is a new secret file; in-flight readers can still use the old one.
        body = self.payload(password='second-secret')
        self.assertEqual(self.save(body).status_code, 200)
        self.assertEqual(password_file.read_text(), secret)
        self.assertEqual(email.configured_settings()[0].password(), 'second-secret')

    def test_environment_password_is_preserved_and_not_exposed(self):
        self.path.write_text(yaml.safe_dump(dict(enabled=True, mode='smtp', sender='studio@example.invalid',
            recipients=['fixed@example.invalid'], smtp_host='smtp.example.invalid', username='studio', password_env='PRIVATE_SMTP_AUTH')))
        with patch.dict(os.environ, {'PRIVATE_SMTP_AUTH':'external-environment-secret'}):
            data = self.get()
            self.assertTrue(data['password_configured'])
            self.assertEqual(data['password_source'], 'environment')
            self.assertNotIn('PRIVATE_SMTP_AUTH', json.dumps(data))
            response = self.save(dict(data['settings'], revision=data['revision']))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(email.configured_settings()[0].password(), 'external-environment-secret')
            self.assertEqual(yaml.safe_load(self.path.read_text())['password_env'], 'PRIVATE_SMTP_AUTH')

    def test_revision_conflict_and_atomic_failure_leave_original_intact(self):
        body = self.payload()
        original = self.path.read_bytes()
        with patch.object(config.os, 'replace', side_effect=OSError('private-file-secret')):
            body['password'] = 'new-secret'; body['username'] = 'studio'
            response = self.save(body)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('private-file-secret', response.text)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.glob('.kaka-email-*.secret')), [])
        body.pop('password'); body['username'] = None
        body['recipients'] = ['updated@example.invalid']
        self.assertEqual(self.save(body).status_code, 200)
        response = self.save(body)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.get()['settings']['recipients'], ['updated@example.invalid'])

    def test_two_writers_share_one_revision_and_only_one_wins(self):
        body = self.payload()
        inputs = []
        for address in ['a@example.invalid', 'b@example.invalid']:
            inputs.append(config.EmailConfigurationUpdate.model_validate({**body, 'recipients':[address]}))
        def save(data):
            try: config.save_configuration(data); return 'saved'
            except config.ConfigurationConflict: return 'conflict'
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(save, inputs)), ['conflict', 'saved'])
        self.assertIn(self.get()['settings']['recipients'][0], ['a@example.invalid', 'b@example.invalid'])

    def test_validation_does_not_echo_password_or_allow_arbitrary_paths(self):
        original = self.path.read_bytes()
        base = self.payload()
        for changes in [
            {'smtp_port':0, 'password':'must-not-echo'},
            {'password_file':'/tmp/forbidden-mail-secret'},
            {'password_env':'ARBITRARY_ENV'},
            {'recipients':['injected@example.com\r\nBcc: other@example.com']},
            {'password':['must-not-echo']},
            {'password':'must-not-echo', 'clear_password':True},
            {'password':'must-not-echo\n'},
        ]:
            with self.subTest(changes=list(changes)):
                response = self.save({**base, **changes})
                self.assertEqual(response.status_code, 422, response.text)
                self.assertNotIn('must-not-echo', response.text)
                self.assertEqual(self.path.read_bytes(), original)
        response = self.client.put(self.url, headers={**self.headers, 'Content-Type':'application/json'}, content=b'{"password":"must-not-echo"')
        self.assertEqual(response.status_code, 422)
        self.assertNotIn('must-not-echo', response.text)

    def test_read_only_configuration_and_default_external_path(self):
        self.path.chmod(0o400)
        try:
            current = self.get()
            self.assertTrue(current['read_only'])
            self.assertEqual(self.save(dict(current['settings'],revision=current['revision'])).status_code, 503)
        finally: self.path.chmod(0o600)
        with patch.dict(os.environ, {'KAKA_EMAIL_CONFIG':''}), patch.object(config, 'ROOT', self.path.parent/'fresh-deployment'):
            current = self.get()
            self.assertFalse(current['settings']['enabled'])
            response = self.save(dict(current['settings'],revision=current['revision']))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertTrue((self.path.parent/'fresh-deployment/.local/email.yaml').is_file())

    def test_clearing_authentication_and_invalid_config_recovery(self):
        body = self.payload()
        body.update(enabled=True,mode='smtp',smtp_host='smtp.example.invalid',username='studio',password='temporary-secret')
        self.assertEqual(self.save(body).status_code, 200)
        body = self.payload()
        body.update(clear_password=True,username=None)
        self.assertEqual(self.save(body).status_code, 200)
        self.assertFalse(self.get()['password_configured'])
        document = yaml.safe_load(self.path.read_text())
        self.assertIsNone(document['password_file'])
        self.path.write_text('bad: [ YAML')
        current = self.get()
        self.assertEqual(current['error_code'], 'email_configuration_unavailable')
        response = self.save(dict(current['settings'],revision=current['revision']))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(self.get()['error_code'])

    def test_records_pagination_filters_and_admin_access(self):
        for key in ['records-one','records-two','records-three']:
            response = self.client.post('/api/integrations/email/test',headers=self.headers,json={'idempotency_key':key})
            self.assertEqual(response.status_code, 202)
        asyncio.run(email.process_email_once())
        url = '/api/integrations/email/records'
        first = self.client.get(url+'?limit=1').json()
        second = self.client.get(url+'?limit=1&offset=1').json()
        self.assertEqual(first['total'], 3)
        self.assertNotEqual(first['items'][0]['id'], second['items'][0]['id'])
        sent = self.client.get(url+'?status=mock_sent&mode=mock').json()
        self.assertEqual(sent['total'], 1)
        self.assertEqual(sent['items'][0]['recipient'], 'fixed@example.invalid')
        self.assertNotIn('body', sent['items'][0])
        self.assertEqual(self.client.get(url+'?mode=smtp').json()['total'], 0)
        self.assertEqual(self.client.get(url+'?limit=1000').status_code, 422)
        self.assertEqual(self.client.get(url+'?offset=-1').status_code, 422)
        self.assertEqual(self.client.put(self.url,json=self.payload()).status_code, 403)
        with db(write=True) as con:
            con.execute("UPDATE users SET role='operator',permissions=? WHERE id='admin-id'", (json.dumps(['system.manage']),))
        for path in [self.url, url]:
            self.assertEqual(self.client.get(path).status_code, 403)
        self.assertEqual(self.save({}).status_code, 403)

    def test_stale_mock_page_cannot_send_with_a_new_smtp_configuration(self):
        current = self.get()
        body = dict(current['settings'],revision=current['revision'])
        body.update(mode='smtp',smtp_host='smtp.example.invalid')
        self.assertEqual(self.save(body).status_code, 200)
        response = self.client.post('/api/integrations/email/test',headers=self.headers,json={
            'idempotency_key':'stale-mock-view','mock_scenario':'success','config_revision':current['revision']})
        self.assertEqual(response.status_code, 409)
        with db() as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM notification_outbox').fetchone()[0], 0)

    def test_sender_name_default_external_persistence_and_mock_test(self):
        # The fixture uses an older file with no sender_name field.
        self.assertNotIn('sender_name',yaml.safe_load(self.path.read_text()))
        self.assertEqual(self.get()['settings']['sender_name'],'卡卡工坊通知')
        response=self.save(self.payload(sender_name='  卡卡工坊 · 审核团队  '))
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['settings']['sender_name'],'卡卡工坊 · 审核团队')
        self.assertEqual(yaml.safe_load(self.path.read_text())['sender_name'],'卡卡工坊 · 审核团队')
        request=self.client.post('/api/integrations/email/test',headers=self.headers,json={
            'idempotency_key':'sender-name-test','config_revision':response.json()['revision']})
        self.assertEqual(request.status_code,202,request.text)
        asyncio.run(email.process_email_once())
        capture=self.client.get('/api/integrations/email/mock/messages').json()['items'][0]
        self.assertEqual(capture['sender_name'],'卡卡工坊 · 审核团队')
        self.assertEqual(capture['sender_address'],'studio@example.invalid')
        body=self.payload();body.pop('sender_name')
        self.assertEqual(self.save(body).status_code,200)
        self.assertEqual(self.get()['settings']['sender_name'],'卡卡工坊 · 审核团队')
        self.assertEqual(self.save(self.payload(sender_name='')).status_code,200)
        self.assertEqual(self.get()['settings']['sender_name'],'卡卡工坊通知')

    def test_invalid_sender_name_cannot_write_config_or_inject_headers(self):
        original=self.path.read_bytes()
        for name in ['name\r\nBcc: attacker@example.invalid','name\0value','名'*101]:
            with self.subTest(name=repr(name)):
                response=self.save(self.payload(sender_name=name))
                self.assertEqual(response.status_code,422,response.text)
                self.assertEqual(self.path.read_bytes(),original)

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from backend import database, notifications
from backend.database import db, initialize


class NotificationTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.patch=patch.object(database,'DB_PATH',Path(self.temp.name)/'test.sqlite3')
        self.patch.start()
        self.env=patch.dict('os.environ',{'SERVERCHAN_SENDKEY':'SCTtest-only','KAKA_NOTIFICATION_ROUTING':'groups',
            'KAKA_EMAIL_CONFIG':str(Path(self.temp.name)/'email.yaml'),
            'KAKA_NOTIFICATION_GROUPS_CONFIG':str(Path(self.temp.name)/'groups.yaml')})
        self.env.start()
        initialize()

    def tearDown(self):
        self.env.stop()
        self.patch.stop()
        self.temp.cleanup()

    def enqueue(self, con):
        notifications.enqueue_status_change(con,'test-project',2,'草稿','待审核',
            {'name':'测试项目'},{'name':'海底世界'},{'display_name':'Admin'})

    def test_rollback_dedupe_and_exclusive_claim(self):
        with self.assertRaises(RuntimeError):
            with db(write=True) as con:
                self.enqueue(con)
                raise RuntimeError('rollback')
        self.assertIsNone(notifications.claim_next())
        with db(write=True) as con:
            self.enqueue(con)
            self.enqueue(con)
        item=notifications.claim_next()
        self.assertIsNotNone(item)
        self.assertIsNone(notifications.claim_next())
        with db(write=True) as con:
            con.execute('UPDATE notification_outbox SET lease_until=0')
        self.assertIsNone(notifications.claim_next())
        with db() as con:
            self.assertEqual(con.execute('SELECT status FROM notification_outbox').fetchone()[0],'uncertain')

    def test_api_acceptance_errors_and_redaction(self):
        for mode, expected in [('ok','sent'),('rejected','failed'),('limit','retry'),('timeout','uncertain')]:
            with self.subTest(mode=mode):
                with db(write=True) as con:
                    con.execute('DELETE FROM notification_outbox')
                    self.enqueue(con)
                item=notifications.claim_next()
                def handler(request):
                    self.assertEqual(request.method,'POST')
                    self.assertEqual(request.url.host,'sctapi.ftqq.com')
                    if mode=='timeout':
                        raise httpx.ReadTimeout('contains SCTtest-only',request=request)
                    if mode=='limit':
                        return httpx.Response(429)
                    return httpx.Response(200,json={'code':0 if mode=='ok' else 400,'message':'SCTtest-only'})
                async def send():
                    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                        await notifications.deliver(client,item)
                asyncio.run(send())
                with db() as con:
                    row=con.execute('SELECT * FROM notification_outbox').fetchone()
                    self.assertEqual(row['status'],expected)
                    self.assertNotIn('SCTtest-only',str(dict(row)))

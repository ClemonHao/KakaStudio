import asyncio
import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import test_accounts
from backend.database import db

spec = importlib.util.spec_from_file_location('demo_queue_import', Path(__file__).resolve().parents[1] / 'scripts/import-demo-queue.py')
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)


async def idle_worker():
    while True:
        await asyncio.sleep(3600)


class DemoQueueImportTest(unittest.TestCase):
    def setUp(self):
        self.worker = patch('backend.main.notification_worker', idle_worker)
        self.worker.start()
        self.addCleanup(self.worker.stop)
        self.fixture = test_accounts.AccountsTest()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.headers = self.fixture.login()
        self.calls = []

    def request(self, method, path, body=None):
        self.calls.append((method, path))
        response = self.fixture.client.request(method, path, headers=self.headers, **({'json': body} if body is not None else {}))
        self.assertLess(response.status_code, 300, response.text)
        return response.json()

    def test_import_is_repeatable_preserves_business_projects_and_never_dispatches(self):
        with db() as con:
            existing = {r['id']: r['payload'] for r in con.execute('SELECT id,payload FROM video_projects')}
        project, jobs = demo.import_demo(self.request, 'aquarium', 'test-demo')
        again, repeated = demo.import_demo(self.request, 'aquarium', 'test-demo')
        self.assertTrue(project['name'].startswith('[演示]'))
        self.assertEqual(project['id'], again['id'])
        self.assertEqual([j['id'] for j in jobs], [j['id'] for j in repeated])
        self.assertEqual([j['status'] for j in jobs], ['awaiting_configuration'] * 5 + ['cancelled'])
        self.assertEqual(jobs[0]['parameters']['seed'], 0)
        self.assertEqual({j['parameters']['steps'] for j in jobs}, {20, 30, 40, 50, 60, 70})
        self.assertEqual(jobs[4]['kind'], 'full')
        self.assertFalse(any('/dispatch' in path or '/retry' in path for _, path in self.calls))
        with db() as con:
            for pid, payload in existing.items():
                self.assertEqual(con.execute('SELECT payload FROM video_projects WHERE id=?', (pid,)).fetchone()['payload'], payload)
            self.assertEqual(con.execute('SELECT COUNT(*) FROM generation_jobs WHERE project_id=?', (project['id'],)).fetchone()[0], 6)

    def test_partial_failure_can_resume_without_duplicate_tasks(self):
        writes = 0

        def interrupted(method, path, body=None):
            nonlocal writes
            if method == 'POST' and path == '/api/generation/jobs':
                writes += 1
                if writes == 3:
                    raise RuntimeError('模拟网络中断')
            return self.request(method, path, body)

        with self.assertRaisesRegex(RuntimeError, '模拟网络中断'):
            demo.import_demo(interrupted, 'aquarium', 'resume-demo')
        project, jobs = demo.import_demo(self.request, 'aquarium', 'resume-demo')
        self.assertEqual(len(jobs), 6)
        with db() as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM generation_jobs WHERE project_id=?', (project['id'],)).fetchone()[0], 6)

    def test_plan_only_uses_supported_fields_and_batch_keys_are_distinct(self):
        first = demo.plan('aquarium', 'project', 'batch-1')
        second = demo.plan('aquarium', 'project', 'batch-2')
        self.assertEqual(len({j['idempotency_key'] for j in first}), 6)
        self.assertNotEqual(first[0]['idempotency_key'], second[0]['idempotency_key'])
        for job in first:
            self.assertLessEqual(len(job['idempotency_key']), 100)
            self.assertEqual(set(job['parameters']), {'prompt', 'steps', 'seed', 'duration_seconds', 'shot_index'})
            self.assertIn('演示数据', job['parameters']['prompt'])

    def test_client_refuses_credentials_paths_and_redirect_destinations_in_base_url(self):
        for url in ['file:///etc/passwd', 'https://user:password@example.com', 'https://example.com/api', 'https://example.com?token=secret']:
            with self.assertRaises(ValueError):
                demo.Client(url)


if __name__ == '__main__':
    unittest.main()

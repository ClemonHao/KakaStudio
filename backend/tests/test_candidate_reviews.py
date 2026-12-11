import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.database import db
from backend.main import app
from backend.candidate_reviews import REWORK_REASONS, register_output


async def idle_worker():
    await asyncio.Event().wait()


class CandidateReviewTest(unittest.TestCase):
    def setUp(self):
        import test_accounts
        self.fixture=test_accounts.AccountsTest()
        self.worker=patch('backend.main.notification_worker',idle_worker);self.worker.start()
        self.fixture.setUp();self.client=self.fixture.client;self.headers=self.fixture.login()
        self.result_dir=tempfile.TemporaryDirectory()
        self.root_env=patch.dict('os.environ',{'KAKA_CANDIDATE_ROOT':self.result_dir.name});self.root_env.start()
        body=self.fixture.job_body();body['parameters'].update(shot_index=0)
        self.job=self.client.post('/api/generation/jobs',headers=self.headers,json=body).json()
        with db(write=True) as con:
            self.cid=register_output(con,self.job['id'],output_key='first',output_path='mock.mp4',shot_index=0,duration_seconds=5,source='mock')
        self.path='/api/projects/'+body['project_id']+'/candidate-results'

    def tearDown(self):
        self.root_env.stop();self.result_dir.cleanup();self.fixture.tearDown();self.worker.stop()

    def decision(self,**values):
        body={'revision':1,'decision':'rework','reason_ids':['stiff_motion'],'start':0,'end':5,**values}
        return self.client.post(self.path+'/'+self.cid+'/review',headers=self.headers,json=body)

    def test_rework_appends_original_prompt_atomically_and_duplicate_submission_does_not_duplicate_jobs(self):
        original=self.job['parameters']['prompt']
        result=self.decision(reason_ids=['stiff_motion','weak_expression','unstable_background'],custom_instruction='保持服装一致')
        self.assertEqual(result.status_code,200,result.text)
        review=result.json();self.assertTrue(review['rework_prompt'].startswith(original))
        for reason in REWORK_REASONS:self.assertIn(reason['prompt'],review['rework_prompt'])
        self.assertIn('保持服装一致',review['rework_prompt'])
        with db() as con:
            job=con.execute('SELECT * FROM generation_jobs WHERE id=?',(review['rework_job']['id'],)).fetchone()
            parameters=json.loads(job['parameters'])
            self.assertEqual(parameters['prompt'],review['rework_prompt'])
            self.assertNotEqual(parameters['seed'],self.job['parameters']['seed'])
            self.assertEqual(parameters['shot_index'],0)
            self.assertEqual(job['parent_job_id'],self.job['id'])
            self.assertEqual(job['source_candidate_id'],self.cid)
            self.assertEqual(job['status'],'awaiting_configuration')
            self.assertEqual(job['kind'],'candidate')
            self.assertEqual(con.execute('SELECT parameters FROM generation_jobs WHERE id=?',(self.job['id'],)).fetchone()[0],json.dumps(self.job['parameters'],sort_keys=True))
        repeated=self.decision(reason_ids=['stiff_motion','weak_expression','unstable_background'],custom_instruction='保持服装一致')
        self.assertEqual(repeated.json()['rework_job']['id'],review['rework_job']['id'])
        self.assertEqual(self.decision(decision='approve',reason_ids=[]).status_code,409)
        self.assertEqual(self.client.get(self.path).json()['items'][0]['state'],'rework_requested')
        with db() as con:self.assertEqual(con.execute('SELECT COUNT(*) FROM generation_jobs').fetchone()[0],2)

    def test_approval_only_locks_and_never_creates_a_generation_job(self):
        approved=self.decision(decision='approve',reason_ids=[])
        self.assertEqual(approved.status_code,200,approved.text)
        self.assertIsNone(approved.json()['rework_job'])
        with db() as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM generation_jobs').fetchone()[0],1)
            second=register_output(con,self.job['id'],output_key='second',output_path='second.mp4',shot_index=0,duration_seconds=5,source='mock')
        body={'revision':1,'decision':'approve','reason_ids':[],'start':0,'end':5}
        self.assertEqual(self.client.post(self.path+'/'+second+'/review',headers=self.headers,json=body).status_code,409)

    def test_invalid_or_overlong_rework_never_updates_result_or_creates_jobs(self):
        for values in [{'reason_ids':[]},{'end':6},{'start':5},{'reason_ids':['unknown']},{'revision':2},{'reason_ids':['stiff_motion','stiff_motion']},{'decision':'approve'}]:
            self.assertIn(self.decision(**values).status_code,[409,422])
        with db(write=True) as con:
            parameters=dict(self.job['parameters'],prompt='字'*3999)
            con.execute('UPDATE generation_candidates SET parameters_json=? WHERE id=?',(json.dumps(parameters),self.cid))
        self.assertEqual(self.decision().status_code,422)
        with db() as con:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM generation_jobs').fetchone()[0],1)
            self.assertEqual(con.execute('SELECT COUNT(*) FROM candidate_reviews').fetchone()[0],0)
            self.assertEqual(con.execute('SELECT state FROM generation_candidates').fetchone()[0],'pending')

    def test_reviewers_can_request_derived_rework_without_general_generation_permission(self):
        uid=self.fixture.apply(username='clip-reviewer').json()['id']
        self.fixture.approve(uid,self.headers,role='reviewer');self.fixture.members('aquarium',[uid],self.headers)
        with TestClient(app) as reviewer:
            headers=self.fixture.login('clip-reviewer',reviewer)
            self.assertEqual(reviewer.post('/api/generation/jobs',headers=headers,json=self.fixture.job_body()).status_code,403)
            self.assertEqual(reviewer.get(self.path).status_code,200)
            result=reviewer.post(self.path+'/'+self.cid+'/review',headers=headers,json={'revision':1,'decision':'rework','reason_ids':['stiff_motion'],'start':0,'end':5})
            self.assertEqual(result.status_code,200,result.text)
            with db() as con:
                row=con.execute('SELECT * FROM generation_jobs WHERE id=?',(result.json()['rework_job']['id'],)).fetchone()
                self.assertEqual(row['owner_id'],self.job['owner_id'])

    def test_permission_scope_csrf_and_archived_project_checks(self):
        uid=self.fixture.apply(username='outside-reviewer').json()['id']
        self.fixture.approve(uid,self.headers,role='reviewer')
        with TestClient(app) as outsider:
            headers=self.fixture.login('outside-reviewer',outsider)
            self.assertEqual(outsider.get(self.path).status_code,404)
            self.assertEqual(outsider.post(self.path+'/'+self.cid+'/review',headers=headers,json={'revision':1,'decision':'approve','start':0,'end':5}).status_code,404)
            self.assertEqual(outsider.get('/api/generation/candidates/'+self.cid+'/video').status_code,404)
        self.assertEqual(self.client.post(self.path+'/'+self.cid+'/review',json={'revision':1,'decision':'approve','start':0,'end':5}).status_code,403)
        with db(write=True) as con:con.execute("UPDATE engineering_projects SET status='archived' WHERE id='aquarium'")
        self.assertEqual(self.decision().status_code,409)

    def test_output_ingestion_is_idempotent_and_excludes_full_video_jobs_and_unsafe_paths(self):
        with db(write=True) as con:
            self.assertEqual(register_output(con,self.job['id'],output_key='first',output_path='mock.mp4',shot_index=0,duration_seconds=5,source='mock'),self.cid)
            with self.assertRaises(ValueError):register_output(con,self.job['id'],output_key='first',output_path='different.mp4',shot_index=0,duration_seconds=5,source='mock')
            with self.assertRaises(ValueError):register_output(con,self.job['id'],output_key='escape',output_path='../secret.mp4',shot_index=0,duration_seconds=5,source='mock')
            with self.assertRaises(ValueError):register_output(con,self.job['id'],output_key='missing',output_path='not-ready.mp4',shot_index=0,duration_seconds=5)
            con.execute("UPDATE generation_jobs SET kind='full' WHERE id=?",(self.job['id'],))
            with self.assertRaises(ValueError):register_output(con,self.job['id'],output_key='full',output_path='full.mp4',shot_index=0,duration_seconds=5,source='mock')
        self.assertEqual(self.client.get(self.path).json()['items'],[])

    def test_media_requires_scope_and_supports_only_files_within_result_root(self):
        Path(self.result_dir.name,'mock.mp4').write_bytes(b'fake-mp4-fixture')
        self.assertEqual(self.client.get('/api/generation/candidates/'+self.cid+'/video').content,b'fake-mp4-fixture')
        self.assertEqual(self.client.get('/api/generation/candidates/unknown/video').status_code,404)

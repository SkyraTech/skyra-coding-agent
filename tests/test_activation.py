from contextlib import closing
import hashlib
from pathlib import Path
import shutil
import sys
import time
import unittest
import test_source_setup as source

ROOT = source.fixtures.ROOT
ENGINE = ROOT.parent/'skyra-jarvis'
sys.path[:0] = [str(ENGINE/p) for p in ['packages/agent-runtime/src','workers/coding/tests']]
import test_build_jobs
from jarvis_core import Core
from jarvis_core.api import Credential, create_app
from jarvis_runtime import RepairRuntime
from skyra_coding import FileWorker
from skyra_coding.native import NativeExecutor, NativeProfile


class ActivationTests(unittest.TestCase):
    call = source.SourceSetupTests.call
    setUpFolder = source.SourceSetupTests.setUpFolder
    request = source.SourceSetupTests.request
    body = source.SourceSetupTests.body
    review = source.SourceSetupTests.review
    prepare = source.SourceSetupTests.prepare
    tearDown = source.SourceSetupTests.tearDown

    def setUp(self):
        source.SourceSetupTests.setUp(self)
        (self.folder/'test_app.py').write_text('import unittest\nfrom app import answer\nclass TestAnswer(unittest.TestCase):\n    def test_answer(self): self.assertEqual(answer(),42)\n',encoding='utf-8')
        self.client.close()
        with closing(Core(self.database)) as core: self.legacy = core.create_project('owner','Legacy')
        for token in ['worker','other-worker']:
            self.credentials.append(Credential(hashlib.sha256(token.ljust(40,'_').encode()).hexdigest(),'owner','worker',frozenset([self.legacy])))
        self.worker = FileWorker({},self.root/'evidence',NativeExecutor([NativeProfile('host-python',(sys.executable,'-m','unittest','test_app.py'),('test_app.py',),30)],owner_enabled=True))
        self.provider = test_build_jobs.Provider()
        self.runtime = RepairRuntime(self.worker,{'fixture':self.provider})
        self.open_app()
        self.prepared = self.prepare().json()['preparation']

    def open_app(self):
        self.client = source.fixtures.TestClient(create_app(self.database,self.credentials,self.worker,self.runtime,unattended_enabled=True),base_url='http://127.0.0.1',client=('127.0.0.1',50000))

    def activation(self, action='', body=None, method='POST', token='owner'):
        return self.call(f'/v1/projects/{self.project}/source-activation'+('/'+action if action else ''),body,token,method)

    def input(self):
        response = self.activation(method='GET')
        self.assertEqual(200,response.status_code,response.text)
        options = response.json()
        runtime = next(r for r in options['runtimes'] if r['kind']=='python-unittest')
        worker = next(w for w in options['workers'] if w['id']==__import__('skyra_coding_service.activation',fromlist=['checksum']).checksum([self.credentials[-2].token_sha256,'worker']))
        return dict(preparation='source-intent',runtime_id=runtime['id'],worker_id=worker['id'],mode='ask',timeout=30)

    def activate(self):
        body=self.input();review=self.activation('preview',body)
        self.assertEqual(200,review.status_code,review.text)
        response=self.activation('confirm',dict(**body,expected_sha256=review.json()['sha256'],request_id='activate',allow_native_execution=True))
        self.assertEqual(201,response.status_code,response.text)
        return response.json()['activation']

    def test_activation_registers_snapshot_and_only_scoped_worker_without_starting_work(self):
        self.assertEqual(403,self.call('/v1/runner/tick',{'project':self.project},'worker').status_code)
        value=self.activate();self.assertTrue(value['active'])
        cfg=value['config']
        with closing(Core(self.database)) as core:
            policy=core._owned('owner',self.project)
            self.assertEqual('ask',policy['mode'])
            self.assertIn(cfg['workspace'],policy['resources']);self.assertNotIn(cfg['source'],policy['resources'])
            self.assertEqual(0,core.db.execute('SELECT count(*) FROM build_jobs').fetchone()[0])
        self.assertEqual(0,self.provider.calls)
        projects=self.call('/v1/runner/projects',token='worker',method='GET').json()['projects']
        self.assertIn(self.project,projects)
        self.assertNotIn(self.project,self.call('/v1/runner/projects',token='other-worker',method='GET').json()['projects'])
        self.assertEqual(403,self.call('/v1/runner/tick',{'project':self.project},'other-worker').status_code)
        self.assertEqual(200,self.call('/v1/runner/tick',{'project':self.project},'worker').status_code)

    def test_restart_restores_activation_without_rebinding(self):
        value=self.activate();cfg=value['config'];self.client.close()
        self.worker.workspaces[(self.project,cfg['workspace'])].root.joinpath('app.py').write_text('def answer():\n    return 42\n',encoding='utf-8')
        self.worker=FileWorker({},self.root/'evidence',NativeExecutor([NativeProfile('host-python',(sys.executable,'-m','unittest','test_app.py'),('test_app.py',),30)],owner_enabled=True))
        self.runtime=RepairRuntime(self.worker,{'fixture':self.provider});self.open_app()
        restored=self.activation('request',{'request_id':'activate'}).json()['activation']
        self.assertTrue(restored['active']);self.assertEqual(cfg,restored['config'])
        self.assertIn('return 42',self.worker.workspaces[(self.project,cfg['workspace'])].read('app.py')['content'])
        self.assertTrue(self.request('request',{'request_id':'source-intent'}).json()['preparation']['snapshot_intact'])

    def test_withdrawal_blocks_late_activation_without_changing_policy(self):
        body=self.input();review=self.activation('preview',body).json()
        request=dict(request_id='withdrawn',expected_sha256=review['sha256'])
        self.assertTrue(self.activation('withdraw',request).json()['withdrawn'])
        response=self.activation('confirm',dict(**body,**request,allow_native_execution=True))
        self.assertEqual(409,response.status_code)
        with closing(Core(self.database)) as core:self.assertEqual('read_only',core._owned('owner',self.project)['mode'])

    def test_permission_mode_cannot_change_under_the_same_review(self):
        body=self.input();review=self.activation('preview',body).json();body['mode']='full'
        self.assertEqual(409,self.activation('confirm',dict(**body,expected_sha256=review['sha256'],request_id='mode-change',allow_native_execution=True)).status_code)

    def test_source_policy_and_consent_are_rechecked(self):
        body=self.input();review=self.activation('preview',body).json()
        (self.folder/'app.py').write_text('changed',encoding='utf-8')
        response=self.activation('confirm',dict(**body,expected_sha256=review['sha256'],request_id='stale',allow_native_execution=True))
        self.assertEqual(409,response.status_code,response.text)
        self.assertEqual(422,self.activation('confirm',dict(**body,expected_sha256=review['sha256'],request_id='no-consent',allow_native_execution=False)).status_code)
        self.assertEqual(422,self.activation('confirm',dict(**body,expected_sha256=review['sha256'],request_id='numeric-consent',allow_native_execution=1)).status_code)
        self.assertEqual(403,self.activation(method='GET',token='agent').status_code)

    def test_node_test_preset_uses_only_trusted_binary_and_selected_tests(self):
        node=shutil.which('node')
        if not node: self.skipTest('Node host executable unavailable')
        self.worker.sandbox.profiles['host-node']=NativeProfile('host-node',(node,'--test','test_app.mjs'),('test_app.mjs',),30)
        (self.folder/'app.mjs').write_text('export const answer=42;\n',encoding='utf-8')
        (self.folder/'test_app.mjs').write_text("import {test} from 'node:test';\nimport assert from 'node:assert/strict';\nimport {answer} from './app.mjs';\ntest('answer',()=>assert.equal(answer,42));\n",encoding='utf-8')
        selected=dict(files=['app.mjs','test_app.mjs'],protected_paths=['test_app.mjs'],request_id='node-source')
        review=self.request('preview',selected).json()
        self.assertEqual(201,self.request('prepare',dict(**selected,expected_sha256=review['sha256'])).status_code)
        opts=self.activation(method='GET').json();runtime=next(r for r in opts['runtimes'] if r['kind']=='node-test')
        body=dict(preparation='node-source',runtime_id=runtime['id'],worker_id=opts['workers'][0]['id'],mode='full',timeout=30)
        review=self.activation('preview',body).json()
        result=self.activation('confirm',dict(**body,expected_sha256=review['sha256'],request_id='node-activate',allow_native_execution=True))
        self.assertEqual(201,result.status_code,result.text)
        cfg=result.json()['activation']['config']
        with closing(Core(self.database)) as core:
            task=core.create_task('owner',self.project,'execute',cfg['workspace'],{'operation':'test','profile':cfg['profile']['name']},'node-test')
            token=core.start('owner',task)['lease_token']
            report=self.worker.perform(core,'owner',task,token)
            self.assertTrue(report['success'],report)


if __name__=='__main__':unittest.main()

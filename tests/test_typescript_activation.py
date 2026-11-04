import json
from contextlib import closing
import unittest
import test_activation as base
from jarvis_core import Core
from jarvis_core.api import create_app
from jarvis_runtime import node_calibration
from skyra_coding.toolchains import selected_typescript_argv, runtime_fields


class TypeScriptActivationTests(unittest.TestCase):
    call = base.ActivationTests.call
    setUpFolder = base.ActivationTests.setUpFolder
    request = base.ActivationTests.request
    body = base.ActivationTests.body
    review = base.ActivationTests.review
    prepare = base.ActivationTests.prepare
    tearDown = base.ActivationTests.tearDown
    activation = base.ActivationTests.activation

    def setUp(self):
        self.tools = node_calibration.toolchain()
        base.ActivationTests.setUp(self)

    def open_app(self):
        self.client = base.source.fixtures.TestClient(create_app(self.database,self.credentials,self.worker,self.runtime,
            unattended_enabled=True,typescript_toolchain=self.tools),base_url='http://127.0.0.1',client=('127.0.0.1',50000))

    def selected(self, package=None, reserved=False):
        (self.folder/'src').mkdir(); (self.folder/'tests').mkdir()
        (self.folder/'src/math.ts').write_text('export function answer(): number { return 42; }\n',encoding='utf-8')
        (self.folder/'tests/math.test.mjs').write_text("import {test} from 'node:test';import a from 'node:assert/strict';import {answer} from '../src/math.ts';test('math',()=>{console.log('NODE_TEST_EXECUTED');a.equal(Number(answer()),42)});",encoding='utf-8')
        (self.folder/'package.json').write_text(json.dumps({'type':'module','scripts':{'test':'MUST_NOT_RUN'}} if package is None else package),encoding='utf-8')
        (self.folder/'tsconfig.json').write_text('{"compilerOptions":{"strict":false},"files":[]}',encoding='utf-8')
        body=dict(files=['src/math.ts','tests/math.test.mjs','package.json','tsconfig.json'],protected_paths=['tests/math.test.mjs'],request_id='ts-source')
        if reserved:
            (self.folder/'.SKYRA-TYPECHECK.JSON').write_text('{}',encoding='utf-8')
            body['files'].append('.SKYRA-TYPECHECK.JSON')
        review=self.request('preview',body).json()
        self.assertEqual(201,self.request('prepare',{**body,'expected_sha256':review['sha256']}).status_code)
        options=self.activation(method='GET').json()
        runtime=next(r for r in options['runtimes'] if r['kind']=='node-typescript-selected-v1')
        return dict(preparation='ts-source',runtime_id=runtime['id'],worker_id=options['workers'][0]['id'],mode='full',timeout=60)

    def register(self):
        body=self.selected()
        review=self.activation('preview',body)
        self.assertEqual(200,review.status_code,review.text)
        self.assertFalse(review.json()['plan']['validation']['project_scripts_executed'])
        self.assertFalse(review.json()['plan']['validation']['dependencies_provisioned'])
        result=self.activation('confirm',{**body,'expected_sha256':review.json()['sha256'],'request_id':'ts-runtime','allow_native_execution':True})
        self.assertEqual(201,result.status_code,result.text)
        return result.json()['activation']['config']

    def execute(self,cfg,request='execute-ts'):
        with closing(Core(self.database)) as core:
            task=core.create_task('owner',self.project,'execute',cfg['workspace'],{'operation':'test','profile':cfg['profile']['name']},request)
            token=core.start('owner',task)['lease_token']
            report=self.worker.perform(core,'owner',task,token)
            evidence=self.worker.evidence(report['evidence'][0])['result']
            return report,evidence

    def test_real_compiler_and_node_tests_run_from_snapshot_without_package_scripts(self):
        cfg=self.register()
        self.assertEqual({self.tools['compiler']:self.tools['compiler_sha256']},self.worker.toolchain_bindings[(self.project,cfg['workspace'])])
        report,evidence=self.execute(cfg)
        self.assertTrue(report['success'],evidence)
        self.assertIn('NODE_TEST_EXECUTED',evidence['output'])
        self.assertTrue(evidence['cleanup_confirmed'])
        self.assertFalse((self.folder/'.skyra-typecheck.json').exists())
        self.assertFalse((self.worker.workspaces[(self.project,cfg['workspace'])].root/'.skyra-typecheck.json').exists())
        self.assertIn('return 42',(self.folder/'src/math.ts').read_text())

    def test_fixed_strict_config_catches_type_error_before_runtime_tests(self):
        cfg=self.register()
        self.worker.workspaces[(self.project,cfg['workspace'])].root.joinpath('src/math.ts').write_text("export function answer(): number { return '42'; }",encoding='utf-8')
        report,evidence=self.execute(cfg)
        self.assertFalse(report['success'],evidence)
        self.assertIn('TS2322',evidence['output'])
        self.assertNotIn('NODE_TEST_EXECUTED',evidence['output'])
        self.assertTrue(evidence['cleanup_confirmed'])

    def test_implicit_any_is_rejected_by_host_strict_configuration(self):
        cfg=self.register()
        self.worker.workspaces[(self.project,cfg['workspace'])].root.joinpath('src/math.ts').write_text('export function answer(untyped) { return 42; }',encoding='utf-8')
        report,evidence=self.execute(cfg)
        self.assertFalse(report['success'],evidence)
        self.assertIn('TS7006',evidence['output'])
        self.assertNotIn('NODE_TEST_EXECUTED',evidence['output'])

    def test_non_object_package_is_rejected_before_execution(self):
        body=self.selected(package=[])
        self.assertEqual(422,self.activation('preview',body).status_code)
        self.assertEqual(0,self.provider.calls)

    def test_reserved_host_config_cannot_shadow_selected_source(self):
        body=self.selected(reserved=True)
        self.assertEqual(422,self.activation('preview',body).status_code)

    def test_runtime_binding_rejects_changed_command_or_tests(self):
        cfg=self.register()
        altered=json.loads(json.dumps(cfg)); altered['profile']['argv'][-1]='tests/unreviewed.mjs'
        with self.assertRaises(ValueError): runtime_fields(altered)
        altered=json.loads(json.dumps(cfg)); altered['runtime']['test_paths']=['tests/unreviewed.mjs']
        with self.assertRaises(ValueError): runtime_fields(altered)
        with self.assertRaises(ValueError): selected_typescript_argv(self.tools,['tests/a.mjs','tests/a.mjs'])

    def test_restart_restores_pinned_toolchain_without_execution(self):
        cfg=self.register(); self.client.close()
        host=self.worker.sandbox.profiles['host-python']
        self.worker=base.FileWorker({},self.root/'evidence',base.NativeExecutor([host],owner_enabled=True))
        self.runtime=base.RepairRuntime(self.worker,{'fixture':self.provider})
        self.open_app()
        restored=self.activation('request',{'request_id':'ts-runtime'}).json()['activation']
        self.assertTrue(restored['active'],restored)
        self.assertEqual(cfg,restored['config'])
        self.assertEqual(0,self.provider.calls)

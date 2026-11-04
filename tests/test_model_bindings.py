"""Real PostgreSQL/DPAPI to canonical coding engine; deterministic provider, zero external calls."""
import os
from pathlib import Path
import sys
import unittest
import time
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'tests'),str(ROOT/'services/coding/src'),str(ROOT.parent/'skyra-jarvis/apps/desktop')]
import test_delegation
from bootstrap import protect
from jarvis_runtime import RepairRuntime
from jarvis_core.build_jobs import BuildJobs
from skyra_coding_service.postgres import Database,private_dsn,CatalogueConflict
from skyra_coding_service.provider_catalog import ProviderCatalogue,CreateProvider
from skyra_coding_service.credentials import CredentialVault
from skyra_coding_service.model_catalog import ModelCatalogue
from skyra_coding_service.model_bindings import BindingInput,BindingStore,BoundProvider,register_bindings
from skyra_coding_service.model_bindings_api import install_model_bindings


@unittest.skipUnless(os.environ.get('SKYRA_CODE_POSTGRES_TEST')=='1','Explicit local PostgreSQL opt-in required')
class BindingTests(unittest.TestCase):
    def setUp(self):
        self.fixture=test_delegation.DelegationTests();self.fixture.setUp();f=self.fixture
        self.db=Database(private_dsn(Path(os.environ['LOCALAPPDATA'])/'SkyraTech/CodingAgent/Workbench'))
        self.vault=CredentialVault(self.db,protect);self.store=BindingStore(self.db)
        self.provider=ProviderCatalogue(self.db).mutate('owner',CreateProvider(provider_code='groq',display_name='Disposable binding test',
            adapter_key='openai_chat_completions',base_url='https://api.groq.com/openai/v1',is_enabled=True,request_id=str(uuid4())))['provider']
        self.secret='generated-test-'+uuid4().hex
        self.vault.store('owner',self.provider['provider_id'],'GROQ_API_KEY_1',self.secret)
        models=ModelCatalogue(self.db,self.vault)
        models.refresh('owner',self.provider,lambda u,h:{'data':[{'id':'openai/gpt-oss-20b','context_window':131072}]})
        self.model=models.list('owner')[0]['model_id']
        self.body=BindingInput(model_id=self.model,key_slot='GROQ_API_KEY_1',request_id=str(uuid4()))
        self.factories=0
        def factory(provider,model,key,**settings):
            self.factories+=1;self.assertEqual(self.secret,key);self.assertEqual('groq',provider)
            self.assertEqual('openai/gpt-oss-20b',model)
            self.assertTrue(settings['force_official_endpoint']);return f.provider
        self.factory=factory
        app=f.app();install_model_bindings(app,self.store,self.vault,f.runtime,f.database,factory)
        f.client.close();f.client=test_delegation.local_client(app)

    def tearDown(self):
        with self.db.transaction() as db:
            db.execute('DELETE FROM skyra_code.coding_model_bindings WHERE owner_actor=%s AND project_id=%s',('owner',self.fixture.project))
            for table in ('provider_models','provider_credentials'):
                db.execute('DELETE FROM skyra_code.'+table+' WHERE provider_id=%s',(self.provider['provider_id'],))
            db.execute('DELETE FROM skyra_code.model_providers WHERE provider_id=%s',(self.provider['provider_id'],))
        self.fixture.tearDown()

    def register(self):
        f=self.fixture;path=f'/v1/projects/{f.project}/model-bindings/create'
        response=f.call('POST',path,self.body.model_dump(),'owner-token')
        self.assertEqual(200,response.status_code,response.text);return response.json()

    def test_registration_replay_and_owner_review_to_protected_execution(self):
        f=self.fixture;binding=self.register()
        self.assertEqual(binding,self.register());self.assertFalse(binding['starts_work'])
        self.assertEqual(0,self.factories);self.assertEqual(0,f.provider.calls)
        self.assertEqual(0,f.core.db.execute('SELECT count(*) FROM coding_connections').fetchone()[0])
        template={**f.template,'provider':binding['runtime_provider'],'auto_accept':True}
        body={'template':template,'total_calls':2,'expires':int(time.time())+3600}
        preview=f.call('POST',f'/v1/projects/{f.project}/coding-setup/preview',body,'owner-token')
        self.assertEqual(200,preview.status_code,preview.text)
        self.assertEqual('GROQ_API_KEY_1',preview.json()['plan']['provider_binding']['key_slot'])
        self.assertEqual(24000,preview.json()['plan']['provider_binding']['max_context_bytes'])
        confirmed=f.call('POST',f'/v1/projects/{f.project}/coding-setup/confirm',
            {**body,'expected_sha256':preview.json()['sha256'],'request_id':'model-binding-owner-review'},'owner-token')
        self.assertEqual(201,confirmed.status_code,confirmed.text);connection=confirmed.json()
        task=f.submit(connection,token='owner-token').json()
        # Reconstruct the runtime registry from database metadata, not decrypted keys.
        f.runtime=RepairRuntime(f.worker,{'fixture':f.provider})
        register_bindings(f.runtime,self.store,self.vault,'owner',self.factory)
        f.jobs=BuildJobs(f.runtime)
        result=f.drive(task['task_id'],'completed')
        self.assertEqual(1,self.factories);self.assertEqual(1,f.provider.calls)
        self.assertEqual('completed',result['state'])
        self.assertEqual(binding['runtime_provider'],result['config']['provider'])
        self.assertIn('return 42',f.workspace.read('app.py')['content'])
        self.assertIn('return 41',(f.source/'app.py').read_text())
        proposal=f.runtime.get(f.core,'owner',result['proposal'])
        self.assertEqual('openai/gpt-oss-20b',proposal['model'])

    def test_owner_project_scope_idempotency_and_no_delegate_registration(self):
        f=self.fixture;b=self.register()
        denied=f.call('POST',f'/v1/projects/{f.project}/model-bindings/create',self.body.model_dump(),'jarvis-token')
        self.assertEqual(403,denied.status_code)
        with self.assertRaises(CatalogueConflict):self.store.create('owner',f.project,self.body.model_copy(update={'max_output_tokens':2048}))
        provider=f.runtime.providers[b['runtime_provider']]
        with self.assertRaises(ValueError):provider.check_scope('owner',f.other_project)
        with self.assertRaises(ValueError):provider.check_scope('another-owner',f.project)
        from jarvis_core import Denied
        with self.assertRaises(Denied):f.jobs.binding(f.core,'owner',f.other_project,'workspace:fixture','unit',b['runtime_provider'])
        self.assertEqual(0,self.factories)
        # Revocation must remain available even when the execution runtime is offline.
        app=f.app();install_model_bindings(app,self.store,self.vault,None,f.database,self.factory)
        with test_delegation.local_client(app) as offline:
            headers={'Authorization':'Bearer '+test_delegation.secret('owner-token')}
            response=offline.post(f"/v1/projects/{f.project}/model-bindings/{b['binding_id']}/disable",headers=headers,json={})
            self.assertEqual(200,response.status_code)
            self.assertFalse(response.json()['is_enabled'])

    def test_rotation_disable_and_context_limits_prevent_provider_construction(self):
        f=self.fixture;b=self.register();provider=f.runtime.providers[b['runtime_provider']]
        connection=f.approve(token='owner-token',template={**f.template,'provider':b['runtime_provider']})
        with self.assertRaises(ValueError):provider.complete('system','x'*24001,{})
        with self.db.transaction() as db:
            db.execute('UPDATE skyra_code.provider_models SET output_token_limit=256 WHERE model_id=%s',(self.model,))
        with self.assertRaises(ValueError):provider.check_scope('owner',f.project)
        with self.db.transaction() as db:
            db.execute('UPDATE skyra_code.provider_models SET output_token_limit=65536 WHERE model_id=%s',(self.model,))
        proposal=f.runtime.create(f.core,'owner',f.project,'workspace:fixture','unit',b['runtime_provider'],
                                  'Make answer return 42',['app.py','tests/test_app.py'],[],'planned-before-key-rotation')
        self.vault.store('owner',self.provider['provider_id'],'GROQ_API_KEY_1','replacement-'+uuid4().hex)
        state=f.call('GET',f"/v1/projects/{f.project}/coding-connections",token='owner-token')
        self.assertEqual('provider_unavailable',next(row for row in state.json()['connections'] if row['id']==connection['id'])['state'])
        self.assertEqual(403,f.submit(connection,token='owner-token').status_code)
        with self.assertRaises(ValueError):provider.complete('system','{}',{})
        with self.assertRaises(test_delegation.Conflict):f.runtime.generate(f.core,'owner',proposal)
        self.store.disable('owner',f.project,b['binding_id']);self.store.disable('owner',f.project,b['binding_id'])
        with self.assertRaises(ValueError):provider.check_scope('owner',f.project)
        with self.assertRaises(test_delegation.Conflict):f.jobs.binding(f.core,'owner',f.project,'workspace:fixture','unit',b['runtime_provider'])
        self.assertEqual(0,self.factories)


if __name__=='__main__':unittest.main()

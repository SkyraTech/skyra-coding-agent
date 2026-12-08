import io,json,sys,unittest,os,urllib.error
from uuid import uuid4
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'services/coding/src'),str(ROOT.parent/'skyra-jarvis/packages/agent-runtime/src'),
    str(ROOT.parent/'skyra-jarvis/services/core/src'),str(ROOT.parent/'skyra-jarvis/apps/desktop'),
    str(ROOT.parent/'skyra-jarvis/workers/coding/src'),str(ROOT.parent/'skyra-jarvis/services/runner/src')]
from skyra_coding_service.online_provider import NvidiaProvider
from skyra_coding_service.responses import IncompleteResponse

class NvidiaTests(unittest.TestCase):
    def test_line_anchor_schema_is_prompted_without_structured_wire_format(self):
        schema = {'properties': {'patches': {'items': {'properties': {'start_line': {'type': 'integer'}}}}}}
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.return_value = io.BytesIO(
                b'{"choices":[{"finish_reason":"stop","message":{"content":"{}"}}]}')
            NvidiaProvider('nvidia','fixture/model','x'*30,structured_output=True).complete('s','c',schema)
            body = json.loads(build.return_value.open.call_args.args[0].data)
            self.assertNotIn('response_format', body)
            self.assertIn('start_line', body['messages'][0]['content'])

    def test_factory_enables_schema_only_for_live_verified_capability(self):
        from skyra_coding_service.online_provider import create_online_provider
        known='nvidia/nemotron-3-ultra-550b-a55b'
        self.assertTrue(create_online_provider('nvidia',known,'x'*30).structured_output)
        self.assertFalse(create_online_provider('nvidia','fixture/unknown','x'*30).structured_output)
        self.assertFalse(create_online_provider('nvidia',known,'x'*30,structured_output=False).structured_output)

    def test_structured_output_is_explicit_and_single_attempt(self):
        schema={'type':'object','properties':{'reply':{'type':'string'}},'required':['reply']}
        class Opener:
            def open(inner,request,timeout):
                body=json.loads(request.data)
                self.assertEqual({'type':'json_schema','json_schema':{'name':'skyra_decision','schema':schema}},body['response_format'])
                return io.BytesIO(b'{"choices":[{"finish_reason":"stop","message":{"content":"{\\"reply\\":\\"ok\\"}"}}]}')
        with patch('urllib.request.build_opener',return_value=Opener()) as build:
            result,_=NvidiaProvider('nvidia','fixture/model','x'*30,structured_output=True).complete('s','c',schema)
        self.assertEqual({'reply':'ok'},json.loads(result));self.assertEqual(1,build.call_count)

    def test_pinned_single_attempt_json_and_private_reasoning_excluded(self):
        provider=NvidiaProvider('nvidia','z-ai/glm-5.3','test-only-'+'a'*32)
        class Opener:
            def open(inner,request,timeout):
                self.assertEqual('https://integrate.api.nvidia.com/v1/chat/completions',request.full_url)
                self.assertEqual(90,timeout)
                body=json.loads(request.data)
                self.assertEqual(4096,body['max_tokens']);self.assertNotIn('tools',body)
                self.assertNotIn('temperature',body)  # Respect each model's provider default.
                self.assertIn('schema',body['messages'][0]['content'])
                return io.BytesIO(json.dumps({'choices':[{'finish_reason':'stop','message':{'content':'{"status":"ok"}','reasoning_content':'private analysis'}}],
                    'usage':{'prompt_tokens':3,'completion_tokens':5,'total_tokens':8}}).encode())
        with patch('urllib.request.build_opener',return_value=Opener()) as build:
            text,usage=provider.complete('Return JSON','fixed diagnostic',{'type':'object'})
        self.assertEqual('{"status":"ok"}',text);self.assertNotIn('private',str((text,usage)));self.assertEqual(1,build.call_count)

    def test_output_limit_is_not_success_and_configuration_is_bounded(self):
        class Opener:
            def open(self,*args,**kwargs):return io.BytesIO(b'{"choices":[{"finish_reason":"length","message":{"content":"partial"}}]}')
        with patch('urllib.request.build_opener',return_value=Opener()):
            with self.assertRaises(IncompleteResponse):NvidiaProvider('nvidia','z-ai/glm-5.3','x'*30).complete('s','c',{})
        for settings in [{'timeout':0},{'max_output_tokens':8193},{'force_official_endpoint':False}]:
            with self.assertRaises(ValueError):NvidiaProvider('nvidia','z-ai/glm-5.3','x'*30,**settings)

    def test_error_codes_remain_classifiable_without_error_bodies_or_credentials(self):
        from jarvis_runtime.responses import failure_code
        provider=NvidiaProvider('nvidia','z-ai/glm-5.3','x'*30)
        for error,expected in [(urllib.error.HTTPError('https://integrate.api.nvidia.com/v1/chat/completions',403,'private diagnostic',{},None),'provider_http_403'),(TimeoutError('private diagnostic'),'provider_timeout'),(urllib.error.URLError('private diagnostic'),'provider_connection_failed')]:
            with patch('urllib.request.build_opener') as build:
                build.return_value.open.side_effect=error
                try:provider.complete('s','c',{})
                except Exception as safe:
                    self.assertEqual(expected,failure_code(safe,'probe_failed',provider_failure=True))
                    self.assertNotIn('private diagnostic',str(safe));self.assertNotIn('x'*30,str(safe))
                else:self.fail('Expected safe transport failure')

@unittest.skipUnless(os.environ.get('SKYRA_CODE_POSTGRES_TEST')=='1','Explicit PostgreSQL opt-in required')
class NvidiaDatabaseTests(unittest.TestCase):
    def test_encrypted_key_discovery_unknown_limits_and_bound_configuration(self):
        from bootstrap import protect
        from skyra_coding_service.postgres import Database,private_dsn
        from skyra_coding_service.credentials import CredentialVault
        from skyra_coding_service.provider_catalog import ProviderCatalogue,CreateProvider
        from skyra_coding_service.model_catalog import ModelCatalogue
        from skyra_coding_service.model_bindings import BindingStore,BindingInput
        actor='nvidia-test-'+uuid4().hex
        db=Database(private_dsn(Path(os.environ['LOCALAPPDATA'])/'SkyraTech/CodingAgent/Workbench'))
        provider=ProviderCatalogue(db).mutate(actor,CreateProvider(provider_code='nvidia',display_name='Disposable NVIDIA fixture',
            adapter_key='openai_chat_completions',base_url='https://integrate.api.nvidia.com/v1',is_enabled=True,request_id=str(uuid4())))['provider']
        try:
            vault=CredentialVault(db,protect);secret='generated-fixture-'+uuid4().hex
            vault.store(actor,provider['provider_id'],'NVIDIA_API_KEY_1',secret)
            self.assertEqual(secret,vault.read(actor,provider['provider_id'],'NVIDIA_API_KEY_1'))
            models=ModelCatalogue(db,vault);models.refresh(actor,provider,lambda u,h:{'data':[{'id':'z-ai/glm-5.3'}]})
            model=models.list(actor)[0];self.assertIsNone(model['output_token_limit'])
            bindings=BindingStore(db);body=BindingInput(model_id=model['model_id'],key_slot='NVIDIA_API_KEY_1',request_id=str(uuid4()))
            bound=bindings.create(actor,'fixture-project',body)
            checked=bindings.checked(actor,'fixture-project',bound['binding_id'])
            self.assertEqual('nvidia',checked['provider_code']);self.assertEqual(4096,checked['max_output_tokens'])
            with db.transaction() as tx:row=tx.execute('SELECT key_ciphertext FROM skyra_code.provider_credentials WHERE provider_id=%s',(provider['provider_id'],)).fetchone()
            self.assertNotIn(secret,row['key_ciphertext']);self.assertNotIn(secret,str(vault.statuses(actor)))
            with self.assertRaises(ValueError):bindings.checked('other-owner','fixture-project',bound['binding_id'])
        finally:
            with db.transaction() as tx:
                tx.execute('DELETE FROM skyra_code.coding_model_bindings WHERE owner_actor=%s',(actor,))
                for table in ('provider_models','provider_credentials'):tx.execute('DELETE FROM skyra_code.'+table+' WHERE provider_id=%s',(provider['provider_id'],))
                tx.execute('DELETE FROM skyra_code.model_providers WHERE provider_id=%s',(provider['provider_id'],))

if __name__=='__main__':unittest.main()

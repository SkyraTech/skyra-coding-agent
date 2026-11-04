import os
from pathlib import Path
import sys
import unittest
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'services/coding/src'),str(ROOT.parent/'skyra-jarvis/apps/desktop')]
from bootstrap import protect
from skyra_coding_service.postgres import Database,private_dsn
from skyra_coding_service.credentials import CredentialVault
from skyra_coding_service.provider_catalog import ProviderCatalogue,CreateProvider
from skyra_coding_service.model_catalog import ModelCatalogue,discover,DiscoveryFailed


class DiscoveryTests(unittest.TestCase):
    def test_nvidia_live_shortlist_unknown_limits_and_auth_header(self):
        def get(url,headers):
            self.assertEqual('https://integrate.api.nvidia.com/v1/models',url)
            self.assertEqual('Bearer test-key',headers['Authorization'])
            return {'data':[{'id':name} for name in ['z-ai/glm-5.3','nvidia/nemotron-3-ultra-550b-a55b','nvidia/nemotron-3-embed-1b','unknown/model']]}
        rows=discover('nvidia','test-key',get)
        self.assertEqual(['z-ai/glm-5.3','nvidia/nemotron-3-ultra-550b-a55b'],[r['model_code'] for r in rows])
        self.assertIsNone(rows[0]['output_token_limit'])
        self.assertIsNone(rows[0]['supports_reasoning'])
        self.assertIsNone(rows[0]['published_tokens_per_second'])
        self.assertTrue(rows[0]['documentation_url'].startswith('https://docs.api.nvidia.com/'))

    def test_filters_specialized_gemini_and_keeps_real_limits(self):
        names=['gemini-3.8-flash','gemini-3.8-flash-image','gemini-omni-flash-preview','gemini-3.5-transcribe','gemini-nano-banana-2.1','gemini-2.5-computer-use-preview']
        def get(url,headers):
            self.assertEqual('test-key',headers['x-goog-api-key']);self.assertNotIn('test-key',url)
            return {'models':[dict(name='models/'+n,supportedGenerationMethods=['generateContent'],inputTokenLimit=1048576,outputTokenLimit=65536,thinking=True) for n in names]}
        rows=discover('gemini','test-key',get)
        self.assertEqual(['gemini-3.8-flash'],[r['model_code'] for r in rows])
        self.assertEqual(1048576,rows[0]['input_token_limit']);self.assertIsNone(rows[0]['published_tokens_per_second'])

    def test_groq_reviewed_text_models_only_and_no_latency_invention(self):
        rows=discover('groq','test-key',lambda u,h:{'data':[{'id':name,'active':True,'context_window':131072} for name in ['openai/gpt-oss-20b','whisper-large-v3','unknown-model','openai/gpt-oss-safeguard-20b']]})
        self.assertEqual(1,len(rows));self.assertEqual(1000,rows[0]['published_tokens_per_second'])
        self.assertNotIn('latency_ms',rows[0]);self.assertNotIn('is_free',rows[0])

    def test_bad_and_incomplete_pagination_fails_without_partial_result(self):
        with self.assertRaises(DiscoveryFailed):discover('gemini','test',lambda u,h:{'models':[],'nextPageToken':'loop'})
        with self.assertRaises(DiscoveryFailed):discover('groq','test',lambda u,h:{'data':[{'id':'bad?token'}]})


@unittest.skipUnless(os.environ.get('SKYRA_CODE_POSTGRES_TEST')=='1','Explicit PostgreSQL opt-in required')
class ModelDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.actor='models-test-'+uuid4().hex
        self.db=Database(private_dsn(Path(os.environ['LOCALAPPDATA'])/'SkyraTech/CodingAgent/Workbench'))
        self.vault=CredentialVault(self.db,protect);self.models=ModelCatalogue(self.db,self.vault)
        self.provider=ProviderCatalogue(self.db).mutate(self.actor,CreateProvider(provider_code='groq',display_name='Groq',
            adapter_key='openai_chat_completions',base_url='https://api.groq.com/openai/v1',is_enabled=True,request_id=str(uuid4())))['provider']
        self.vault.store(self.actor,self.provider['provider_id'],'GROQ_API_KEY_1','test-only-'+uuid4().hex)

    def tearDown(self):
        with self.db.transaction() as db:
            for table in ('provider_models','provider_credentials'):
                # Table identifiers are a fixed internal tuple, never caller input.
                db.execute('DELETE FROM skyra_code.'+table+' WHERE provider_id=%s',(self.provider['provider_id'],))
            db.execute('DELETE FROM skyra_code.model_providers WHERE provider_id=%s AND owner_actor=%s',(self.provider['provider_id'],self.actor))

    def test_refresh_is_atomic_owner_scoped_and_preserves_model_ids(self):
        get=lambda u,h:{'data':[{'id':'openai/gpt-oss-20b','context_window':131072}]}
        self.assertEqual(1,self.models.refresh(self.actor,self.provider,get))
        before=self.models.list(self.actor)
        self.models.refresh(self.actor,self.provider,get)
        self.assertEqual(before[0]['model_id'],self.models.list(self.actor)[0]['model_id'])
        self.assertEqual([],self.models.list('other-'+self.actor))
        def fail(u,h):raise DiscoveryFailed('Simulated unavailable provider')
        with self.assertRaises(DiscoveryFailed):self.models.refresh(self.actor,self.provider,fail)
        self.assertEqual(1,len(self.models.list(self.actor)))
        self.models.refresh(self.actor,self.provider,lambda u,h:{'data':[]})
        self.assertEqual([],self.models.list(self.actor))

    def test_older_refresh_cannot_replace_newer_empty_catalogue(self):
        def delayed(u,h):
            self.models.refresh(self.actor,self.provider,lambda u,h:{'data':[]})
            return {'data':[{'id':'openai/gpt-oss-20b'}]}
        with self.assertRaises(DiscoveryFailed):self.models.refresh(self.actor,self.provider,delayed)
        self.assertEqual([],self.models.list(self.actor))

    def test_changed_endpoint_cannot_receive_key(self):
        bad={**self.provider,'base_url':'https://untrusted.example'}
        with self.assertRaises(DiscoveryFailed):self.models.refresh(self.actor,bad,lambda u,h:self.fail('Must not send key'))


if __name__=='__main__':unittest.main()

"""Real PostgreSQL + DPAPI verification with generated disposable test credentials."""
import os
from pathlib import Path
import sys
import unittest
import hashlib
import json
import tempfile
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'services/coding/src'),str(ROOT.parent/'skyra-jarvis/apps/desktop'),str(ROOT.parent/'skyra-jarvis/services/core/src')]
from bootstrap import protect
from skyra_coding_service.credentials import CredentialVault
from skyra_coding_service.postgres import Database,private_dsn
from skyra_coding_service.provider_catalog import ProviderCatalogue,CreateProvider


@unittest.skipUnless(os.environ.get('SKYRA_CODE_POSTGRES_TEST')=='1','Explicit PostgreSQL opt-in required')
class CredentialTests(unittest.TestCase):
    def setUp(self):
        self.actor='vault-test-'+uuid4().hex
        self.db=Database(private_dsn(Path(os.environ['LOCALAPPDATA'])/'SkyraTech/CodingAgent/Workbench'))
        self.vault=CredentialVault(self.db,protect)
        self.provider=ProviderCatalogue(self.db).mutate(self.actor,CreateProvider(provider_code='groq',display_name='Test',
            adapter_key='openai_chat_completions',base_url='https://api.groq.com/openai/v1',request_id=str(uuid4())))['provider']['provider_id']

    def tearDown(self):
        with self.db.transaction() as db:
            db.execute('DELETE FROM skyra_code.provider_credentials WHERE provider_id=%s',(self.provider,))
            db.execute('DELETE FROM skyra_code.model_providers WHERE provider_id=%s AND owner_actor=%s',(self.provider,self.actor))

    def test_ciphertext_roundtrip_idempotence_rotation_and_projection(self):
        secret='test-only-'+uuid4().hex;slot='GROQ_API_KEY_1'
        self.vault.store(self.actor,self.provider,slot,secret)
        self.vault.store(self.actor,self.provider,slot,secret)
        self.assertEqual(secret,self.vault.read(self.actor,self.provider,slot))
        with self.db.transaction() as db:
            row=db.execute('SELECT * FROM skyra_code.provider_credentials WHERE provider_id=%s',(self.provider,)).fetchone()
        self.assertNotIn(secret,row['key_ciphertext']);self.assertEqual(0,row['revision'])
        projection=self.vault.statuses(self.actor)
        for field in ('key_ciphertext','key_sha256',secret):self.assertNotIn(field,str(projection))
        rotated='replacement-'+uuid4().hex
        self.vault.store(self.actor,self.provider,slot,rotated)
        self.assertEqual(rotated,self.vault.read(self.actor,self.provider,slot))
        self.assertEqual([],self.vault.statuses('other-'+self.actor))
        with self.assertRaises(ValueError):self.vault.read('other-'+self.actor,self.provider,slot)
        with self.assertRaises(ValueError):self.vault.store('other-'+self.actor,self.provider,slot,secret)

    def test_bound_envelope_and_disabled_credentials_cannot_be_opened(self):
        secret='test-'+uuid4().hex
        self.vault.store(self.actor,self.provider,'GROQ_API_KEY_1',secret)
        copied=protect(json.dumps(dict(owner='another-owner',provider_id=self.provider,key_slot='GROQ_API_KEY_1',key=secret)))
        with self.db.transaction() as db:
            db.execute('UPDATE skyra_code.provider_credentials SET key_ciphertext=%s WHERE provider_id=%s',(copied,self.provider))
        with self.assertRaisesRegex(ValueError,'Protected credential'):self.vault.read(self.actor,self.provider,'GROQ_API_KEY_1')
        with self.db.transaction() as db:
            db.execute('UPDATE skyra_code.provider_credentials SET is_enabled=false WHERE provider_id=%s',(self.provider,))
        with self.assertRaises(ValueError):self.vault.read(self.actor,self.provider,'GROQ_API_KEY_1')
        with self.db.transaction() as db:
            db.execute("UPDATE skyra_code.provider_credentials SET is_enabled=true,key_ciphertext='invalid' WHERE provider_id=%s",(self.provider,))
        with self.assertRaisesRegex(ValueError,'Protected credential'):self.vault.read(self.actor,self.provider,'GROQ_API_KEY_1')

    def test_authenticated_status_never_returns_key_or_ciphertext(self):
        from fastapi.testclient import TestClient
        from jarvis_core.api import create_app,Credential
        from skyra_coding_service.provider_catalog_api import install_provider_catalog
        from skyra_coding_service.model_catalog import ModelCatalogue
        secret='test-'+uuid4().hex;self.vault.store(self.actor,self.provider,'GROQ_API_KEY_1',secret)
        with tempfile.TemporaryDirectory() as tmp:
            creds=[Credential(hashlib.sha256(token.ljust(40,'_').encode()).hexdigest(),self.actor,role,
                              frozenset() if role=='controller' else frozenset({'p'})) for token,role in [('owner','controller'),('agent','coding_agent')]]
            app=create_app(Path(tmp)/'core.sqlite3',creds);install_provider_catalog(app,ProviderCatalogue(self.db),self.vault,ModelCatalogue(self.db,self.vault))
            with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',52000)) as client:
                response=client.get('/v1/provider-credentials',headers={'Authorization':'Bearer '+'owner'.ljust(40,'_')})
                self.assertEqual(200,response.status_code)
                for forbidden in (secret,'key_ciphertext','key_sha256'):self.assertNotIn(forbidden,response.text)
                self.assertEqual(403,client.get('/v1/provider-credentials',headers={'Authorization':'Bearer '+'agent'.ljust(40,'_')}).status_code)
                response=client.get('/v1/provider-models',headers={'Authorization':'Bearer '+'owner'.ljust(40,'_')})
                self.assertEqual(200,response.status_code);self.assertEqual([],response.json()['models'])
                self.assertEqual(403,client.get('/v1/provider-models',headers={'Authorization':'Bearer '+'agent'.ljust(40,'_')}).status_code)


if __name__=='__main__':unittest.main()

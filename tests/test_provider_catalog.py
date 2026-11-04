"""First PostgreSQL vertical slice: validation, auth, actual SQL and safe replay."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'services/coding/src'), str(ROOT.parent / 'skyra-jarvis/services/core/src'),
               str(ROOT.parent / 'skyra-jarvis/apps/desktop')]
from pydantic import ValidationError
from fastapi.testclient import TestClient
from jarvis_core.api import create_app, Credential
from skyra_coding_service.postgres import Database, private_dsn, CatalogueConflict, DatabaseUnavailable
from skyra_coding_service.provider_catalog import CreateProvider, UpdateProvider, ProviderCatalogue
from skyra_coding_service.provider_catalog_api import install_provider_catalog


def payload(**changes):
    return dict(provider_code='gemini', display_name='Google Gemini', adapter_key='gemini_generate_content',
                base_url='https://generativelanguage.googleapis.com/v1beta', is_enabled=False,
                request_id=str(uuid4()), **changes)


class ValidationTests(unittest.TestCase):
    def test_secret_endpoints_and_unknown_fields_rejected(self):
        for url in ['https://user:pass@example.com', 'https://example.com?key=secret',
                    'https://example.com#secret', 'http://example.com', 'https://example.com\\@evil.test',
                    'https://example.com:0', 'https://example.com?', 'https://example.com/#']:
            body=payload();body['base_url']=url
            with self.subTest(url=url), self.assertRaises(ValidationError): CreateProvider(**body)
        for changes in [{'api_key':'secret'}, {'owner_actor':'another'}, {'adapter_key':'arbitrary'},
                        {'provider_code':'Bad Code'}, {'is_enabled':'true'}, {'request_id':'not-a-uuid'}]:
            body=payload();body.update(changes)
            with self.subTest(changes=list(changes)), self.assertRaises(ValidationError): CreateProvider(**body)

    def test_local_future_endpoints_and_input_bounds(self):
        for url in ['http://127.0.0.1:11434/v1','http://[::1]:11434/v1','https://api.example.com/v1/']:
            body=payload();body['base_url']=url
            self.assertEqual(url.rstrip('/'),CreateProvider(**body).base_url)
        body=payload();body['display_name']=' '
        with self.assertRaises(ValidationError):CreateProvider(**body)

    def test_routes_require_canonical_auth_and_controller(self):
        with tempfile.TemporaryDirectory() as tmp:
            creds=[Credential(hashlib.sha256(token.ljust(40,'_').encode()).hexdigest(),'owner',role,
                              frozenset() if role=='controller' else frozenset({'p'}))
                   for token,role in [('owner','controller'),('agent','coding_agent')]]
            class Fake:
                def list(self,actor):return []
            app=create_app(Path(tmp)/'core.sqlite3',creds)
            install_provider_catalog(app,Fake())
            with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',52000)) as client:
                path='/v1/model-providers'
                self.assertEqual(401,client.get(path).status_code)
                self.assertEqual(403,client.get(path,headers={'Authorization':'Bearer '+ 'agent'.ljust(40,'_')}).status_code)
                headers={'Authorization':'Bearer '+'owner'.ljust(40,'_')}
                self.assertEqual([],client.get(path,headers=headers).json()['providers'])
                response=client.post(path+'/create',headers=headers,json={**payload(),'api_key':'do-not-echo'})
                self.assertEqual(422,response.status_code)
                self.assertNotIn('do-not-echo',response.text)


@unittest.skipUnless(os.environ.get('SKYRA_CODE_POSTGRES_TEST')=='1','Explicit local PostgreSQL test opt-in required')
class PostgreSQLTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path(os.environ['LOCALAPPDATA'])/'SkyraTech/CodingAgent/Workbench'
        cls.db=Database(private_dsn(root))
        cls.repo=ProviderCatalogue(cls.db)

    def setUp(self):self.actor='catalogue-test-'+uuid4().hex

    def tearDown(self):
        with self.db.transaction() as db:
            db.execute('DELETE FROM skyra_code.model_providers WHERE owner_actor=%s',(self.actor,))

    def test_migration_repeatable_and_table_contract(self):
        self.assertEqual(6,self.db.migrate());self.assertEqual(6,self.db.migrate())
        with self.db.transaction() as db:
            tables=[r['tablename'] for r in db.execute("SELECT tablename FROM pg_tables WHERE schemaname='skyra_code' ORDER BY tablename")]
            self.assertEqual(['coding_model_bindings','model_probe_observations','model_providers','provider_credentials','provider_models','schema_migrations'],tables)

    def test_create_update_replay_owner_and_revision(self):
        body=CreateProvider(**payload())
        created=self.repo.mutate(self.actor,body)
        provider=created['provider'];identity=provider['provider_id']
        self.assertEqual(0,provider['revision']);self.assertFalse(created['replayed'])
        self.assertTrue(self.repo.mutate(self.actor,body)['replayed'])
        self.assertEqual([],self.repo.list('other-'+self.actor))
        update=UpdateProvider(**{**body.model_dump(),'request_id':str(uuid4()),'expected_revision':0,'is_enabled':True})
        result=self.repo.mutate(self.actor,update,identity)
        self.assertEqual(1,result['provider']['revision'])
        self.assertTrue(self.repo.mutate(self.actor,update,identity)['replayed'])
        self.assertTrue(self.repo.mutate(self.actor,body)['replayed'])
        changed=body.model_copy(update={'display_name':'Changed'})
        with self.assertRaises(CatalogueConflict):self.repo.mutate(self.actor,changed)
        stale=update.model_copy(update={'request_id':str(uuid4())})
        with self.assertRaises(CatalogueConflict):self.repo.mutate(self.actor,stale,identity)
        with self.assertRaises(CatalogueConflict):self.repo.mutate('other-'+self.actor,stale,identity)
        self.assertNotIn('owner_actor',str(result));self.assertNotIn('sha256',str(result))

    def test_concurrent_creation_and_updates(self):
        body=CreateProvider(**payload())
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(lambda _:self.repo.mutate(self.actor,body),range(4)))
        self.assertEqual(1,len({r['provider']['provider_id'] for r in results}))
        self.assertEqual(1,len(self.repo.list(self.actor)))
        identity=results[0]['provider']['provider_id']
        def update(_):
            data=UpdateProvider(**{**body.model_dump(),'request_id':str(uuid4()),'expected_revision':0})
            try:return self.repo.mutate(self.actor,data,identity)
            except CatalogueConflict:return None
        with ThreadPoolExecutor(max_workers=4) as pool: results=list(pool.map(update,range(4)))
        self.assertEqual(1,sum(result is not None for result in results))

    def test_duplicate_code_rolls_back(self):
        self.repo.mutate(self.actor,CreateProvider(**payload()))
        with self.assertRaises(CatalogueConflict):self.repo.mutate(self.actor,CreateProvider(**payload()))
        self.assertEqual(1,len(self.repo.list(self.actor)))

    def test_checksum_drift_rolls_back_and_recovery_verifies(self):
        with patch('skyra_coding_service.postgres.hashlib.sha256') as digest:
            digest.return_value.hexdigest.return_value='0'*64
            with self.assertRaises(DatabaseUnavailable):self.db.migrate()
        self.assertEqual(6,self.db.migrate())

    def test_actual_authenticated_api_create_update_and_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            creds=[Credential(hashlib.sha256(token.ljust(40,'_').encode()).hexdigest(),actor,'controller',frozenset())
                   for token,actor in [('owner',self.actor),('other','other-'+self.actor)]]
            app=create_app(Path(tmp)/'core.sqlite3',creds);install_provider_catalog(app,self.repo)
            with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',52000)) as client:
                headers={'Authorization':'Bearer '+'owner'.ljust(40,'_')}
                body=payload();path='/v1/model-providers'
                response=client.post(path+'/create',headers=headers,json=body)
                self.assertEqual(200,response.status_code,response.text)
                identity=response.json()['provider']['provider_id']
                self.assertTrue(client.post(path+'/create',headers=headers,json=body).json()['replayed'])
                result=client.get(path,headers=headers).json();self.assertEqual(1,len(result['providers']))
                other={'Authorization':'Bearer '+'other'.ljust(40,'_')}
                self.assertEqual([],client.get(path,headers=other).json()['providers'])
                update={**body,'request_id':str(uuid4()),'expected_revision':0,'is_enabled':True}
                self.assertEqual(409,client.post(path+'/'+identity+'/update',headers=other,json=update).status_code)
                self.assertEqual(1,client.post(path+'/'+identity+'/update',headers=headers,json=update).json()['provider']['revision'])
                update['request_id']=str(uuid4())
                self.assertEqual(409,client.post(path+'/'+identity+'/update',headers=headers,json=update).status_code)

    def test_unavailable_database_returns_sanitized_503(self):
        class Unavailable:
            def list(self,actor):raise DatabaseUnavailable('private connection details')
        with tempfile.TemporaryDirectory() as tmp:
            token='owner'.ljust(40,'_');credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.actor,'controller',frozenset())
            app=create_app(Path(tmp)/'core.sqlite3',[credential]);install_provider_catalog(app,Unavailable())
            with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',52000)) as client:
                response=client.get('/v1/model-providers',headers={'Authorization':'Bearer '+token})
                self.assertEqual(503,response.status_code)
                self.assertNotIn('private connection details',response.text)


if __name__=='__main__':unittest.main()

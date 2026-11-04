"""Probe import and owner-scoped evidence tests; never performs inference."""
from datetime import datetime,timezone,timedelta
import hashlib
import json
import os
from pathlib import Path
import sys
import unittest
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'services/coding/src'),str(ROOT.parent/'skyra-jarvis/apps/desktop')]
from skyra_coding_service.postgres import Database,private_dsn,CatalogueConflict
from skyra_coding_service.provider_catalog import ProviderCatalogue,CreateProvider
from skyra_coding_service.model_catalog import ModelCatalogue
from skyra_coding_service.model_probes import ProbeStore,validate_report


def fixtures():
    entries=[{'provider':p,'model':m} for p,m in [('gemini','gemini-3.8-flash'),('gemini','gemini-3.5-flash-lite'),('groq','openai/gpt-oss-20b'),('groq','openai/gpt-oss-120b')]]
    plan={'maximum_calls':4,'max_output_tokens':1024,'models':entries,'context':'Return the JSON object {"status":"ok"}.',
          'system':'Return only JSON matching the supplied schema. Do not add explanation or markdown.',
          'schema':{'type':'object','properties':{'status':{'type':'string','const':'ok'}},'required':['status'],'additionalProperties':False},
          'automatic_retry':False,'automatic_key_rotation':False,'project_files_sent':False,'screenshots_sent':False}
    raw=json.dumps(plan,sort_keys=True).encode();start=datetime(2026,10,26,12,0,tzinfo=timezone.utc)
    rows=[]
    for index,item in enumerate(entries):
        duration=[90000.0,7000.0,2000.0,1000.0][index]
        rows.append(dict(index=index,**item,state='request_failed' if index==0 else 'valid_json_response',
            reserved_at=start.isoformat(),finished_at=(start+timedelta(milliseconds=duration)).isoformat(),
            elapsed_client_ms=duration,provider_request_attempted=True,**({'error_code':'provider_http_504'} if index==0 else {})))
    return raw,{'plan_sha256':hashlib.sha256(raw).hexdigest(),'observations':rows}


class ProbeValidationTests(unittest.TestCase):
    def test_storage_accepts_smaller_declared_batch_without_authorizing_calls(self):
        raw,report=fixtures();plan=json.loads(raw);plan['models']=plan['models'][:2];plan['maximum_calls']=2
        raw=json.dumps(plan,sort_keys=True).encode();report['plan_sha256']=hashlib.sha256(raw).hexdigest();report['observations']=report['observations'][:2]
        self.assertEqual(2,len(validate_report(raw,report)[1]))

    def test_rejects_incomplete_foreign_and_nonfinite_observations(self):
        raw,report=fixtures();self.assertEqual(4,len(validate_report(raw,report)[1]))
        for change in ('missing','wrong_model','nan','secret_usage','naive_date','unattempted_success'):
            copy=json.loads(json.dumps(report));row=copy['observations'][1]
            if change=='missing':copy['observations'].pop()
            if change=='wrong_model':row['model']='another-model'
            if change=='nan':row['elapsed_client_ms']=float('nan')
            if change=='secret_usage':row['usage']={'api_key':'never-store'}
            if change=='naive_date':row['finished_at']='2026-10-26T12:00:07'
            if change=='unattempted_success':row['provider_request_attempted']=False
            with self.subTest(change=change),self.assertRaises(ValueError):validate_report(raw,copy)


@unittest.skipUnless(os.environ.get('SKYRA_CODE_POSTGRES_TEST')=='1','Explicit PostgreSQL opt-in required')
class ProbeDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.actor='probe-test-'+uuid4().hex
        self.db=Database(private_dsn(Path(os.environ['LOCALAPPDATA'])/'SkyraTech/CodingAgent/Workbench'))
        self.store=ProbeStore(self.db);self.providers=[];self.raw,self.report=fixtures()
        for code in ('gemini','groq'):
            p=ProviderCatalogue(self.db).mutate(self.actor,CreateProvider(provider_code=code,display_name=code,
                adapter_key='gemini_generate_content' if code=='gemini' else 'openai_chat_completions',
                base_url='https://generativelanguage.googleapis.com/v1beta' if code=='gemini' else 'https://api.groq.com/openai/v1',
                is_enabled=True,request_id=str(uuid4())))['provider']
            self.providers.append(p['provider_id'])
            with self.db.transaction() as db:
                for model in json.loads(self.raw)['models']:
                    if model['provider']!=code:continue
                    db.execute('''INSERT INTO skyra_code.provider_models(provider_id,model_code,display_name,
                        input_token_limit,output_token_limit,is_available,discovered_at,metadata_source,documentation_url)
                        VALUES (%s,%s,%s,131072,65536,true,now(),'test_fixture',%s)''',
                        (p['provider_id'],model['model'],model['model'],'https://ai.google.dev/api/models' if code=='gemini' else 'https://console.groq.com/docs/models'))

    def tearDown(self):
        with self.db.transaction() as db:
            db.execute('DELETE FROM skyra_code.model_probe_observations WHERE owner_actor=%s',(self.actor,))
            for provider in self.providers:
                db.execute('DELETE FROM skyra_code.provider_models WHERE provider_id=%s',(provider,))
                db.execute('DELETE FROM skyra_code.model_providers WHERE provider_id=%s',(provider,))

    def test_atomic_replay_and_safe_model_projection(self):
        self.assertEqual(4,self.store.import_report(self.actor,self.raw,self.report))
        self.assertEqual(4,self.store.import_report(self.actor,self.raw,self.report))
        with self.db.transaction() as db:
            self.assertEqual(4,db.execute('SELECT count(*) AS n FROM skyra_code.model_probe_observations WHERE owner_actor=%s',(self.actor,)).fetchone()['n'])
        rows=ModelCatalogue(self.db,None).list(self.actor)
        self.assertEqual(4,len(rows));self.assertTrue(all(r['probe_summary'] for r in rows))
        self.assertEqual([],ModelCatalogue(self.db,None).list('foreign-'+self.actor))
        for row in rows:
            self.assertNotIn('token_usage',row['probe_summary']);self.assertNotIn('key_slot',row['probe_summary'])
        copy=json.loads(json.dumps(self.report));copy['observations'][1]['elapsed_client_ms']=7001
        with self.assertRaises(CatalogueConflict):self.store.import_report(self.actor,self.raw,copy)

    def test_foreign_owner_import_fails_without_partial_records(self):
        with self.assertRaises(CatalogueConflict):self.store.import_report('foreign-'+self.actor,self.raw,self.report)
        with self.db.transaction() as db:
            self.assertEqual(0,db.execute('SELECT count(*) AS n FROM skyra_code.model_probe_observations WHERE owner_actor=%s',('foreign-'+self.actor,)).fetchone()['n'])


if __name__=='__main__':unittest.main()

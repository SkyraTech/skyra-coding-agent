import hashlib
import unittest
import test_delivery_recovery as f
from fastapi.testclient import TestClient
from jarvis_core.api import create_app,Credential
from skyra_coding_service.proposal_api import install_proposal_routes


class DeliveryRecoveryApiTests(unittest.TestCase):
    setUp=f.DeliveryRecoveryTests.setUp
    setUpBase=f.DeliveryRecoveryTests.setUpBase
    tearDown=f.DeliveryRecoveryTests.tearDown
    review=f.DeliveryRecoveryTests.review
    confirm=f.DeliveryRecoveryTests.confirm
    finish=f.DeliveryRecoveryTests.finish
    completed=f.DeliveryRecoveryTests.completed
    queue=f.DeliveryRecoveryTests.queue
    tick=f.DeliveryRecoveryTests.tick
    attempt=f.DeliveryRecoveryTests.attempt

    def test_controller_only_hashed_observation_records_no_source_effect_or_task_rewrite(self):
        _,_,receipt=self.attempt();content=(self.folder/'app.py').read_bytes()
        credentials=[Credential(hashlib.sha256(token.ljust(40,'_').encode()).hexdigest(),actor,role,frozenset([self.project]) if role in {'worker','coding_agent'} else frozenset()) for token,actor,role in [('owner','owner','controller'),('other','other','controller'),('worker','owner','worker'),('agent','owner','coding_agent')]]
        app=create_app(self.root/'core.sqlite3',credentials,self.worker,unattended_enabled=True);install_proposal_routes(app,self.root/'core.sqlite3',self.worker,credentials)
        base=f'/v1/conversations/{self.session}/changes/{self.proposal}/delivery/recovery'
        with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
            def call(method,path=base,body=None,token='owner'):return client.request(method,path,json=body,headers={'Authorization':'Bearer '+token.ljust(40,'_')})
            self.assertEqual(401,client.get(base).status_code)
            for token in ['other','worker','agent']:self.assertEqual(403,call('GET',token=token).status_code)
            preview=call('GET');self.assertEqual(200,preview.status_code,preview.text);self.assertTrue(preview.json()['available'])
            self.assertNotIn(str(self.folder),preview.text)
            body={'request_id':'e'*32,'expected_sha256':preview.json()['sha256'],'acknowledge_observation':True}
            self.assertEqual(422,call('POST',base+'/confirm',{**body,'classification':'tested_version'}).status_code)
            self.assertEqual(403,call('POST',base+'/confirm',{**body,'acknowledge_observation':False}).status_code)
            self.assertEqual(409,call('POST',base+'/confirm',{**body,'expected_sha256':'f'*64}).status_code)
            done=call('POST',base+'/confirm',body);self.assertEqual(201,done.status_code,done.text)
            self.assertEqual('interrupted',done.json()['state']);self.assertEqual('delivered',done.json()['outcome'])
            self.assertEqual(done.json(),call('POST',base+'/confirm',body).json())
            self.assertEqual(done.json(),call('GET',base+'/requests/'+'e'*32).json()['receipt'])
            self.assertEqual(content,(self.folder/'app.py').read_bytes())
            self.assertEqual('interrupted',self.core.task('owner',receipt['task_id'])['state'])

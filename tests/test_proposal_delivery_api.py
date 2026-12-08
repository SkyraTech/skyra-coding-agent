import hashlib
import unittest
import test_proposal_delivery as f
from fastapi.testclient import TestClient
from jarvis_core.api import create_app,Credential
from skyra_coding_service.proposal_api import install_proposal_routes


class ProposalDeliveryApiTests(unittest.TestCase):
    setUp=f.ProposalDeliveryTests.setUp
    setUpBase=f.ProposalDeliveryTests.setUpBase
    tearDown=f.ProposalDeliveryTests.tearDown
    review=f.ProposalDeliveryTests.review
    confirm=f.ProposalDeliveryTests.confirm
    finish=f.ProposalDeliveryTests.finish
    completed=f.ProposalDeliveryTests.completed

    def test_delivery_is_controller_only_strict_and_runs_via_existing_worker_tick(self):
        self.completed()
        credentials=[Credential(hashlib.sha256(token.ljust(40,'_').encode()).hexdigest(),actor,role,
            frozenset([self.project]) if role in {'worker','coding_agent'} else frozenset())
            for token,actor,role in [('owner','owner','controller'),('other','other','controller'),('agent','owner','coding_agent'),('worker','owner','worker')]]
        app=create_app(self.root/'core.sqlite3',credentials,self.worker,unattended_enabled=True)
        install_proposal_routes(app,self.root/'core.sqlite3',self.worker,credentials)
        base=f'/v1/conversations/{self.session}/changes/{self.proposal}'
        with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
            def call(method,path,body=None,token='owner'):return client.request(method,path,json=body,headers={'Authorization':'Bearer '+token.ljust(40,'_')})
            self.assertEqual(401,client.get(base+'/delivery').status_code)
            for token in ['other','agent','worker']:self.assertEqual(403,call('GET',base+'/delivery',token=token).status_code)
            response=call('GET',base+'/delivery');self.assertEqual(200,response.status_code,response.text)
            self.assertNotIn(str(self.folder),response.text)
            body={'request_id':'d'*32,'expected_sha256':response.json()['sha256'],'allow_source_write':True}
            self.assertEqual(422,call('POST',base+'/delivery/confirm',{**body,'directory':str(self.folder)}).status_code)
            self.assertEqual(403,call('POST',base+'/delivery/confirm',{**body,'allow_source_write':False}).status_code)
            accepted=call('POST',base+'/delivery/confirm',body);self.assertEqual(201,accepted.status_code,accepted.text)
            self.assertEqual(self.original,(self.folder/'app.py').read_bytes())
            self.assertEqual(422,call('POST',base+'/delivery/cancel',{'command':'anything'}).status_code)
            done=call('POST','/v1/runner/tick',{'project':self.project},'worker');self.assertEqual(200,done.status_code,done.text)
            self.assertEqual('succeeded',done.json()['delivery']['state'])
            status=call('GET',base+'/delivery/requests/'+'d'*32)
            self.assertEqual('delivered',status.json()['receipt']['outcome'])
            self.assertEqual('delivered',call('GET',base).json()['receipt']['source_delivery'])
            self.assertEqual(status.json()['receipt'],call('POST',base+'/delivery/confirm',body).json())

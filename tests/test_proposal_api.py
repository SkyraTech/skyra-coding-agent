"""Authenticated proposal routes accept no client-supplied execution authority."""
import hashlib
import unittest
import test_proposal_review as fixture
from fastapi.testclient import TestClient
from jarvis_core.api import create_app,Credential
from skyra_coding_service.proposal_api import install_proposal_routes


class ProposalApiTests(unittest.TestCase):
    setUpBase=fixture.ProposalReviewTests.setUpBase
    setUp=fixture.ProposalReviewTests.setUp
    tearDown=fixture.ProposalReviewTests.tearDown

    def test_controller_scope_strict_bodies_and_queue_admission_without_execution(self):
        credentials=[Credential(hashlib.sha256(token.ljust(40,'_').encode()).hexdigest(),actor,role,
            frozenset([self.project]) if role in {'worker','coding_agent'} else frozenset())
            for token,actor,role in [('owner','owner','controller'),('other','other','controller'),('agent','owner','coding_agent'),('worker','owner','worker')]]
        app=create_app(self.root/'core.sqlite3',credentials,self.worker,unattended_enabled=True)
        install_proposal_routes(app,self.root/'core.sqlite3',self.worker,credentials)
        route=f'/v1/conversations/{self.session}/changes/{self.proposal}'
        with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
            def request(method,path=route,body=None,token='owner'):
                return client.request(method,path,json=body,headers={'Authorization':'Bearer '+token.ljust(40,'_')})
            self.assertEqual(401,client.get(route).status_code)
            for token in ['other','agent','worker']:self.assertEqual(403,request('GET',token=token).status_code)
            review=request('GET');self.assertEqual(200,review.status_code,review.text)
            body={'request_id':'b'*32,'expected_sha256':review.json()['sha256'],'allow_native_execution':True}
            self.assertEqual(422,request('POST',route+'/confirm',{**body,'directory':str(self.folder)}).status_code)
            self.assertEqual(403,request('POST',route+'/confirm',{**body,'allow_native_execution':False}).status_code)
            queued=request('POST',route+'/confirm',body);self.assertEqual(201,queued.status_code,queued.text)
            self.assertEqual('queued',queued.json()['state']);self.assertEqual([],queued.json()['checks'])
            self.assertEqual(queued.json(),request('POST',route+'/confirm',body).json())
            self.assertEqual(queued.json(),request('GET',route+'/requests/'+'b'*32).json()['receipt'])
            self.assertEqual(403,request('POST','/v1/runner/tick',{'project':self.project}).status_code)
            self.assertEqual(422,request('POST',route+'/control',{'action':'execute','run_id':'f'*32}).status_code)
            self.assertEqual(self.original,(self.folder/'app.py').read_bytes())
            self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM tasks').fetchone()[0])


if __name__=='__main__':unittest.main()

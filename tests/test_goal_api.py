"""Goal routes preserve ownership, strict bodies and read-only status requests."""
import hashlib
import unittest
import test_goal_runs as fixture
from fastapi.testclient import TestClient
from jarvis_core.api import create_app,Credential
from skyra_coding_service.goal_api import install_goal_routes


class GoalApiTests(unittest.TestCase):
    setUp=fixture.GoalRunTests.setUp
    tearDown=fixture.GoalRunTests.tearDown
    turn=fixture.GoalRunTests.turn
    setup_steps=fixture.GoalRunTests.setup_steps
    result_records=fixture.GoalRunTests.result_records
    saved_plan=fixture.GoalRunTests.saved_plan

    def test_owner_only_strict_requests_and_readonly_polling(self):
        credentials=[Credential(hashlib.sha256(token.ljust(40,'_').encode()).hexdigest(),actor,role,frozenset([self.project]) if role=='coding_agent' else frozenset())
            for token,actor,role in [('owner','owner','controller'),('other','other','controller'),('agent','owner','coding_agent')]]
        app=create_app(self.root/'core.sqlite3',credentials,None)
        install_goal_routes(app,self.root/'core.sqlite3',self.runtime,self.dispatch)
        path=f'/v1/conversations/{self.session}/goals/{self.goal}'
        with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
            def request(method,url=path+'/review',body=None,token='owner'):
                return client.request(method,url,json=body,headers={'Authorization':'Bearer '+token.ljust(40,'_')})
            self.assertEqual(401,client.get(path).status_code)
            for token in ['other','agent']:
                self.assertEqual(403,request('POST',body={'provider':'catalogue_test'},token=token).status_code)
            review=request('POST',body={'provider':'catalogue_test'})
            self.assertEqual(200,review.status_code,review.text)
            body={'provider':'catalogue_test','expected_sha256':review.json()['sha256'],'request_id':'b'*32,'allow_model_calls':True}
            self.assertEqual(422,request('POST',path+'/confirm',{**body,'command':'arbitrary'}).status_code)
            self.assertEqual(403,request('POST',path+'/confirm',{**body,'allow_model_calls':False}).status_code)
            accepted=request('POST',path+'/confirm',body)
            self.assertEqual(201,accepted.status_code,accepted.text)
            run=accepted.json()['run_id'];status=f'/v1/conversations/{self.session}/goal-runs/{run}'
            for _ in range(3):self.assertEqual(1,request('GET',status).json()['rounds_reserved'])
            self.assertEqual([],self.provider.calls)
            self.assertEqual('accepted',request('GET',path+'/requests/'+'b'*32).json()['state'])
            stopped=request('POST',status+'/control',{'action':'stop','request_id':'c'*32})
            self.assertEqual(200,stopped.status_code,stopped.text);self.assertEqual('stopped',stopped.json()['state'])
            self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM tasks').fetchone()[0])

if __name__=='__main__':unittest.main()

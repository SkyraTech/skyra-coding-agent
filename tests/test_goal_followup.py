"""Real failed snapshot -> owner-reviewed investigation -> corrected private revision."""
import unittest
from unittest.mock import patch
import test_goal_verification as fixture
from test_investigation import action
from skyra_coding_service.goal_followup import GoalFollowup
from jarvis_core import Conflict,Denied


class FollowupTests(unittest.TestCase):
    initial_answer=43
    setUpBase=fixture.GoalVerificationTests.setUpBase
    tearDown=fixture.GoalVerificationTests.tearDown
    turn=fixture.GoalVerificationTests.turn
    setup_steps=fixture.GoalVerificationTests.setup_steps
    result_records=fixture.GoalVerificationTests.result_records
    saved_plan=fixture.GoalVerificationTests.saved_plan
    start=fixture.GoalVerificationTests.start
    status=fixture.GoalVerificationTests.status
    approve=fixture.GoalVerificationTests.approve
    finish=fixture.GoalVerificationTests.finish

    def setUp(self):
        fixture.GoalVerificationTests.setUp(self);self.finish()
        self.followup=GoalFollowup(self.manager);self.run=self.goal_status['run_id']
        self.assertEqual('failed',self.status()['verification'][0]['state'])
    def preview(self):return self.followup.review(self.core,self.caller,self.session,self.run)
    def admit(self,review=None):return self.followup.confirm(self.core,self.caller,self.session,self.run,(review or self.preview())['sha256'],'a'*32,True)

    def test_failed_proposal_is_corrected_and_verified_without_resetting_failed_snapshot(self):
        old=self.proposal;failed_snapshot=(self.workspace.root/'app.py').read_bytes()
        def read(context):
            evidence=context['goal_run']['failure_followup']['evidence']
            self.assertEqual('return 43',evidence['failed_replacement']);self.assertEqual('unverified',evidence['acceptance_state'])
            return action('read',path='app.py')
        def change(context):return {**action('change',path='app.py'),'change':{'expected_sha256':context['investigation']['tool_results'][-1]['result']['sha256'],'before':'return 41','after':'return 42'}}
        self.provider.steps=iter([read,change,action('answer',reply='A corrected proposal for review.')])
        review=self.preview();self.assertEqual(8,review['plan']['maximum_model_calls'])
        result=self.admit(review);self.assertEqual(2,result['rounds_reserved'])
        self.assertEqual(result,self.admit(review));self.assertEqual(3,len(self.provider.calls))
        self.assertEqual('completed',self.dispatch.finish(result['turn_id'])['state']);self.manager.completed('owner',result['turn_id'])
        result=self.status();self.assertEqual(6,result['model_calls_reserved']);new=result['proposal_ids'][0];self.assertNotEqual(old,new)
        preview=self.review.review(self.core,self.caller,self.session,new)
        self.assertEqual('private_revision',preview['plan']['snapshot_kind'])
        self.review.confirm(self.core,self.caller,self.session,new,preview['sha256'],'e'*32,True)
        for _ in range(4):self.now+=6;self.review.assignments.tick(self.core,'owner',self.project)
        self.assertEqual('passed',self.status()['verification'][0]['state'])
        self.assertEqual('failed',self.review.observe(self.core,'owner',self.session,old)['state'])
        self.assertEqual(failed_snapshot,(self.workspace.root/'app.py').read_bytes());self.assertEqual(self.original,(self.folder/'app.py').read_bytes())
        self.assertEqual('unverified',self.status()['acceptance_state'])

    def test_withdrawn_stale_and_unconsented_intents_cannot_dispatch(self):
        review=self.preview();self.followup.withdraw(self.core,self.caller,self.session,self.run,'a'*32)
        with self.assertRaises(Conflict):self.admit(review)
        with self.assertRaises(Denied):self.followup.confirm(self.core,self.caller,self.session,self.run,review['sha256'],'b'*32,False)
        with self.assertRaises(Conflict):self.followup.confirm(self.core,self.caller,self.session,self.run,'0'*64,'b'*32,True)
        self.assertEqual(1,self.status()['rounds_reserved']);self.assertEqual(3,len(self.provider.calls))

    def test_changed_source_or_evidence_blocks_admission_and_no_late_call_after_stop(self):
        review=self.preview();(self.folder/'app.py').write_text('def answer():\n    return 44\n')
        with self.assertRaises(Conflict):self.admit(review)
        (self.folder/'app.py').write_bytes(self.original)
        result=self.admit(review);self.manager.control(self.core,self.caller,self.session,self.run,'stop','d'*32)
        self.assertEqual('interrupted',self.dispatch.finish(result['turn_id'])['state']);self.assertEqual(3,len(self.provider.calls))
        self.assertEqual('accepted',self.followup.lookup(self.core,self.caller,self.session,self.run,'a'*32)['state'])
        repeated=self.manager.control(self.core,self.caller,self.session,self.run,'stop','e'*32)
        self.assertEqual('stopped',repeated['state']);self.assertEqual(2,repeated['rounds_reserved'])

    def test_source_change_after_admission_prevents_any_followup_model_call(self):
        result=self.admit();(self.folder/'app.py').write_text('def answer():\n    return 44\n')
        self.assertEqual('failed',self.dispatch.finish(result['turn_id'])['state'])
        self.assertEqual(3,len(self.provider.calls));self.assertEqual(2,self.status()['rounds_reserved'])

    def test_pause_resume_preserves_failure_context_and_cannot_refund_rounds(self):
        result=self.admit();self.manager.control(self.core,self.caller,self.session,self.run,'pause','d'*32)
        resumed=self.manager.control(self.core,self.caller,self.session,self.run,'resume','e'*32)
        self.assertEqual(3,resumed['rounds_reserved']);self.assertNotEqual(result['turn_id'],resumed['turn_id'])
        def read(context):
            self.assertEqual(self.proposal,context['goal_run']['failure_followup']['evidence']['proposal_id'])
            return action('read',path='app.py')
        self.provider.steps=iter([read,action('answer',reply='Failure findings only.')])
        self.assertEqual('completed',self.dispatch.finish(resumed['turn_id'])['state'])
        self.assertEqual(5,len(self.provider.calls));self.assertEqual(self.original,(self.folder/'app.py').read_bytes())

    def test_changed_failure_proof_after_admission_blocks_dispatch(self):
        result=self.admit();callback=self.runtime.verification_observer
        def changed(*args):
            proof=callback(*args);proof['integrity_confirmed']=False;return proof
        with patch.object(self.runtime,'verification_observer',side_effect=changed):
            self.assertEqual('failed',self.dispatch.finish(result['turn_id'])['state'])
        self.assertEqual(3,len(self.provider.calls))

    def test_authenticated_routes_are_strict_and_lookup_does_not_replay(self):
        import hashlib
        from fastapi.testclient import TestClient
        from jarvis_core.api import create_app,Credential
        from skyra_coding_service.goal_api import install_goal_routes
        credentials=[Credential(hashlib.sha256(token.ljust(40,'_').encode()).hexdigest(),actor,role,frozenset([self.project]) if role=='coding_agent' else frozenset()) for token,actor,role in [('owner','owner','controller'),('other','other','controller'),('agent','owner','coding_agent')]]
        app=create_app(self.root/'core.sqlite3',credentials,self.worker);install_goal_routes(app,self.root/'core.sqlite3',self.runtime,self.dispatch)
        base=f'/v1/conversations/{self.session}/goal-runs/{self.run}/followup'
        with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
            def request(method,path=base,body=None,token='owner'):return client.request(method,path,json=body,headers={'Authorization':'Bearer '+token.ljust(40,'_')})
            for token in ['other','agent']:self.assertEqual(403,request('GET',token=token).status_code)
            review=request('GET');self.assertEqual(200,review.status_code,review.text)
            body={'expected_sha256':review.json()['sha256'],'request_id':'a'*32,'allow_model_calls':True}
            self.assertEqual(422,request('POST',base+'/confirm',{**body,'maximum_model_calls':999}).status_code)
            self.assertEqual(403,request('POST',base+'/confirm',{**body,'allow_model_calls':False}).status_code)
            result=request('POST',base+'/confirm',body);self.assertEqual(201,result.status_code,result.text)
            self.assertEqual('accepted',request('GET',base+'/requests/'+'a'*32).json()['state'])
            self.assertEqual(3,len(self.provider.calls));self.assertEqual(2,result.json()['rounds_reserved'])

if __name__=='__main__':unittest.main()

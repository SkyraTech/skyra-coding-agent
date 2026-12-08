"""Owner acceptance closes verified deliveries, without claiming machine goal success."""
import unittest
from types import SimpleNamespace
import test_goal_verification as fixture
from jarvis_core import Conflict,Denied
from skyra_coding_service.goal_outcome import GoalOutcome
from skyra_coding_service.proposal_delivery import ProposalDelivery
from skyra_coding_service.delivery import SourceDelivery


class OutcomeTests(unittest.TestCase):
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
        fixture.GoalVerificationTests.setUp(self)
        self.outcome=GoalOutcome(self.manager);self.run=self.goal_status['run_id']
    def preview(self):return self.outcome.review(self.core,self.caller,self.session,self.run)
    def deliver(self):
        self.finish();delivery=ProposalDelivery(self.review)
        review=delivery.preview(self.core,self.caller,self.session,self.proposal)
        delivery.confirm(self.core,self.caller,self.session,self.proposal,review['sha256'],'d'*32,True)
        self.assertEqual('succeeded',SourceDelivery(None,self.worker).tick(self.core,'owner',self.project)['state'])
    def accept(self,review=None,**changes):
        review=review or self.preview()
        args=dict(expected_sha256=review['sha256'],request_id='a'*32,criterion_ids=[c['id'] for c in review['plan']['criteria']],acknowledge_acceptance=True)
        return self.outcome.confirm(self.core,self.caller,self.session,self.run,**{**args,**changes})

    def test_tests_alone_do_not_allow_acceptance_and_acceptance_never_executes(self):
        with self.assertRaises(Conflict):self.preview()
        self.finish()
        with self.assertRaises(Conflict):self.preview()
        delivery=ProposalDelivery(self.review);review=delivery.preview(self.core,self.caller,self.session,self.proposal)
        delivery.confirm(self.core,self.caller,self.session,self.proposal,review['sha256'],'d'*32,True)
        SourceDelivery(None,self.worker).tick(self.core,'owner',self.project)
        review=self.preview();before=(self.folder/'app.py').read_bytes()
        accepted=self.accept(review)
        self.assertEqual('owner_accepted',accepted['state']);self.assertEqual('owner_accepted',accepted['acceptance_state'])
        self.assertTrue(accepted['outcome']['evidence_current']);self.assertFalse(accepted['source_writes'])
        self.assertEqual(accepted,self.accept(review));self.assertEqual(3,len(self.provider.calls))
        self.manager.advance('owner',self.session,self.run)
        from skyra_coding_service.goal_supervisor import GoalSupervisor
        GoalSupervisor(self.manager,['owner']).tick()
        self.assertEqual(3,len(self.provider.calls));self.assertEqual(before,(self.folder/'app.py').read_bytes())
        with self.assertRaises(Conflict):self.manager.control(self.core,self.caller,self.session,self.run,'resume','e'*32)
        self.assertEqual('owner_accepted',self.manager.control(self.core,self.caller,self.session,self.run,'stop','f'*32)['state'])

    def test_all_criteria_explicit_ack_and_current_review_are_required(self):
        self.deliver();review=self.preview()
        with self.assertRaises(Denied):self.accept(review,acknowledge_acceptance=False)
        for criteria in [[],['1','1'],['2']]:
            with self.assertRaises(Conflict):self.accept(review,criterion_ids=criteria)
        with self.assertRaises(Conflict):self.accept(review,expected_sha256='0'*64)
        (self.folder/'app.py').write_text('def answer():\n    return 43\n')
        with self.assertRaises(Conflict):self.accept(review)
        self.assertEqual('unverified',self.status()['acceptance_state'])

    def test_later_source_drift_preserves_terminal_historical_acceptance(self):
        self.deliver();review=self.preview();self.accept(review)
        before=(self.folder/'app.py').read_bytes();(self.folder/'app.py').write_text('def answer():\n    return 44\n')
        status=self.status();self.assertEqual('owner_accepted',status['state']);self.assertFalse(status['outcome']['evidence_current'])
        self.assertEqual('accepted',self.outcome.lookup(self.core,self.caller,self.session,self.run,'a'*32)['state'])
        (self.folder/'app.py').write_bytes(before)
        self.assertTrue(self.status()['outcome']['evidence_current'])

    def test_expired_allowance_does_not_block_nonexecuting_owner_acceptance(self):
        self.deliver();self.now+=601
        self.assertEqual('budget_limited',self.status()['state'])
        self.accept();self.assertEqual('owner_accepted',self.status()['state'])
        from skyra_coding_service.goal_runs import guard
        turn=self.core.model_turn('owner',self.goal_status['turn_id'])
        with self.assertRaises(Conflict):guard(self.core,'owner',turn,self.provider,self.runtime.verification_observer)
        self.assertEqual(3,len(self.provider.calls))

    def test_withdrawal_and_owner_scope_are_enforced_without_replay(self):
        self.deliver();review=self.preview()
        self.outcome.withdraw(self.core,self.caller,self.session,self.run,'a'*32)
        with self.assertRaises(Conflict):self.accept(review)
        for caller in [SimpleNamespace(actor='other',role='controller'),SimpleNamespace(actor='owner',role='coding_agent')]:
            with self.assertRaises(Denied):self.outcome.review(self.core,caller,self.session,self.run)
        self.assertEqual(3,len(self.provider.calls));self.assertEqual('unverified',self.status()['acceptance_state'])

    def test_authenticated_routes_reject_overrides_and_recover_accepted_intent(self):
        import hashlib
        from fastapi.testclient import TestClient
        from jarvis_core.api import create_app,Credential
        from skyra_coding_service.goal_api import install_goal_routes
        self.deliver()
        credentials=[Credential(hashlib.sha256(token.ljust(40,'_').encode()).hexdigest(),actor,role,frozenset([self.project]) if role=='coding_agent' else frozenset()) for token,actor,role in [('owner','owner','controller'),('other','other','controller'),('agent','owner','coding_agent')]]
        app=create_app(self.root/'core.sqlite3',credentials,self.worker);install_goal_routes(app,self.root/'core.sqlite3',self.runtime,self.dispatch)
        base=f'/v1/conversations/{self.session}/goal-runs/{self.run}/outcome'
        with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
            def request(method,path=base,body=None,token='owner'):return client.request(method,path,json=body,headers={'Authorization':'Bearer '+token.ljust(40,'_')})
            for token in ['other','agent']:self.assertEqual(403,request('GET',token=token).status_code)
            review=request('GET');self.assertEqual(200,review.status_code,review.text)
            body={'expected_sha256':review.json()['sha256'],'request_id':'a'*32,'criterion_ids':['1'],'acknowledge_acceptance':True}
            self.assertEqual(422,request('POST',base+'/confirm',{**body,'allow_model_calls':True}).status_code)
            self.assertEqual(403,request('POST',base+'/confirm',{**body,'acknowledge_acceptance':False}).status_code)
            result=request('POST',base+'/confirm',body);self.assertEqual(201,result.status_code,result.text)
            self.assertEqual('owner_accepted',result.json()['state'])
            self.assertEqual('accepted',request('GET',base+'/requests/'+'a'*32).json()['state'])
            self.assertEqual(409,request('POST',base+'/withdraw',{'request_id':'a'*32}).status_code)
            self.assertEqual(3,len(self.provider.calls))

if __name__=='__main__':unittest.main()

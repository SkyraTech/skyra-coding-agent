"""Native correction checks use a distinct owner capability, not a controller impersonation."""
import unittest
from unittest.mock import patch
import test_goal_failure_policy as fixture
from jarvis_core import Conflict,Denied
from skyra_coding_service.goal_verification_policy import GoalVerificationPolicy


class VerificationPolicyTests(unittest.TestCase):
    initial_answer=43
    setUpBase=fixture.FailurePolicyTests.setUpBase
    tearDown=fixture.FailurePolicyTests.tearDown
    turn=fixture.FailurePolicyTests.turn
    setup_steps=fixture.FailurePolicyTests.setup_steps
    result_records=fixture.FailurePolicyTests.result_records
    saved_plan=fixture.FailurePolicyTests.saved_plan
    start=fixture.FailurePolicyTests.start
    status=fixture.FailurePolicyTests.status
    approve=fixture.FailurePolicyTests.approve
    finish=fixture.FailurePolicyTests.finish
    enable=fixture.FailurePolicyTests.enable
    corrected=fixture.FailurePolicyTests.corrected
    def setUp(self):
        fixture.FailurePolicyTests.setUp(self)
        self.runtime.verification_service=self.review;self.native=GoalVerificationPolicy(self.manager)
    def enable_native(self):
        review=self.native.review(self.core,self.caller,self.session,self.run)
        return self.native.confirm(self.core,self.caller,self.session,self.run,review['sha256'],'9'*32,True)
    def propose_correction(self):
        self.enable();self.corrected();self.supervisor.tick()
        self.dispatch.finish(self.status()['turn_id']);self.manager.completed('owner',self.status()['turn_id'])
        return self.status()['proposal_ids'][0]

    def test_failed_code_is_corrected_then_queued_and_checked_without_source_delivery(self):
        self.enable_native();proposal=self.propose_correction()
        self.supervisor.tick();self.supervisor.tick();self.assertEqual('pending',self.status()['verification'][0]['state'])
        receipt=self.review._receipt(self.core,self.session,proposal)
        self.assertEqual('owner_verification_policy',receipt['authorization']['kind'])
        graph=self.review.workflow.get(self.core,'owner',receipt['run_id'])
        self.assertTrue(all(step['policy_guard']=='goal-verification-v1' for step in graph['steps']))
        for _ in range(4):self.now+=6;self.review.assignments.tick(self.core,'owner',self.project)
        self.assertEqual('passed',self.status()['verification'][0]['state'])
        self.assertEqual('not_requested',self.status()['verification'][0]['source_delivery'])
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes());self.assertEqual(6,len(self.provider.calls))

    def test_revocation_before_queue_keeps_correction_unexecuted(self):
        self.enable_native();proposal=self.propose_correction()
        self.native.revoke(self.core,self.caller,self.session,self.run,'8'*32)
        self.supervisor.tick()
        self.assertIsNone(self.review._receipt(self.core,self.session,proposal))
        self.assertEqual('not_requested',self.status()['verification'][0]['state'])

    def test_revocation_blocks_queued_native_step_and_does_not_change_source(self):
        self.enable_native();self.propose_correction();self.supervisor.tick();self.supervisor.tick()
        self.native.revoke(self.core,self.caller,self.session,self.run,'8'*32)
        with patch.object(self.worker.sandbox,'run',side_effect=AssertionError('Native process must not start')):
            self.now+=6;self.review.assignments.tick(self.core,'owner',self.project)
        self.assertNotEqual('passed',self.status()['verification'][0]['state'])
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())

    def test_full_access_and_explicit_native_consent_required(self):
        review=self.native.review(self.core,self.caller,self.session,self.run)
        with self.assertRaises(Denied):self.native.confirm(self.core,self.caller,self.session,self.run,review['sha256'],'9'*32,False)
        self.core.set_policy('owner',self.project,'ask',['workspace:synthetic'])
        with self.assertRaises(Denied):self.native.review(self.core,self.caller,self.session,self.run)

    def test_profile_or_source_drift_blocks_admission(self):
        self.enable_native();self.propose_correction()
        (self.folder/'test_app.py').write_text('CHANGED PROTECTED TEST')
        with self.assertLogs('skyra_coding_service.goal_supervisor',level='WARNING'):self.supervisor.tick();self.supervisor.tick()
        self.assertEqual('not_requested',self.status()['verification'][0]['state'])

    def test_verification_capability_cannot_approve_source_delivery(self):
        from skyra_coding_service.goal_verification_policy import VerificationAuthority
        from skyra_coding_service.proposal_delivery import ProposalDelivery
        self.enable_native();proposal=self.propose_correction();self.supervisor.tick();self.supervisor.tick()
        authority=VerificationAuthority('owner',self.review._receipt(self.core,self.session,proposal)['authorization'])
        with self.assertRaises(Denied):ProposalDelivery(self.review).preview(self.core,authority,self.session,proposal)
        with self.assertRaises(Denied):self.review.control(self.core,authority,self.session,proposal,'resume')
        from types import SimpleNamespace
        forged=SimpleNamespace(actor='owner',role='goal_verification_policy',reference=authority.reference)
        with self.assertRaises(Denied):self.review.review(self.core,forged,self.session,proposal)

    def test_owner_can_separately_deliver_a_policy_checked_correction(self):
        from skyra_coding_service.proposal_delivery import ProposalDelivery
        from skyra_coding_service.delivery import SourceDelivery
        self.enable_native();proposal=self.propose_correction();self.supervisor.tick();self.supervisor.tick()
        for _ in range(4):self.now+=6;self.review.assignments.tick(self.core,'owner',self.project)
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())
        delivery=ProposalDelivery(self.review);review=delivery.preview(self.core,self.caller,self.session,proposal)
        self.assertTrue(review['available'])
        delivery.confirm(self.core,self.caller,self.session,proposal,review['sha256'],'7'*32,True)
        self.assertEqual('succeeded',SourceDelivery(None,self.worker).tick(self.core,'owner',self.project)['state'])
        self.assertIn(b'return 42',(self.folder/'app.py').read_bytes())
        self.assertEqual('delivered',self.status()['verification'][0]['source_delivery'])

    def test_revocation_during_native_process_stops_polling_and_confirms_cleanup(self):
        self.enable_native();proposal=self.propose_correction();self.supervisor.tick();self.supervisor.tick()
        native_run=self.worker.sandbox.run;calls=[]
        def run(workspace,profile,poll):
            def hook():
                calls.append(True)
                if len(calls)==2:self.native.revoke(self.core,self.caller,self.session,self.run,'8'*32)
                poll()
            return native_run(workspace,profile,hook)
        with patch.object(self.worker.sandbox,'run',side_effect=run):
            self.now+=6;self.review.assignments.tick(self.core,'owner',self.project)
        self.assertGreaterEqual(len(calls),2)
        status=self.review.observe(self.core,'owner',self.session,proposal)
        self.assertNotEqual('completed',status['state']);self.assertTrue(status['checks'][0]['cleanup_confirmed'])
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())
        # A cancellation is not a code failure and cannot trigger another model round.
        self.supervisor.tick();self.supervisor.tick()
        self.assertEqual(2,self.status()['rounds_reserved']);self.assertEqual(6,len(self.provider.calls))

    def test_owner_only_routes_recover_native_grant_and_revoke_without_reexecution(self):
        import hashlib
        from fastapi.testclient import TestClient
        from jarvis_core.api import create_app,Credential
        from skyra_coding_service.goal_api import install_goal_routes
        credentials=[Credential(hashlib.sha256(token.ljust(40,'_').encode()).hexdigest(),actor,role,frozenset([self.project]) if role=='coding_agent' else frozenset()) for token,actor,role in [('owner','owner','controller'),('other','other','controller'),('agent','owner','coding_agent')]]
        app=create_app(self.root/'core.sqlite3',credentials,self.worker);install_goal_routes(app,self.root/'core.sqlite3',self.runtime,self.dispatch)
        base=f'/v1/conversations/{self.session}/goal-runs/{self.run}/verification-policy'
        with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
            def request(method,path,body=None,token='owner'):return client.request(method,path,json=body,headers={'Authorization':'Bearer '+token.ljust(40,'_')})
            for token in ['other','agent']:self.assertEqual(403,request('GET',base+'/review',token=token).status_code)
            review=request('GET',base+'/review');self.assertEqual(200,review.status_code)
            body={'expected_sha256':review.json()['sha256'],'request_id':'9'*32,'allow_native_execution':True}
            self.assertEqual(422,request('POST',base+'/confirm',{**body,'source_writes':True}).status_code)
            self.assertEqual(403,request('POST',base+'/confirm',{**body,'allow_native_execution':False}).status_code)
            self.assertEqual(201,request('POST',base+'/confirm',body).status_code)
            self.assertEqual('accepted',request('GET',base+'/requests/'+'9'*32).json()['state'])
            self.assertEqual(200,request('POST',base+'/revoke',{'request_id':'8'*32}).status_code)
            self.assertEqual('accepted',request('GET',base+'/requests/'+'8'*32).json()['state'])

if __name__=='__main__':unittest.main()

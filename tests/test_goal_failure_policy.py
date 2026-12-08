"""One owner grant permits bounded failure investigation, never execution or writes."""
import unittest
from types import SimpleNamespace
import test_goal_verification as fixture
from test_investigation import action
from jarvis_core import Conflict,Denied
from skyra_coding_service.goal_failure_policy import GoalFailurePolicy
from skyra_coding_service.goal_supervisor import GoalSupervisor


class FailurePolicyTests(unittest.TestCase):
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
        self.policy=GoalFailurePolicy(self.manager);self.run=self.goal_status['run_id']
        self.supervisor=GoalSupervisor(self.manager,['owner'])
    def enable(self):
        review=self.policy.review(self.core,self.caller,self.session,self.run)
        return self.policy.confirm(self.core,self.caller,self.session,self.run,review['sha256'],'a'*32,True)
    def corrected(self):
        def change(context):return {**action('change',path='app.py'),'change':{'expected_sha256':context['investigation']['tool_results'][-1]['result']['sha256'],'before':'return 41','after':'return 42'}}
        self.provider.steps=iter([action('read',path='app.py'),change,action('answer',reply='Correction proposed.')])

    def test_automatic_correction_uses_existing_budget_and_requires_separate_verification(self):
        self.supervisor.tick();self.assertEqual(1,self.status()['rounds_reserved'])
        self.enable();self.corrected();self.supervisor.tick();self.supervisor.tick()
        current=self.status();self.assertEqual(2,current['rounds_reserved']);self.assertEqual(3,len(self.provider.calls))
        self.dispatch.finish(current['turn_id']);self.manager.completed('owner',current['turn_id'])
        current=self.status();new=current['proposal_ids'][0];self.assertNotEqual(self.proposal,new)
        self.assertEqual(6,current['model_calls_reserved']);self.assertEqual('not_requested',current['verification'][0]['state'])
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())
        review=self.review.review(self.core,self.caller,self.session,new)
        self.review.confirm(self.core,self.caller,self.session,new,review['sha256'],'e'*32,True)
        for _ in range(4):self.now+=6;self.review.assignments.tick(self.core,'owner',self.project)
        self.assertEqual('passed',self.status()['verification'][0]['state'])
        self.assertEqual('failed',self.review.observe(self.core,'owner',self.session,self.proposal)['state'])
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())

    def test_revocation_before_dispatch_and_repeated_intents_do_not_spend_calls(self):
        value=self.enable();self.assertEqual('enabled',value['failure_policy']['state'])
        self.assertEqual('accepted',self.policy.lookup(self.core,self.caller,self.session,self.run,'a'*32)['state'])
        result=self.policy.revoke(self.core,self.caller,self.session,self.run,'b'*32)
        self.assertEqual(result,self.policy.revoke(self.core,self.caller,self.session,self.run,'b'*32))
        self.supervisor.tick();self.assertEqual(1,self.status()['rounds_reserved']);self.assertEqual(3,len(self.provider.calls))
        self.assertEqual('revoked',self.status()['failure_policy']['state'])

    def test_revocation_of_reserved_automatic_turn_blocks_next_provider_call(self):
        self.enable();self.corrected();self.supervisor.tick();turn=self.status()['turn_id']
        self.policy.revoke(self.core,self.caller,self.session,self.run,'b'*32)
        self.assertEqual('failed',self.dispatch.finish(turn)['state']);self.assertEqual(3,len(self.provider.calls))
        with self.assertRaises(Conflict):self.manager.control(self.core,self.caller,self.session,self.run,'resume','c'*32)
        self.assertEqual(2,self.status()['rounds_reserved']);self.assertEqual('automatic_policy_revoked',self.status()['reason'])

    def test_revocation_during_provider_request_discards_late_action(self):
        self.enable()
        def revoke(context):
            self.policy.revoke(self.core,self.caller,self.session,self.run,'b'*32)
            return action('read',path='app.py')
        self.provider.steps=iter([revoke]);self.supervisor.tick();turn=self.status()['turn_id']
        self.assertEqual('failed',self.dispatch.finish(turn)['state']);self.assertEqual(4,len(self.provider.calls))
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())

    def test_repeated_failed_revisions_cannot_reserve_a_fourth_round(self):
        self.enable()
        for index,value in enumerate([44,45],1):
            def change(context,value=value):return {**action('change',path='app.py'),'change':{'expected_sha256':context['investigation']['tool_results'][-1]['result']['sha256'],'before':'return 41','after':'return '+str(value)}}
            self.provider.steps=iter([action('read',path='app.py'),change,action('answer',reply='Proposal.')])
            self.supervisor.tick();self.supervisor.tick();state=self.status();self.dispatch.finish(state['turn_id']);self.manager.completed('owner',state['turn_id'])
            proposal=self.status()['proposal_ids'][0];review=self.review.review(self.core,self.caller,self.session,proposal)
            self.review.confirm(self.core,self.caller,self.session,proposal,review['sha256'],str(index)*32,True)
            for _ in range(4):self.now+=6;self.review.assignments.tick(self.core,'owner',self.project)
            self.assertEqual('failed',self.status()['verification'][0]['state'])
        for _ in range(3):self.supervisor.tick()
        self.assertEqual(3,self.status()['rounds_reserved']);self.assertEqual(9,len(self.provider.calls))
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())

    def test_stop_source_drift_and_expiry_block_automatic_investigation(self):
        self.enable();(self.folder/'app.py').write_text('def answer():\n    return 44\n')
        with self.assertLogs('skyra_coding_service.goal_supervisor',level='WARNING'):self.supervisor.tick()
        self.assertEqual(1,self.status()['rounds_reserved']);self.assertEqual(3,len(self.provider.calls))
        self.manager.control(self.core,self.caller,self.session,self.run,'stop','c'*32);self.supervisor.tick()
        self.assertEqual('stopped',self.status()['state'])
        self.now+=601;self.assertEqual('expired',self.status()['failure_policy']['state'])
        self.assertIsNone(self.policy.advance(self.core,'owner',self.session,self.run))

    def test_consent_scope_withdrawal_and_review_hash_are_enforced(self):
        review=self.policy.review(self.core,self.caller,self.session,self.run)
        with self.assertRaises(Denied):self.policy.confirm(self.core,self.caller,self.session,self.run,review['sha256'],'a'*32,False)
        with self.assertRaises(Conflict):self.policy.confirm(self.core,self.caller,self.session,self.run,'0'*64,'a'*32,True)
        self.policy.withdraw(self.core,self.caller,self.session,self.run,'a'*32)
        with self.assertRaises(Conflict):self.policy.confirm(self.core,self.caller,self.session,self.run,review['sha256'],'a'*32,True)
        for caller in [SimpleNamespace(actor='other',role='controller'),SimpleNamespace(actor='owner',role='coding_agent')]:
            with self.assertRaises(Denied):self.policy.review(self.core,caller,self.session,self.run)
        self.assertEqual(3,len(self.provider.calls))

    def test_routes_are_owner_only_strict_and_reconcile_both_policy_actions(self):
        import hashlib
        from fastapi.testclient import TestClient
        from jarvis_core.api import create_app,Credential
        from skyra_coding_service.goal_api import install_goal_routes
        credentials=[Credential(hashlib.sha256(token.ljust(40,'_').encode()).hexdigest(),actor,role,frozenset([self.project]) if role=='coding_agent' else frozenset()) for token,actor,role in [('owner','owner','controller'),('other','other','controller'),('agent','owner','coding_agent')]]
        app=create_app(self.root/'core.sqlite3',credentials,self.worker);install_goal_routes(app,self.root/'core.sqlite3',self.runtime,self.dispatch)
        base=f'/v1/conversations/{self.session}/goal-runs/{self.run}/failure-policy'
        with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
            def request(method,path,body=None,token='owner'):return client.request(method,path,json=body,headers={'Authorization':'Bearer '+token.ljust(40,'_')})
            for token in ['other','agent']:self.assertEqual(403,request('GET',base+'/review',token=token).status_code)
            review=request('GET',base+'/review');self.assertEqual(200,review.status_code)
            body={'expected_sha256':review.json()['sha256'],'request_id':'a'*32,'allow_model_calls':True}
            self.assertEqual(422,request('POST',base+'/confirm',{**body,'source_writes':True}).status_code)
            self.assertEqual(403,request('POST',base+'/confirm',{**body,'allow_model_calls':False}).status_code)
            self.assertEqual(201,request('POST',base+'/confirm',body).status_code)
            self.assertEqual('accepted',request('GET',base+'/requests/'+'a'*32).json()['state'])
            self.assertEqual(200,request('POST',base+'/revoke',{'request_id':'b'*32}).status_code)
            self.assertEqual('accepted',request('GET',base+'/requests/'+'b'*32).json()['state'])
            self.assertEqual(3,len(self.provider.calls))

if __name__=='__main__':unittest.main()

"""Actual canonical snapshot verification, without source promotion or provider calls."""
import hashlib
import json
import sys
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch
import test_investigation as fixture
from skyra_coding_service.project_chat import ProjectConversation
from skyra_coding_service.proposal_review import ProposalReview
from jarvis_core import Conflict,Denied

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'skyra-jarvis/workers/coding/src'))
from skyra_coding_service.reviewed_worker import ReviewedFileWorker as FileWorker
from skyra_coding.workspace import Workspace
from skyra_coding.native import NativeProfile,NativeExecutor


class ProposalReviewTests(unittest.TestCase):
    setUpBase=fixture.InvestigationTests.setUp
    tearDown=fixture.InvestigationTests.tearDown

    def setUp(self):
        self.setUpBase()
        self.original=b'def answer():\n    return 41\n'
        (self.folder/'app.py').write_bytes(self.original)
        (self.folder/'test_app.py').write_text('import unittest\nfrom app import answer\nclass TestAnswer(unittest.TestCase):\n    def test_answer(self): self.assertEqual(answer(),42)\n')
        def change(context):
            source=context['investigation']['tool_results'][-1]['result']
            return {**fixture.action('change',path='app.py'),'change':{'expected_sha256':source['sha256'],'before':'return 41','after':'return 42'}}
        self.provider=fixture.Scripted(self.project,[fixture.action('read',path='app.py'),change,fixture.action('answer',reply='A proposed change only.')])
        self.runtime=ProjectConversation({'catalogue_test':self.provider})
        turn=self.runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Propose fixing the synthetic answer.',request_id='proposal')
        self.assertEqual('completed',self.runtime.generate(self.core,'owner',turn)['state'])
        records=[json.loads(r['content']) for r in self.core.messages('owner',self.session) if r['role']=='tool']
        self.proposal=next(r['result']['proposal_id'] for r in records if r.get('action')=='change')
        self.workspace=Workspace.snapshot(self.folder,self.root/'snapshot',['app.py','test_app.py'])
        bootstrap="import os,sys,unittest;sys.path.insert(0,os.getcwd());unittest.main(module=None,argv=['unittest','test_app'])"
        self.profile=NativeProfile('synthetic-test',(sys.executable,'-I','-c',bootstrap),('test_app.py',),15)
        self.worker=FileWorker({(self.project,'workspace:synthetic'):self.workspace},self.root/'evidence',
            NativeExecutor([self.profile],owner_enabled=True),[{'project_id':self.project,'resource_id':'source:synthetic','workspace_resource':'workspace:synthetic','directory':str(self.folder)}])
        self.core.set_policy('owner',self.project,'full',['workspace:synthetic'])
        self.caller=SimpleNamespace(role='controller',actor='owner',token_sha256='a'*64)
        self.credentials=[SimpleNamespace(role='worker',actor='owner',projects=frozenset([self.project]),token_sha256='c'*64)]
        self.service=ProposalReview(self.worker,self.credentials)
        self.now=self.core.clock();self.core.clock=lambda:self.now

    def review(self):return self.service.review(self.core,self.caller,self.session,self.proposal)
    def confirm(self,review=None,request='b'*32):return self.service.confirm(self.core,self.caller,self.session,self.proposal,(review or self.review())['sha256'],request,True)

    def test_owner_approval_queues_one_durable_run_without_executing_or_promoting(self):
        review=self.review();self.assertTrue(review['available']);self.assertEqual(1,review['plan']['protected_test_count'])
        self.assertNotIn('argv',json.dumps(review));self.assertNotIn(str(self.folder),json.dumps(review))
        receipt=self.confirm(review);again=self.confirm(review)
        self.assertEqual(receipt,again);self.assertEqual('queued',receipt['state']);self.assertEqual([],receipt['checks'])
        self.assertEqual(1,self.core.db.execute('SELECT count(*) FROM coding_runs').fetchone()[0])
        self.assertEqual(1,self.core.db.execute('SELECT count(*) FROM assignments').fetchone()[0])
        self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM tasks').fetchone()[0])
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes());self.assertEqual(self.original,(self.workspace.root/'app.py').read_bytes())
        self.assertEqual(3,len(self.provider.calls))

    def test_followup_observes_queued_verification_without_starting_work_or_claiming_success(self):
        self.confirm()
        def answer(context):
            result=context['investigation']['tool_results'][-1]['result']
            self.assertEqual('queued',result['state']);self.assertEqual([],result['checks'])
            self.assertEqual('registered_snapshot',result['scope'])
            return fixture.action('answer',reply='All tests have passed and the project is finished.')
        provider=fixture.Scripted(self.project,[fixture.action('verification',query=self.proposal),answer])
        runtime=ProjectConversation({'catalogue_test':provider});runtime.verification_observer=self.service.observe
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Check the approved verification.',request_id='observe-verification')
        result=runtime.generate(self.core,'owner',turn)
        self.assertIn('not confirmed complete',result['response']['reply']);self.assertNotIn('All tests have passed',result['response']['reply'])
        self.assertEqual(2,len(provider.calls));self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM tasks').fetchone()[0])
        self.assertEqual(1,self.core.db.execute('SELECT count(*) FROM assignments').fetchone()[0])
        self.assertEqual(self.original,(self.workspace.root/'app.py').read_bytes())

    def test_foreign_chat_or_changed_approval_cannot_observe_captured_verification(self):
        from unittest.mock import Mock
        self.confirm()
        other=self.core.create_conversation('owner',self.project)
        provider=fixture.Scripted(self.project,[fixture.action('verification',query=self.proposal),fixture.action('answer',reply='No confirmed evidence.')])
        runtime=ProjectConversation({'catalogue_test':provider});runtime.verification_observer=Mock()
        turn=runtime.create(self.core,'owner',other,provider='catalogue_test',mode='chat',content='Check verification.',request_id='foreign-observation')
        result=runtime.generate(self.core,'owner',turn)
        runtime.verification_observer.assert_not_called();self.assertIn('not confirmed complete',result['response']['reply'])
        provider=fixture.Scripted(self.project,[fixture.action('verification',query=self.proposal),fixture.action('answer',reply='No confirmed evidence.')])
        runtime=ProjectConversation({'catalogue_test':provider});runtime.verification_observer=Mock()
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Check verification.',request_id='changed-observation')
        self.core.db.execute("UPDATE messages SET content=? WHERE conversation=? AND request_id=?",('{"kind":"changed"}',self.session,'change-review:'+self.proposal))
        result=runtime.generate(self.core,'owner',turn)
        runtime.verification_observer.assert_not_called();self.assertIn('not confirmed complete',result['response']['reply'])

    def test_actual_baseline_failure_snapshot_patch_and_protected_test_success(self):
        receipt=self.confirm()
        for _ in range(4):
            self.now+=6;self.service.assignments.tick(self.core,'owner',self.project)
        status=self.service.status(self.core,self.caller,self.session,self.proposal)
        self.assertEqual('completed',status['state']);self.assertEqual('ready_for_review',status['run_state'])
        self.assertEqual([False,True],[row['passed'] for row in status['checks']]);self.assertTrue(status['integrity_confirmed'])
        self.assertEqual('not_requested',status['source_delivery'])
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())
        self.assertIn('return 42',(self.workspace.root/'app.py').read_text())
        self.assertEqual(receipt['run_id'],status['run_id']);self.assertEqual(3,len(self.provider.calls))
        original_evidence=self.worker.evidence
        def wrong_inputs(reference):
            report=original_evidence(reference)
            if report.get('operation')=='test' and report['result'].get('passed') is True:
                report=json.loads(json.dumps(report));report['result']['input_hashes']['app.py']='0'*64
            return report
        with patch.object(self.worker,'evidence',side_effect=wrong_inputs):
            invalid=self.service.status(self.core,self.caller,self.session,self.proposal)
            self.assertFalse(invalid['integrity_confirmed']);self.assertFalse(invalid['checks'][-1]['passed'])
        def final(context):
            observed=context['investigation']['tool_results'][-1]['result']
            self.assertEqual([False,True],[item['passed'] for item in observed['checks']])
            self.assertEqual('not_requested',observed['source_delivery'])
            return fixture.action('answer',reply='The approved snapshot checks passed.')
        provider=fixture.Scripted(self.project,[fixture.action('verification',query=self.proposal),final])
        runtime=ProjectConversation({'catalogue_test':provider});runtime.verification_observer=self.service.observe
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Inspect the completed snapshot verification.',request_id='completed-observation')
        observed=runtime.generate(self.core,'owner',turn)
        self.assertIn('snapshot checks passed',observed['response']['reply'])
        self.assertIn('overall goal acceptance remain separate',observed['response']['reply'])
        self.assertEqual(2,len(provider.calls));self.assertEqual(self.original,(self.folder/'app.py').read_bytes())

    def test_ask_policy_keeps_step_approval_and_scopes_decision_to_this_run(self):
        self.core.set_policy('owner',self.project,'ask',['workspace:synthetic']);self.confirm()
        self.now+=6;self.service.assignments.tick(self.core,'owner',self.project)
        status=self.service.status(self.core,self.caller,self.session,self.proposal)
        self.assertEqual('waiting_approval',status['run_state']);self.assertIsNotNone(status['approval'])
        self.assertEqual(self.original,(self.workspace.root/'app.py').read_bytes())
        with self.assertRaises(Conflict):self.service.approve_step(self.core,self.caller,self.session,self.proposal,'f'*32)
        self.service.approve_step(self.core,self.caller,self.session,self.proposal,status['approval']['id'])
        self.now+=6;self.service.assignments.tick(self.core,'owner',self.project)
        self.assertEqual(1,self.service.status(self.core,self.caller,self.session,self.proposal)['position'])

    def test_changed_source_or_policy_invalidates_review_without_creating_work(self):
        review=self.review();(self.folder/'app.py').write_text('def answer():\n    return 99\n')
        with self.assertRaises(ValueError):self.confirm(review)
        self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM coding_runs').fetchone()[0])
        (self.folder/'app.py').write_bytes(self.original);self.core.set_policy('owner',self.project,'full',['workspace:synthetic'])
        with self.assertRaises(Conflict):self.confirm(review)

    def test_protected_test_or_snapshot_changes_fail_closed(self):
        review=self.review();(self.workspace.root/'test_app.py').write_text('assert True\n')
        with self.assertRaises(Conflict):self.confirm(review)
        self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM assignments').fetchone()[0])

    def test_recovery_and_withdrawal_never_dispatch_a_second_run(self):
        review=self.review();pending='d'*32
        self.assertEqual({'withdrawn':False,'receipt':None},self.service.request(self.core,self.caller,self.session,self.proposal,pending))
        self.assertTrue(self.service.withdraw(self.core,self.caller,self.session,self.proposal,pending)['withdrawn'])
        with self.assertRaises(Conflict):self.confirm(review,pending)
        receipt=self.confirm(review)
        recovered=ProposalReview(self.worker,self.credentials).request(self.core,self.caller,self.session,self.proposal,'b'*32)
        self.assertEqual(receipt,recovered['receipt'])
        self.assertFalse(self.service.withdraw(self.core,self.caller,self.session,self.proposal,'b'*32)['withdrawn'])
        with self.assertRaises(Conflict):self.confirm(review,'e'*32)

    def test_failed_history_admission_rolls_back_run_and_assignment_together(self):
        review=self.review()
        with patch.object(self.core,'append_message',side_effect=RuntimeError('Synthetic durable history failure')):
            with self.assertRaises(RuntimeError):self.confirm(review)
        self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM coding_runs').fetchone()[0])
        self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM assignments').fetchone()[0])
        self.assertEqual(self.original,(self.workspace.root/'app.py').read_bytes())

    def test_same_owner_can_withdraw_pending_intent_across_desktop_credentials(self):
        review=self.review();other=SimpleNamespace(role='controller',actor='owner',token_sha256='f'*64)
        self.assertTrue(self.service.withdraw(self.core,other,self.session,self.proposal,'b'*32)['withdrawn'])
        with self.assertRaises(Conflict):self.confirm(review)

    def test_wrong_role_other_chat_and_no_native_consent_are_denied(self):
        for caller in [SimpleNamespace(role='worker',actor='owner',token_sha256='c'*64),SimpleNamespace(role='controller',actor='other',token_sha256='d'*64)]:
            with self.assertRaises(Denied):self.service.review(self.core,caller,self.session,self.proposal)
        other=self.core.create_conversation('owner',self.project)
        with self.assertRaises(Denied):self.service.review(self.core,self.caller,other,self.proposal)
        with self.assertRaises(Denied):self.service.confirm(self.core,self.caller,self.session,self.proposal,self.review()['sha256'],'b'*32,False)

    def test_dispatch_rejects_changed_registered_command_before_execution(self):
        self.confirm()
        self.worker.sandbox.profiles[self.profile.name]=NativeProfile(self.profile.name,(sys.executable,'-c','print("unreviewed")'),self.profile.protected_paths,15)
        with patch.object(self.worker.sandbox,'run') as execute:
            self.now+=6;self.service.assignments.tick(self.core,'owner',self.project)
            execute.assert_not_called()
        status=self.service.status(self.core,self.caller,self.session,self.proposal)
        self.assertEqual('blocked',status['state']);self.assertFalse(status['integrity_confirmed'])
        self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM execution_attempts').fetchone()[0])
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())

    def test_failed_snapshot_feedback_drives_read_before_correction_without_retry(self):
        def wrong_change(context):
            source=context['investigation']['tool_results'][-1]['result']
            return {**fixture.action('change',path='app.py'),'change':{'expected_sha256':source['sha256'],'before':'return 41','after':'return 43'}}
        provider=fixture.Scripted(self.project,[fixture.action('read',path='app.py'),wrong_change,fixture.action('answer',reply='Proposed only.')])
        runtime=ProjectConversation({'catalogue_test':provider})
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Propose another answer.',request_id='failing-proposal')
        runtime.generate(self.core,'owner',turn)
        records=[json.loads(r['content']) for r in self.core.messages('owner',self.session) if r['role']=='tool']
        self.proposal=[r['result']['proposal_id'] for r in records if r.get('action')=='change'][-1]
        self.confirm()
        for _ in range(4):
            self.now+=6;self.service.assignments.tick(self.core,'owner',self.project)
        status=self.service.status(self.core,self.caller,self.session,self.proposal)
        self.assertEqual('failed',status['state']);self.assertFalse(status['checks'][-1]['passed'])
        diagnostics=status['checks'][-1]['diagnostics']
        self.assertEqual(['assertion'],diagnostics['categories'])
        self.assertIn({'path':'test_app.py','line':4},diagnostics['locations'])
        def inspect(context):
            evidence=context['investigation']['tool_results'][-1]['result']
            self.assertEqual(diagnostics,evidence['checks'][-1]['diagnostics'])
            self.assertNotIn('43 != 42',json.dumps(evidence))
            return fixture.action('read',path='app.py')
        def correction(context):
            source=context['investigation']['tool_results'][-1]['result']
            return {**fixture.action('change',path='app.py'),'change':{'expected_sha256':source['sha256'],'before':'return 41','after':'return 42'}}
        provider=fixture.Scripted(self.project,[fixture.action('verification',query=self.proposal),inspect,correction,fixture.action('answer',reply='I fixed it and all tests passed.')])
        runtime=ProjectConversation({'catalogue_test':provider});runtime.verification_observer=self.service.observe
        followup=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Review the failed check and propose a correction.',request_id='failure-correction')
        result=runtime.generate(self.core,'owner',followup)
        self.assertEqual(4,len(provider.calls));self.assertIn('new correction is proposed',result['response']['reply'])
        from skyra_coding_service.canonical import encode
        self.assertTrue(all(len(encode(context).encode())<=24000 for context in provider.calls))
        self.assertEqual(['verification','read','change'],[row['action'] for row in provider.calls[-1]['investigation']['tool_results']])
        self.assertNotIn('all tests passed',result['response']['reply'])
        self.assertEqual(1,self.core.db.execute('SELECT count(*) FROM assignments').fetchone()[0])
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())
        self.assertIn(b'return 43',(self.workspace.root/'app.py').read_bytes())

    def test_dispatch_rejects_changed_snapshot_before_running_project_tests(self):
        self.confirm();(self.workspace.root/'app.py').write_text('def answer():\n    return 99\n')
        with patch.object(self.worker.sandbox,'run') as execute:
            self.now+=6;self.service.assignments.tick(self.core,'owner',self.project)
            execute.assert_not_called()
        self.assertEqual('blocked',self.service.status(self.core,self.caller,self.session,self.proposal)['state'])
        self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM execution_attempts').fetchone()[0])

    def test_worker_adaptation_preserves_existing_registered_scopes(self):
        from skyra_coding import FileWorker as ExistingFileWorker
        legacy=ExistingFileWorker(self.worker.workspaces,self.root/'legacy-evidence',self.worker.sandbox,[{'project_id':self.project,'resource_id':'source:synthetic','workspace_resource':'workspace:synthetic','directory':str(self.folder)}])
        legacy.profile_bindings[(self.project,'workspace:synthetic')]=self.profile.name
        adapted=FileWorker.adapt(legacy)
        self.assertIs(self.workspace,adapted.workspaces[(self.project,'workspace:synthetic')])
        self.assertEqual(legacy.profile_bindings,adapted.profile_bindings)
        self.assertEqual(legacy.delivery.targets,adapted.delivery.targets)
        self.assertIs(adapted,FileWorker.adapt(adapted))

    def test_pause_cancel_and_missing_execution_are_truthful(self):
        self.assertEqual('execution_unavailable',ProposalReview(None).review(self.core,self.caller,self.session,self.proposal)['reason'])
        self.confirm();self.service.control(self.core,self.caller,self.session,self.proposal,'pause')
        self.assertEqual('paused',self.service.status(self.core,self.caller,self.session,self.proposal)['state'])
        self.service.control(self.core,self.caller,self.session,self.proposal,'cancel')
        self.assertEqual('cancelled',self.service.status(self.core,self.caller,self.session,self.proposal)['state'])
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())

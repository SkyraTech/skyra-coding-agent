"""Goals observe approved verification; status never runs tests or promotes source."""
import json
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
import test_goal_runs as fixture
from test_investigation import action
from skyra_coding_service.goal_verification import observe
from skyra_coding_service.proposal_review import ProposalReview
from skyra_coding_service.reviewed_worker import ReviewedFileWorker
from skyra_coding.workspace import Workspace
from skyra_coding.native import NativeProfile,NativeExecutor
from jarvis_core import Denied


class GoalVerificationTests(unittest.TestCase):
    setUpBase=fixture.GoalRunTests.setUp
    tearDown=fixture.GoalRunTests.tearDown
    turn=fixture.GoalRunTests.turn
    setup_steps=fixture.GoalRunTests.setup_steps
    result_records=fixture.GoalRunTests.result_records
    saved_plan=fixture.GoalRunTests.saved_plan
    start=fixture.GoalRunTests.start

    def setUp(self):
        self.setUpBase();self.original=b'def answer():\n    return 41\n'
        (self.folder/'app.py').write_bytes(self.original)
        (self.folder/'test_app.py').write_text('import unittest\nfrom app import answer\nclass TestAnswer(unittest.TestCase):\n    def test_answer(self):self.assertEqual(answer(),42)\n')
        def change(context):return {**action('change',path='app.py'),'change':{'expected_sha256':context['investigation']['tool_results'][-1]['result']['sha256'],'before':'return 41','after':'return '+str(getattr(self,'initial_answer',42))}}
        self.setup_steps([action('read',path='app.py'),change,action('answer',reply='Proposed.')])
        self.goal_status=self.start();self.dispatch.finish(self.goal_status['turn_id']);self.manager.completed('owner',self.goal_status['turn_id'])
        self.proposal=self.status()['proposal_ids'][0]
        self.workspace=Workspace.snapshot(self.folder,self.root/'snapshot',['app.py','test_app.py'])
        bootstrap="import os,sys,unittest;sys.path.insert(0,os.getcwd());unittest.main(module=None,argv=['unittest','test_app'])"
        profile=NativeProfile('synthetic-test',(sys.executable,'-I','-c',bootstrap),('test_app.py',),15)
        self.worker=ReviewedFileWorker({(self.project,'workspace:synthetic'):self.workspace},self.root/'evidence',NativeExecutor([profile],owner_enabled=True),[{'project_id':self.project,'resource_id':'source:synthetic','workspace_resource':'workspace:synthetic','directory':str(self.folder)}])
        self.core.set_policy('owner',self.project,'full',['workspace:synthetic'])
        credentials=[SimpleNamespace(role='worker',actor='owner',projects=frozenset([self.project]),token_sha256='c'*64)]
        self.review=ProposalReview(self.worker,credentials);self.runtime.verification_observer=self.review.observe
        self.now=self.core.clock();self.core.clock=lambda:self.now

    def status(self):return self.manager.status(self.core,'owner',self.session,self.goal_status['run_id'])
    def approve(self):
        review=self.review.review(self.core,self.caller,self.session,self.proposal)
        return self.review.confirm(self.core,self.caller,self.session,self.proposal,review['sha256'],'f'*32,True)
    def finish(self):
        self.approve()
        for _ in range(4):self.now+=6;self.review.assignments.tick(self.core,'owner',self.project)

    def test_readonly_goal_tracks_real_approved_tests_without_claiming_goal_or_delivery(self):
        before=self.core.db.execute('SELECT count(*) FROM tasks').fetchone()[0]
        for _ in range(3):self.assertEqual('not_requested',self.status()['verification'][0]['state'])
        self.assertEqual(before,self.core.db.execute('SELECT count(*) FROM tasks').fetchone()[0])
        self.approve();self.assertEqual('pending',self.status()['verification'][0]['state'])
        for _ in range(4):self.now+=6;self.review.assignments.tick(self.core,'owner',self.project)
        result=self.status();self.assertEqual('passed',result['verification'][0]['state'])
        self.assertEqual('not_requested',result['verification'][0]['source_delivery'])
        self.assertEqual('unverified',result['acceptance_state']);self.assertFalse(result['source_writes'])
        self.assertEqual('waiting_change_review',result['state']);self.assertEqual(3,len(self.provider.calls))
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())
        tables=['messages','events','tasks','coding_runs','assignments']
        counts={table:self.core.db.execute('SELECT count(*) FROM '+table).fetchone()[0] for table in tables}
        for _ in range(3):self.assertEqual('passed',self.status()['verification'][0]['state'])
        self.assertEqual(counts,{table:self.core.db.execute('SELECT count(*) FROM '+table).fetchone()[0] for table in tables})
        self.manager.advance('owner',self.session,result['run_id']);self.assertEqual(3,len(self.provider.calls))
        self.now+=601
        expired=self.status();self.assertEqual('budget_limited',expired['state']);self.assertEqual('passed',expired['verification'][0]['state'])

    def test_changed_test_evidence_is_unconfirmed_and_stop_retains_readonly_provenance(self):
        self.finish();original=self.worker.evidence
        def changed(reference):
            value=json.loads(json.dumps(original(reference)))
            if value.get('operation')=='test':value['result']['input_hashes']['app.py']='0'*64
            return value
        with patch.object(self.worker,'evidence',side_effect=changed):self.assertEqual('unconfirmed',self.status()['verification'][0]['state'])
        stopped=self.manager.control(self.core,self.caller,self.session,self.goal_status['run_id'],'stop','d'*32)
        self.assertEqual('stopped',stopped['state']);self.assertEqual('passed',stopped['verification'][0]['state'])
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())

    def test_foreign_chat_cannot_observe_goal_and_invalid_callback_data_is_not_displayed(self):
        other=self.core.create_conversation('owner',self.project);callback=Mock(return_value={'PRIVATE':'contents'})
        self.runtime.verification_observer=callback
        with self.assertRaises(Denied):self.manager.status(self.core,'owner',other,self.goal_status['run_id'])
        callback.assert_not_called()
        result=self.status()['verification'][0];self.assertEqual('unavailable',result['state']);self.assertNotIn('PRIVATE',json.dumps(result))
        callback.return_value={'chat':'other','proposal_id':self.proposal,'scope':'registered_snapshot'}
        self.assertEqual('unavailable',self.status()['verification'][0]['state'])

    def test_source_delivery_requires_its_own_approval_and_later_edits_remain_visible(self):
        from skyra_coding_service.proposal_delivery import ProposalDelivery
        from skyra_coding_service.delivery import SourceDelivery
        self.finish();self.assertEqual(self.original,(self.folder/'app.py').read_bytes())
        delivery=ProposalDelivery(self.review);review=delivery.preview(self.core,self.caller,self.session,self.proposal)
        delivery.confirm(self.core,self.caller,self.session,self.proposal,review['sha256'],'d'*32,True)
        self.assertEqual('pending',self.status()['verification'][0]['source_delivery'])
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())
        self.assertEqual('succeeded',SourceDelivery(None,self.worker).tick(self.core,'owner',self.project)['state'])
        result=self.status();self.assertEqual('delivered',result['verification'][0]['source_delivery']);self.assertTrue(result['verification'][0]['source_current'])
        self.assertEqual('unverified',result['acceptance_state']);self.assertFalse(result['source_writes'])
        (self.folder/'app.py').write_text('def answer():\n    return 43\n')
        self.assertFalse(self.status()['verification'][0]['source_current'])


class ProofProjectionTests(unittest.TestCase):
    def test_contradictory_success_and_private_fields_are_never_exposed_as_passed(self):
        p={'chat':'chat','proposal_id':'a'*32,'scope':'registered_snapshot','state':'completed','run_state':'ready_for_review','position':4,'maximum_steps':4,'integrity_confirmed':True,'checks':[{'phase':'before','passed':False,'exit_code':1,'cleanup_confirmed':True},{'phase':'after','passed':True,'exit_code':0,'cleanup_confirmed':True}],'source_delivery':'not_requested','source_current':None,'PRIVATE':'RAW_OUTPUT'}
        result=observe(lambda *args:p,None,'owner','chat','a'*32)
        self.assertEqual('passed',result['state']);self.assertNotIn('PRIVATE',json.dumps(result))
        for change in [{'scope':'project_source'},{'integrity_confirmed':False},{'position':3},{'checks':p['checks'][:1]},{'source_delivery':'delivered'},{'source_current':True}]:
            result=observe(lambda *args:{**p,**change},None,'owner','chat','a'*32)
            self.assertNotEqual('passed',result['state'])


if __name__=='__main__':unittest.main()

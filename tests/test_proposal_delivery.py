"""Real journalled source writes, synthetic projects only, no provider calls."""
import json
import unittest
from unittest.mock import patch
import test_revision_snapshot as f
from skyra_coding_service.proposal_delivery import ProposalDelivery
from skyra_coding_service.delivery import SourceDelivery
from jarvis_core import Conflict,Denied


class ProposalDeliveryTests(unittest.TestCase):
    setUp=f.RevisionSnapshotTests.setUp
    setUpBase=f.RevisionSnapshotTests.setUpBase
    tearDown=f.RevisionSnapshotTests.tearDown
    review=f.RevisionSnapshotTests.review
    confirm=f.RevisionSnapshotTests.confirm
    finish=f.RevisionSnapshotTests.finish
    propose=f.RevisionSnapshotTests.propose
    failed=f.RevisionSnapshotTests.failed

    def completed(self,revision=False):
        if revision:self.failed();self.propose(42,'correction')
        self.confirm();self.assertEqual('completed',self.finish()['state'])
        return ProposalDelivery(self.service)

    def queue(self,delivery,review=None,request='d'*32):
        return delivery.confirm(self.core,self.caller,self.session,self.proposal,(review or delivery.preview(self.core,self.caller,self.session,self.proposal))['sha256'],request,True)

    def tick(self):return SourceDelivery(None,self.worker).tick(self.core,'owner',self.project)

    def test_registered_snapshot_delivery_writes_exact_verified_code_once(self):
        delivery=self.completed();preview=delivery.preview(self.core,self.caller,self.session,self.proposal)
        self.assertTrue(preview['plan']['grants_source_write']);self.assertEqual(self.original,(self.folder/'app.py').read_bytes())
        result=self.queue(delivery,preview);self.assertEqual('pending',result['outcome'])
        self.assertEqual(result,self.queue(delivery,preview));self.assertEqual(self.original,(self.folder/'app.py').read_bytes())
        self.assertEqual('pending',self.service.status(self.core,self.caller,self.session,self.proposal)['source_delivery'])
        self.assertEqual('succeeded',self.tick()['state']);self.assertIsNone(self.tick())
        done=delivery.status(self.core,self.caller,self.session,self.proposal)
        self.assertEqual('delivered',done['outcome']);self.assertTrue(done['source_current']);self.assertEqual(['app.py'],done['written'])
        self.assertIn(b'return 42',(self.folder/'app.py').read_bytes())
        self.assertEqual(done,self.queue(delivery,preview));self.assertEqual('delivered',self.service.observe(self.core,'owner',self.session,self.proposal)['source_delivery'])
    def test_private_revision_uses_new_copy_instead_of_registered_failed_snapshot(self):
        delivery=self.completed(True);preview=delivery.preview(self.core,self.caller,self.session,self.proposal)
        self.queue(delivery,preview);self.assertEqual('succeeded',self.tick()['state'])
        self.assertIn(b'return 42',(self.folder/'app.py').read_bytes());self.assertIn(b'return 43',(self.workspace.root/'app.py').read_bytes())
        self.assertEqual('delivered',delivery.status(self.core,self.caller,self.session,self.proposal)['outcome'])

    def test_source_changed_before_confirm_never_grants_or_queues(self):
        delivery=self.completed();preview=delivery.preview(self.core,self.caller,self.session,self.proposal)
        (self.folder/'app.py').write_text('owner changed the source')
        with self.assertRaises(Conflict):self.queue(delivery,preview)
        self.assertNotIn('source:synthetic',json.loads(self.core._owned('owner',self.project)['resources']))
        self.assertIsNone(delivery.status(self.core,self.caller,self.session,self.proposal))

    def test_stale_source_after_queue_blocks_without_overwrite_or_replay(self):
        delivery=self.completed();preview=delivery.preview(self.core,self.caller,self.session,self.proposal);receipt=self.queue(delivery,preview)
        (self.folder/'app.py').write_text('owner changed the source')
        self.assertEqual('failed',self.tick()['state']);self.assertIsNone(self.tick())
        self.assertEqual('owner changed the source',(self.folder/'app.py').read_text())
        self.assertEqual('reconciliation_required',delivery.status(self.core,self.caller,self.session,self.proposal)['outcome'])
        self.assertEqual(receipt['task_id'],self.queue(delivery,preview)['task_id'])

    def test_atomic_receipt_failure_rolls_back_source_grant_and_task(self):
        delivery=self.completed();preview=delivery.preview(self.core,self.caller,self.session,self.proposal)
        before=self.core.db.execute('SELECT count(*) FROM tasks').fetchone()[0]
        with patch.object(self.core,'append_message',side_effect=RuntimeError('Synthetic durable receipt failure')):
            with self.assertRaises(RuntimeError):self.queue(delivery,preview)
        self.assertEqual(before,self.core.db.execute('SELECT count(*) FROM tasks').fetchone()[0])
        self.assertNotIn('source:synthetic',json.loads(self.core._owned('owner',self.project)['resources']))
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())
        self.queue(delivery,preview);self.assertEqual('succeeded',self.tick()['state'])

    def test_ask_policy_withdrawal_and_cancellation_are_scoped_to_delivery(self):
        delivery=self.completed();self.core.set_policy('owner',self.project,'ask',['workspace:synthetic'])
        preview=delivery.preview(self.core,self.caller,self.session,self.proposal)
        self.assertTrue(delivery.withdraw(self.core,self.caller,self.session,self.proposal,'e'*32)['withdrawn'])
        with self.assertRaises(Conflict):self.queue(delivery,preview,'e'*32)
        self.queue(delivery,preview);self.assertEqual('waiting_approval',self.tick()['state'])
        status=delivery.status(self.core,self.caller,self.session,self.proposal)
        with self.assertRaises(Conflict):delivery.control(self.core,self.caller,self.session,self.proposal,'f'*32)
        delivery.control(self.core,self.caller,self.session,self.proposal,status['approval_id'])
        self.assertEqual('succeeded',self.tick()['state'])

    def test_cancel_pending_and_missing_explicit_consent_make_no_source_effect(self):
        delivery=self.completed();preview=delivery.preview(self.core,self.caller,self.session,self.proposal)
        with self.assertRaises(Denied):delivery.confirm(self.core,self.caller,self.session,self.proposal,preview['sha256'],'d'*32,False)
        self.queue(delivery,preview);status=delivery.control(self.core,self.caller,self.session,self.proposal)
        self.assertEqual('cancelled',status['outcome']);self.assertIsNone(self.tick());self.assertEqual(self.original,(self.folder/'app.py').read_bytes())

    def test_later_owner_edits_do_not_erase_delivery_history(self):
        delivery=self.completed();self.queue(delivery);self.tick();(self.folder/'app.py').write_text('later owner edit')
        status=delivery.status(self.core,self.caller,self.session,self.proposal)
        self.assertEqual('delivered',status['outcome']);self.assertFalse(status['source_current'])
        observed=self.service.observe(self.core,'owner',self.session,self.proposal)
        self.assertEqual('delivered',observed['source_delivery']);self.assertFalse(observed['source_current'])

    def test_crash_after_source_write_requires_reconciliation_and_never_replays(self):
        from skyra_coding import FileWorker
        delivery=self.completed();preview=delivery.preview(self.core,self.caller,self.session,self.proposal);receipt=self.queue(delivery,preview)
        original=FileWorker._report
        def interrupted(worker,task,operation,result):
            if operation=='deliver':raise OSError('Synthetic evidence admission interruption')
            return original(worker,task,operation,result)
        with patch.object(FileWorker,'_report',interrupted):
            with self.assertRaises(OSError):self.tick()
        self.assertIn(b'return 42',(self.folder/'app.py').read_bytes())
        self.assertEqual('running',delivery.status(self.core,self.caller,self.session,self.proposal)['state'])
        journal=self.worker.evidence_root/('delivery-'+receipt['task_id'])
        self.assertEqual(self.original,(journal/'before/app.py').read_bytes())
        self.assertEqual('delivered',json.loads((journal/'journal.json').read_text())['state'])
        self.now+=120;self.core.recover_expired('owner',self.project)
        status=delivery.status(self.core,self.caller,self.session,self.proposal)
        self.assertEqual('reconciliation_required',status['outcome']);self.assertIsNone(status['source_current'])
        self.assertIsNone(self.tick());self.assertEqual(receipt['task_id'],self.queue(delivery,preview)['task_id'])
        with self.assertRaises(Conflict):self.queue(delivery,preview,'f'*32)
        self.propose('42 # proposed after uncertain write','uncertain-continuation',before=42)
        with self.assertRaises(Conflict):self.review()

    def test_model_observes_delivery_receipt_without_starting_another_task(self):
        import test_proposal_review as fixture
        delivery=self.completed();self.queue(delivery);self.tick()
        count=self.core.db.execute('SELECT count(*) FROM tasks').fetchone()[0]
        def answer(context):
            result=context['investigation']['tool_results'][-1]['result']
            self.assertEqual('delivered',result['source_delivery']);self.assertTrue(result['source_current'])
            return fixture.fixture.action('answer',reply='Project-file delivery is recorded. Overall acceptance remains separate.')
        provider=fixture.fixture.Scripted(self.project,[fixture.fixture.action('verification',query=self.proposal),answer])
        runtime=fixture.ProjectConversation({'catalogue_test':provider});runtime.verification_observer=self.service.observe
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Check delivery.',request_id='observe-delivery')
        result=runtime.generate(self.core,'owner',turn)
        self.assertEqual('completed',result['state']);self.assertEqual(2,len(provider.calls))
        self.assertEqual(count,self.core.db.execute('SELECT count(*) FROM tasks').fetchone()[0])

    def test_model_cannot_call_a_pending_delivery_complete(self):
        import test_proposal_review as fixture
        delivery=self.completed();self.queue(delivery)
        provider=fixture.fixture.Scripted(self.project,[fixture.fixture.action('verification',query=self.proposal),fixture.fixture.action('answer',reply='I updated all project files and deployed everything.')])
        runtime=fixture.ProjectConversation({'catalogue_test':provider});runtime.verification_observer=self.service.observe
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Check source delivery.',request_id='observe-pending-source')
        result=runtime.generate(self.core,'owner',turn)
        self.assertIn('still pending',result['response']['reply']);self.assertNotIn('deployed everything',result['response']['reply'])
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())

    def test_changed_verified_snapshot_is_not_delivered_under_old_test_results(self):
        delivery=self.completed();preview=delivery.preview(self.core,self.caller,self.session,self.proposal);self.queue(delivery,preview)
        (self.workspace.root/'app.py').write_text('def answer():\n    return 99\n')
        self.assertEqual('failed',self.tick()['state']);self.assertEqual(self.original,(self.folder/'app.py').read_bytes())
        self.assertEqual('reconciliation_required',delivery.status(self.core,self.caller,self.session,self.proposal)['outcome'])

    def test_next_task_uses_confirmed_delivered_baseline_without_rebinding_or_reset(self):
        delivery=self.completed();first=self.queue(delivery);self.tick();first_proposal=self.proposal
        self.propose('42 # documented','next-delivered-task',before=42)
        review=self.review();self.assertEqual(first['task_id'],review['plan']['baseline_delivery_task_id'])
        self.assertEqual('private_revision',review['plan']['snapshot_kind'])
        self.confirm(review);done=self.finish();self.assertEqual('completed',done['state'])
        self.assertEqual([True,True],[check['passed'] for check in done['checks']])
        self.assertNotIn(b'documented',(self.folder/'app.py').read_bytes())
        self.queue(delivery);self.assertEqual('succeeded',self.tick()['state'])
        self.assertIn(b'documented',(self.folder/'app.py').read_bytes())
        self.assertIn(b'return 42',(self.workspace.root/'app.py').read_bytes())
        self.assertEqual(self.original,(self.workspace.baseline/'app.py').read_bytes())
        self.assertFalse(delivery.status(self.core,self.caller,self.session,first_proposal)['source_current'])
        self.assertEqual('delivered',delivery.status(self.core,self.caller,self.session,self.proposal)['outcome'])

    def test_unrelated_source_changes_cannot_be_adopted_as_delivered_baseline(self):
        delivery=self.completed();self.queue(delivery);self.tick()
        (self.folder/'test_app.py').write_text('unreviewed owner edit')
        self.propose('42 # do not adopt owner edits','outside-baseline',before=42)
        with self.assertRaises(Conflict):self.review()

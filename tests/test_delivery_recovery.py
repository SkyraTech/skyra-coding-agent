"""Real interrupted journal/source observations; recovery never writes project files."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import test_proposal_delivery as f
from skyra_coding_service.delivery_recovery import DeliveryRecovery
from jarvis_core import Conflict,Denied


class DeliveryRecoveryTests(unittest.TestCase):
    setUp=f.ProposalDeliveryTests.setUp
    setUpBase=f.ProposalDeliveryTests.setUpBase
    tearDown=f.ProposalDeliveryTests.tearDown
    review=f.ProposalDeliveryTests.review
    confirm=f.ProposalDeliveryTests.confirm
    finish=f.ProposalDeliveryTests.finish
    completed=f.ProposalDeliveryTests.completed
    queue=f.ProposalDeliveryTests.queue
    tick=f.ProposalDeliveryTests.tick
    propose=f.ProposalDeliveryTests.propose

    def attempt(self,baseline=False,terminal=False):
        from skyra_coding import FileWorker
        delivery=self.completed();receipt=self.queue(delivery);recovery=DeliveryRecovery(delivery)
        if baseline:
            with patch.object(self.worker,'perform',side_effect=RuntimeError('Synthetic before-write crash')):
                with self.assertRaises(RuntimeError):self.tick()
        elif terminal:
            import skyra_coding.delivery as writer
            original=writer.os.replace;state={'written':False,'interrupted':False}
            def replace(source,target):
                if Path(target)==self.folder/'app.py':
                    result=original(source,target);state['written']=True;return result
                if state['written'] and not state['interrupted'] and Path(target).name=='journal.json':
                    state['interrupted']=True;raise OSError('Synthetic post-write journal failure')
                return original(source,target)
            with patch.object(writer.os,'replace',replace):self.assertEqual('failed',self.tick()['state'])
        else:
            original=FileWorker._report
            def interrupted(worker,task,operation,result):
                if operation=='deliver':raise OSError('Synthetic after-write evidence crash')
                return original(worker,task,operation,result)
            with patch.object(FileWorker,'_report',interrupted):
                with self.assertRaises(OSError):self.tick()
        if not terminal:
            self.assertFalse(recovery.preview(self.core,self.caller,self.session,self.proposal)['available'])
            self.now+=120;self.core.recover_expired('owner',self.project)
        return delivery,recovery,receipt

    def accept(self,recovery,preview=None,request='e'*32):
        preview=preview or recovery.preview(self.core,self.caller,self.session,self.proposal)
        return recovery.confirm(self.core,self.caller,self.session,self.proposal,preview['sha256'],request,True)

    def test_tested_version_recovery_preserves_attempt_and_allows_confirmed_baseline_continuation(self):
        delivery,recovery,receipt=self.attempt();before=(self.folder/'app.py').read_bytes()
        preview=recovery.preview(self.core,self.caller,self.session,self.proposal)
        self.assertTrue(preview['available']);self.assertEqual('tested_version',preview['plan']['classification'])
        self.assertIsNotNone(preview['plan']['backup_sha256']);self.assertNotIn(str(self.folder),json.dumps(preview))
        done=self.accept(recovery,preview)
        self.assertEqual('interrupted',done['state']);self.assertEqual('delivered',done['outcome'])
        self.assertTrue(done['recovery']['current_matches']);self.assertEqual(before,(self.folder/'app.py').read_bytes())
        self.assertEqual(done,self.accept(recovery,preview));self.assertIsNone(self.tick())
        self.assertEqual(done,recovery.request(self.core,self.caller,self.session,self.proposal,'e'*32)['receipt'])
        original=self.proposal;self.propose('42 # recovered continuation','after-recovery',before=42)
        review=self.review();self.assertEqual(receipt['task_id'],review['plan']['baseline_delivery_task_id'])
        self.confirm(review);self.assertEqual('completed',self.finish()['state'])
        self.assertEqual('delivered',delivery.status(self.core,self.caller,self.session,original)['outcome'])

    def test_baseline_recovery_does_not_claim_delivery_or_retry(self):
        delivery,recovery,receipt=self.attempt(baseline=True)
        preview=recovery.preview(self.core,self.caller,self.session,self.proposal)
        self.assertEqual('baseline_version',preview['plan']['classification']);self.assertIsNone(preview['plan']['journal_sha256'])
        done=self.accept(recovery,preview);self.assertEqual('not_applied',done['outcome']);self.assertEqual([],done['written'])
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes());self.assertIsNone(self.tick())
        self.assertEqual('interrupted',self.core.task('owner',receipt['task_id'])['state'])
        self.assertEqual('not_applied',self.service.observe(self.core,'owner',self.session,self.proposal)['source_delivery'])

    def test_failed_attempt_can_be_resolved_without_overwriting_original_failure_evidence(self):
        delivery,recovery,receipt=self.attempt(terminal=True)
        old=self.core.task('owner',receipt['task_id']);preview=recovery.preview(self.core,self.caller,self.session,self.proposal)
        self.assertTrue(preview['available']);self.assertEqual('tested_version',preview['plan']['classification'])
        done=self.accept(recovery,preview)
        self.assertEqual('failed',done['state']);self.assertEqual('delivered',done['outcome'])
        task=self.core.task('owner',receipt['task_id']);self.assertEqual(old['evidence'],task['evidence'])
        self.assertEqual('failed',task['state']);self.assertIsNone(self.tick())

    def test_source_drift_invalidates_review_and_divergent_source_is_not_resolved(self):
        _,recovery,_=self.attempt();preview=recovery.preview(self.core,self.caller,self.session,self.proposal)
        (self.folder/'app.py').write_text('owner edit')
        with self.assertRaises(Conflict):self.accept(recovery,preview)
        self.assertEqual('source_diverged',recovery.preview(self.core,self.caller,self.session,self.proposal)['reason'])
        self.assertEqual('owner edit',(self.folder/'app.py').read_text())

    def test_changed_backup_or_journal_blocks_recovery(self):
        _,recovery,receipt=self.attempt();journal=self.worker.evidence_root/('delivery-'+receipt['task_id'])
        (journal/'before/app.py').write_text('untrusted backup')
        self.assertEqual('evidence_unavailable',recovery.preview(self.core,self.caller,self.session,self.proposal)['reason'])
        (journal/'before/app.py').write_bytes(self.original)
        value=json.loads((journal/'journal.json').read_text());value['task']='f'*32;(journal/'journal.json').write_text(json.dumps(value))
        self.assertEqual('evidence_unavailable',recovery.preview(self.core,self.caller,self.session,self.proposal)['reason'])

    def test_metadata_admission_rollback_withdrawal_and_read_only_policy_preserve_source(self):
        _,recovery,_=self.attempt();self.core.set_policy('owner',self.project,'read_only',['workspace:synthetic'])
        preview=recovery.preview(self.core,self.caller,self.session,self.proposal);source=(self.folder/'app.py').read_bytes()
        self.assertTrue(recovery.withdraw(self.core,self.caller,self.session,self.proposal,'f'*32)['withdrawn'])
        with self.assertRaises(Conflict):self.accept(recovery,preview,'f'*32)
        with self.assertRaises(Denied):recovery.confirm(self.core,self.caller,self.session,self.proposal,preview['sha256'],'e'*32,False)
        with patch.object(self.core,'append_message',side_effect=RuntimeError('Synthetic receipt failure')):
            with self.assertRaises(RuntimeError):self.accept(recovery,preview)
        self.assertIsNone(recovery.request(self.core,self.caller,self.session,self.proposal,'e'*32)['receipt'])
        done=self.accept(recovery,preview);self.assertEqual('delivered',done['outcome'])
        self.assertEqual(source,(self.folder/'app.py').read_bytes());self.assertEqual('read_only',self.core._owned('owner',self.project)['mode'])

    def test_later_source_edits_keep_historical_recovery_but_change_current_match(self):
        delivery,recovery,_=self.attempt();self.accept(recovery);(self.folder/'app.py').write_text('later owner edit')
        done=delivery.status(self.core,self.caller,self.session,self.proposal)
        self.assertEqual('delivered',done['outcome']);self.assertFalse(done['recovery']['current_matches']);self.assertFalse(done['source_current'])

    def test_a_recovered_attempt_cannot_replay_even_if_a_generic_retry_is_requested(self):
        _,recovery,receipt=self.attempt();self.accept(recovery);content=(self.folder/'app.py').read_bytes()
        self.core.reconcile('owner',receipt['task_id'],'retry',['Synthetic generic retry request'])
        with self.assertRaises(Conflict):self.tick()
        self.assertEqual(content,(self.folder/'app.py').read_bytes())

    def test_model_cannot_describe_a_baseline_recovery_as_completed_delivery(self):
        import test_proposal_review as fixture
        _,recovery,_=self.attempt(baseline=True);self.accept(recovery)
        count=self.core.db.execute('SELECT count(*) FROM tasks').fetchone()[0]
        provider=fixture.fixture.Scripted(self.project,[fixture.fixture.action('verification',query=self.proposal),fixture.fixture.action('answer',reply='All project files were updated and delivered successfully.')])
        runtime=fixture.ProjectConversation({'catalogue_test':provider});runtime.verification_observer=self.service.observe
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Check recovered source delivery.',request_id='observe-baseline-recovery')
        result=runtime.generate(self.core,'owner',turn)
        self.assertIn('not a completed delivery',result['response']['reply']);self.assertNotIn('delivered successfully',result['response']['reply'])
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes());self.assertEqual(count,self.core.db.execute('SELECT count(*) FROM tasks').fetchone()[0])

    def test_later_generation_continues_from_confirmed_baseline_without_calling_it_delivered(self):
        delivery=self.completed();self.queue(delivery);self.tick()
        self.propose('42 # pending source update','second-generation',before=42);self.confirm();self.finish()
        source_receipt=self.queue(delivery)
        with patch.object(self.worker,'perform',side_effect=RuntimeError('Synthetic before-write interruption')):
            with self.assertRaises(RuntimeError):self.tick()
        self.now+=120;self.core.recover_expired('owner',self.project)
        recovery=DeliveryRecovery(delivery);resolved=self.accept(recovery)
        self.assertEqual('not_applied',resolved['outcome']);second=self.proposal
        self.propose('42 # next task','third-generation',before=42);review=self.review()
        self.assertEqual(source_receipt['task_id'],review['plan']['baseline_delivery_task_id'])
        self.assertEqual(resolved['recovery']['id'],review['plan']['baseline_recovery_id'])
        self.confirm(review);self.assertEqual('completed',self.finish()['state'])
        self.queue(delivery);self.assertEqual('succeeded',self.tick()['state'])
        self.assertIn(b'next task',(self.folder/'app.py').read_bytes())
        self.assertEqual('not_applied',delivery.status(self.core,self.caller,self.session,second)['outcome'])

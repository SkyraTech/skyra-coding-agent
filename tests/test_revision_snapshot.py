"""Revised approved runs preserve failed snapshots and use a fresh original baseline."""
import json
import unittest
from unittest.mock import patch
import test_proposal_review as f
from skyra_coding_service.proposal_review import ProposalReview
from skyra_coding_service.revision_snapshot import destination,resolve
from jarvis_core import Conflict


class RevisionSnapshotTests(unittest.TestCase):
    setUp=f.ProposalReviewTests.setUp
    setUpBase=f.ProposalReviewTests.setUpBase
    tearDown=f.ProposalReviewTests.tearDown
    review=f.ProposalReviewTests.review
    confirm=f.ProposalReviewTests.confirm

    def propose(self,answer,request,before=41):
        def change(context):
            source=context['investigation']['tool_results'][-1]['result']
            return {**f.fixture.action('change',path='app.py'),'change':{'expected_sha256':source['sha256'],'before':f'return {before}','after':f'return {answer}'}}
        provider=f.fixture.Scripted(self.project,[f.fixture.action('read',path='app.py'),change,f.fixture.action('answer',reply='Proposed only.')])
        runtime=f.ProjectConversation({'catalogue_test':provider})
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Propose the next answer.',request_id=request)
        self.assertEqual('completed',runtime.generate(self.core,'owner',turn)['state'])
        records=[json.loads(r['content']) for r in self.core.messages('owner',self.session) if r['role']=='tool']
        self.proposal=[r['result']['proposal_id'] for r in records if r.get('action')=='change'][-1]
        return self.proposal

    def finish(self):
        for _ in range(4):
            self.now+=6;self.service.assignments.tick(self.core,'owner',self.project)
        return self.service.status(self.core,self.caller,self.session,self.proposal)

    def failed(self):
        self.propose(43,'first-failure');self.confirm();self.assertEqual('failed',self.finish()['state'])
        return self.proposal

    def test_revision_passes_without_resetting_old_snapshot_and_survives_service_restart(self):
        old=self.failed();self.propose(42,'correction');path=destination(self.worker,self.project,self.proposal)
        review=self.review();self.assertEqual('private_revision',review['plan']['snapshot_kind']);self.assertFalse(path.exists())
        receipt=self.confirm(review);workspace=resolve(self.worker,self.project,self.proposal,review['plan'])
        self.assertEqual(self.original,(workspace.root/'app.py').read_bytes())
        from skyra_coding import FileWorker as ExistingFileWorker
        restarted=ExistingFileWorker(self.worker.workspaces,self.worker.evidence_root,self.worker.sandbox,[{'project_id':self.project,'resource_id':'source:synthetic','workspace_resource':'workspace:synthetic','directory':str(self.folder)}])
        self.worker=f.FileWorker.adapt(restarted);self.service=ProposalReview(self.worker,self.credentials)
        done=self.finish();self.assertEqual('completed',done['state']);self.assertTrue(done['integrity_confirmed'])
        self.assertEqual([False,True],[row['passed'] for row in done['checks']])
        self.assertEqual(receipt['run_id'],done['run_id']);self.assertIn(b'return 42',(workspace.root/'app.py').read_bytes())
        self.assertIn(b'return 43',(self.workspace.root/'app.py').read_bytes())
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())
        self.assertEqual('failed',self.service.status(self.core,self.caller,self.session,old)['state'])
        self.assertEqual('not_requested',done['source_delivery'])
        with self.assertRaises(Conflict):self.worker.delivery.preview(self.core,'owner',done['run_id'],'source:synthetic',require_source_grant=False)

    def test_unknown_dirty_snapshot_or_drifted_previous_snapshot_is_not_reset(self):
        (self.workspace.root/'app.py').write_text('def answer():\n    return 99\n')
        with self.assertRaises(Conflict):self.review()
        (self.workspace.root/'app.py').write_bytes(self.original);self.failed();self.propose(42,'correction')
        review=self.review();(self.workspace.root/'app.py').write_text('def answer():\n    return 99\n')
        with self.assertRaises(Conflict):self.confirm(review)
        self.assertFalse(destination(self.worker,self.project,self.proposal).exists())

    def test_atomic_admission_failure_retains_clean_copy_and_same_intent_can_recover(self):
        self.failed();self.propose(42,'correction');review=self.review();path=destination(self.worker,self.project,self.proposal)
        with patch.object(self.core,'append_message',side_effect=RuntimeError('Synthetic admission failure')):
            with self.assertRaises(RuntimeError):self.confirm(review)
        self.assertTrue(path.is_dir());self.assertEqual(1,self.core.db.execute('SELECT count(*) FROM coding_runs').fetchone()[0])
        self.assertEqual(self.original,(path/'files/app.py').read_bytes())
        receipt=self.confirm(review);self.assertEqual(receipt,self.confirm(review))
        self.assertEqual('completed',self.finish()['state'])
        self.assertEqual(2,self.core.db.execute('SELECT count(*) FROM assignments').fetchone()[0])

    def test_tampered_revision_manifest_or_baseline_blocks_before_execution(self):
        self.failed();self.propose(42,'correction');review=self.review();self.confirm(review)
        workspace=resolve(self.worker,self.project,self.proposal,review['plan'])
        (workspace.baseline/'app.py').write_text('unreviewed baseline')
        with patch.object(self.worker.sandbox,'run') as execute:
            self.now+=6;self.service.assignments.tick(self.core,'owner',self.project);execute.assert_not_called()
        self.assertEqual(2,self.core.db.execute('SELECT count(*) FROM execution_attempts').fetchone()[0])
        with self.assertRaises(Conflict):self.service.status(self.core,self.caller,self.session,self.proposal)

    def test_active_revision_blocks_another_run_and_distinct_proposals_have_distinct_copies(self):
        self.failed();first=self.propose(42,'correction');self.confirm()
        self.propose(42,'second-correction')
        self.assertNotEqual(destination(self.worker,self.project,first),destination(self.worker,self.project,self.proposal))
        with self.assertRaises(Conflict):self.review()
        self.assertFalse(destination(self.worker,self.project,self.proposal).exists())

    def test_revision_retains_ask_policy_and_cancellation_preserves_both_copies(self):
        self.failed();self.core.set_policy('owner',self.project,'ask',['workspace:synthetic'])
        self.propose(42,'correction');review=self.review();self.confirm(review)
        self.now+=6;self.service.assignments.tick(self.core,'owner',self.project)
        status=self.service.status(self.core,self.caller,self.session,self.proposal)
        self.assertEqual('waiting_approval',status['run_state']);self.assertIsNotNone(status['approval'])
        self.assertEqual(2,self.core.db.execute('SELECT count(*) FROM execution_attempts').fetchone()[0])
        self.service.control(self.core,self.caller,self.session,self.proposal,'cancel')
        workspace=resolve(self.worker,self.project,self.proposal,review['plan'])
        self.assertEqual(self.original,(workspace.root/'app.py').read_bytes())
        self.assertIn(b'return 43',(self.workspace.root/'app.py').read_bytes())
        self.assertEqual(self.original,(self.folder/'app.py').read_bytes())

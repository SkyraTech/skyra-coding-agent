"""Completion guard observes current owned state without retrying document work."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
import test_project_chat  # Establish the same local runtime import paths.
from jarvis_core import Denied
from skyra_coding_service.document_outcome import incomplete_document_reply


class DocumentOutcomeTests(unittest.TestCase):
    def check(self, states, results):
        status=Mock(side_effect=lambda core,actor,chat,job:states[job])
        host=SimpleNamespace(documents=SimpleNamespace(status=status))
        reply=incomplete_document_reply(host,None,'owner','chat',results)
        return reply,status

    def result(self, **fields):return {'action':'document','result':fields}

    def test_current_state_overrides_stale_receipts_and_deduplicates_jobs(self):
        reply,status=self.check({'a':{'state':'failed','has_artifacts':False}},[
            self.result(job_id='a',state='completed'),self.result(job_id='a',state='running')])
        self.assertIn('1 failed',reply);self.assertEqual(1,status.call_count)
        status.assert_called_with(None,'owner','chat','a')

    def test_every_unresolved_state_blocks_completion(self):
        for state in ['queued','running','failed','cancelled','interrupted','unknown']:
            with self.subTest(state=state):
                reply,_=self.check({'a':{'state':state,'has_artifacts':True}},[self.result(job_id='a')])
                self.assertIn('not confirmed complete',reply)

    def test_completed_processing_requires_artifacts_but_is_not_a_quality_verdict(self):
        for artifacts in [False,None,'true']:
            reply,_=self.check({'a':{'state':'completed','has_artifacts':artifacts}},[self.result(job_id='a')])
            self.assertIsNotNone(reply)
        reply,_=self.check({'a':{'state':'completed','has_artifacts':True}},[self.result(job_id='a')])
        self.assertIsNone(reply)

    def test_revocation_or_missing_host_never_echoes_private_errors(self):
        host=SimpleNamespace(documents=SimpleNamespace(status=Mock(side_effect=Denied('PRIVATE_DATA'))))
        for value in [host,None]:
            reply=incomplete_document_reply(value,None,'owner','chat',[self.result(job_id='a')])
            self.assertIn('unavailable',reply);self.assertNotIn('PRIVATE',reply)

    def test_pending_source_and_uncertain_admission_are_not_completion(self):
        reply,status=self.check({'a':{'state':'running'}},[
            self.result(source_job_id='a',error_code='document_source_pending',error='PRIVATE'),
            self.result(error_code='document_admission_unconfirmed',error='PRIVATE')])
        self.assertIn('1 still processing',reply);self.assertIn('1 unconfirmed',reply)
        self.assertNotIn('PRIVATE',reply);self.assertEqual(1,status.call_count)

    def test_repaired_validation_error_does_not_poison_later_success(self):
        reply,_=self.check({'a':{'state':'completed','has_artifacts':True}},[
            self.result(error='Invalid spec'),self.result(job_id='a')])
        self.assertIsNone(reply)
        reply,_=self.check({},[self.result(error='PRIVATE')])
        self.assertIn('not fully verified',reply);self.assertNotIn('PRIVATE',reply)

    def test_ordinary_file_answers_do_not_trigger_document_checks(self):
        reply,status=self.check({},[{'action':'read','result':{'job_id':'foreign','error':'PRIVATE'}}])
        self.assertIsNone(reply);status.assert_not_called()


if __name__=='__main__':unittest.main()

"""Real SDK jobs plus deterministic queue, crash, privacy and cancellation races."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import os
import subprocess
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'packages/file-skills/src'))
from skyra_file_skills.document_agent import (Artifact, ArtifactHandle, DocumentAgent, DocumentAgentError,
    DocumentArtifactStore, DocumentResult, DocumentJobs, DocumentJobRequest)
from skyra_file_skills.document_agent.artifacts import digest
from skyra_file_skills.document_agent.job_journal import JobJournal, now
from skyra_file_skills.formats.word.author import create_word
from skyra_file_skills.formats.word.inspect import inspect_word

ACTOR = 'a' * 32
PROJECT = 'b' * 32
REVISION = 'c' * 64


def request(title='Synthetic job'):
    return DocumentJobRequest('create', spec={'schema_version': 1, 'title': title, 'blocks': []})


class ControlledAgent:
    def __init__(self, result):
        self.result = result
        self.release = threading.Event()
        self.entered = threading.Event()
        self.calls = []

    def create(self, spec):
        self.calls.append(spec)
        self.entered.set()
        if not self.release.wait(8):
            raise RuntimeError('Synthetic worker test deadline')
        return self.result


class DocumentJobTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = create_word({'schema_version': 1, 'title': 'Synthetic output', 'blocks': []})
        cls.result = DocumentResult('create', None, inspect_word(data), (Artifact('docx',
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document', data, digest(data)),), 'd' * 64)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.journal_root = self.root / 'jobs'; self.journal_root.mkdir()
        artifacts = self.root / 'artifacts'; artifacts.mkdir()
        self.grants = {(ACTOR, PROJECT): REVISION}
        self.store = DocumentArtifactStore(artifacts, lambda a, p: self.grants.get((a, p)))
        self.agent = ControlledAgent(self.result)
        self.runners = []

    def tearDown(self):
        self.agent.release.set()
        for runner in self.runners:
            runner.close()
        self.temp.cleanup()

    def runner(self, **options):
        runner = DocumentJobs(self.journal_root, options.pop('agent', self.agent), self.store, **options)
        self.runners.append(runner)
        return runner

    def settled(self, runner):
        end = time.monotonic() + 8
        while runner.diagnostics()['outstanding']:
            if time.monotonic() >= end:
                self.fail('Local job failed to drain within test deadline')
            threading.Event().wait(.01)

    def test_real_worker_create_read_edit_convert_jobs_and_restart(self):
        agent = DocumentAgent(sys.executable)
        runner = self.runner(agent=agent)
        runner.submit(ACTOR, PROJECT, '1' * 32, request('Real job pipeline'))
        self.settled(runner)
        record = runner.status(ACTOR, PROJECT, '1' * 32)
        self.assertEqual('completed', record['state'])
        data = self.store.read(ACTOR, PROJECT, ArtifactHandle(**record['artifact']), 'output.docx')
        runner.submit(ACTOR, PROJECT, '2' * 32, DocumentJobRequest('read', data, 'source.docx'))
        self.settled(runner)
        reference = runner.status(ACTOR, PROJECT, '2' * 32)
        self.assertIn(b'Real job pipeline', self.store.read(ACTOR, PROJECT, ArtifactHandle(**reference['artifact']), 'content.md'))
        change = {'expected_sha256': digest(data), 'changes': [{'locator': 'body/block/1',
                  'expected_text_sha256': digest(b'Real job pipeline'), 'runs': [{'text': 'Reviewed job output'}]}]}
        runner.submit(ACTOR, PROJECT, '3' * 32, DocumentJobRequest('edit', data, 'source.docx', change))
        self.settled(runner)
        edited = runner.status(ACTOR, PROJECT, '3' * 32)
        output = self.store.read(ACTOR, PROJECT, ArtifactHandle(**edited['artifact']), 'output.docx')
        runner.submit(ACTOR, PROJECT, '4' * 32, DocumentJobRequest('convert', output, 'edited.docx', target='json'))
        self.settled(runner)
        converted = runner.status(ACTOR, PROJECT, '4' * 32)
        self.assertEqual('completed', converted['state'])
        self.assertIn(b'Reviewed job output', self.store.read(ACTOR, PROJECT, ArtifactHandle(**converted['artifact']), 'content.json'))
        runner.close()
        restarted = self.runner(agent=agent)
        self.assertEqual(converted, restarted.status(ACTOR, PROJECT, '4' * 32))

    def test_duplicate_concurrent_submission_invokes_engine_once(self):
        runner = self.runner()
        with ThreadPoolExecutor(max_workers=2) as pool:
            records = list(pool.map(lambda _: runner.submit(ACTOR, PROJECT, '1' * 32, request()), range(2)))
        self.assertTrue(self.agent.entered.wait(2)); self.assertEqual(1, len(self.agent.calls))
        self.assertEqual(records[0]['request_sha256'], records[1]['request_sha256'])
        with self.assertRaises(DocumentAgentError): runner.submit(ACTOR, PROJECT, '1' * 32, request('Different request'))
        self.agent.release.set(); self.settled(runner)
        runner.submit(ACTOR, PROJECT, '1' * 32, request())
        self.assertEqual(1, len(self.agent.calls))

    def test_queued_stop_keeps_physical_capacity_and_never_runs(self):
        runner = self.runner(workers=1, capacity=2, per_actor=2)
        runner.submit(ACTOR, PROJECT, '1' * 32, request())
        self.assertTrue(self.agent.entered.wait(2))
        runner.submit(ACTOR, PROJECT, '2' * 32, request())
        stopped = runner.stop(ACTOR, PROJECT, '2' * 32)
        self.assertEqual(('cancelled', 'queued'), (stopped['state'], stopped['execution']))
        with self.assertRaises(DocumentAgentError): runner.submit(ACTOR, PROJECT, '3' * 32, request())
        self.assertEqual(2, runner.diagnostics()['outstanding'])
        self.agent.release.set(); self.settled(runner)
        self.assertEqual(1, len(self.agent.calls))
        self.assertEqual('finished', runner.status(ACTOR, PROJECT, '2' * 32)['execution'])

    def test_running_stop_withholds_late_result_and_is_idempotent(self):
        runner = self.runner()
        runner.submit(ACTOR, PROJECT, '1' * 32, request())
        self.assertTrue(self.agent.entered.wait(2))
        stopped = runner.stop(ACTOR, PROJECT, '1' * 32)
        self.assertEqual(('cancelled', 'running', None), (stopped['state'], stopped['execution'], stopped['artifact']))
        self.assertEqual(stopped, runner.stop(ACTOR, PROJECT, '1' * 32))
        self.agent.release.set(); self.settled(runner)
        self.assertEqual('cancelled', runner.status(ACTOR, PROJECT, '1' * 32)['state'])
        self.assertEqual([], list(self.store.root.rglob('manifest.json')))

    def test_two_owners_run_concurrently_and_per_owner_limit_is_independent(self):
        other = 'e' * 32; self.grants[(other, PROJECT)] = REVISION
        runner = self.runner(workers=2, capacity=2, per_actor=1)
        runner.submit(ACTOR, PROJECT, '1' * 32, request())
        with self.assertRaises(DocumentAgentError): runner.submit(ACTOR, PROJECT, '2' * 32, request())
        runner.submit(other, PROJECT, '3' * 32, request())
        end = time.monotonic() + 2
        while len(self.agent.calls) < 2 and time.monotonic() < end: threading.Event().wait(.01)
        self.assertEqual(2, len(self.agent.calls))
        with self.assertRaises(DocumentAgentError): runner.status(other, PROJECT, '1' * 32)
        with self.assertRaises(DocumentAgentError): runner.stop(other, PROJECT, '1' * 32)

    def test_restart_marks_unfinished_jobs_interrupted_without_replay(self):
        runner = self.runner()
        runner.close()
        timestamp = now()
        for index, state in enumerate(('queued', 'running', 'cancelled'), 1):
            record = {'schema_version': 1, 'job_id': str(index) * 32, 'actor': ACTOR, 'project': PROJECT,
                      'permission_revision': REVISION, 'operation': 'create', 'source_sha256': None,
                      'request_sha256': request().prepare()[2], 'state': state,
                      'execution': 'running' if state != 'queued' else 'queued', 'created_at': timestamp,
                      'updated_at': timestamp, 'artifact': None, 'failure': None}
            (self.journal_root / (record['job_id'] + '.json')).write_text(json.dumps(record))
        restarted = self.runner()
        for job_id in ('1' * 32, '2' * 32):
            record = restarted.status(ACTOR, PROJECT, job_id)
            self.assertEqual(('interrupted', 'unobserved', 'host_interrupted'), (record['state'], record['execution'], record['failure']))
        self.assertEqual('cancelled', restarted.status(ACTOR, PROJECT, '3' * 32)['state'])
        self.assertEqual('interrupted', restarted.submit(ACTOR, PROJECT, '1' * 32, request())['state'])
        self.assertEqual([], self.agent.calls)

    def test_second_host_cannot_recover_journal_while_work_is_still_draining(self):
        runner = self.runner()
        runner.submit(ACTOR, PROJECT, '1' * 32, request())
        self.assertTrue(self.agent.entered.wait(2))
        runner.close(wait=False)
        with self.assertRaises(DocumentAgentError): self.runner()
        self.agent.release.set(); self.settled(runner)
        restarted = self.runner()
        self.assertEqual('cancelled', restarted.status(ACTOR, PROJECT, '1' * 32)['state'])

    def test_input_mutation_does_not_change_queued_request_or_persist_private_text(self):
        runner = self.runner(workers=1, capacity=2, per_actor=2)
        runner.submit(ACTOR, PROJECT, '1' * 32, request())
        self.assertTrue(self.agent.entered.wait(2))
        pending = request('PRIVATE DOCUMENT CONTENT')
        runner.submit(ACTOR, PROJECT, '2' * 32, pending)
        pending.spec['title'] = 'Mutated caller input'
        self.agent.release.set(); self.settled(runner)
        self.assertEqual('PRIVATE DOCUMENT CONTENT', self.agent.calls[1]['title'])
        for path in self.journal_root.glob('*.json'):
            self.assertNotIn('PRIVATE DOCUMENT CONTENT', path.read_text())
            self.assertNotIn('Mutated caller input', path.read_text())

    def test_engine_failure_and_logging_failure_are_safe_and_independent(self):
        def failed_log(event): raise RuntimeError('PRIVATE LOG DETAIL')
        runner = self.runner(emit=failed_log)
        with patch.object(self.agent, 'create', side_effect=RuntimeError('PRIVATE ENGINE DETAIL')):
            runner.submit(ACTOR, PROJECT, '1' * 32, request())
            self.settled(runner)
        record = runner.status(ACTOR, PROJECT, '1' * 32)
        self.assertEqual(('failed', 'execution_failed'), (record['state'], record['failure']))
        self.assertNotIn('PRIVATE', json.dumps(record))
        self.agent.release.set()
        runner.submit(ACTOR, PROJECT, '2' * 32, request()); self.settled(runner)
        self.assertEqual('completed', runner.status(ACTOR, PROJECT, '2' * 32)['state'])
        self.assertGreater(runner.diagnostics()['logging_failures'], 0)

    def test_typed_renderer_failure_survives_restart_without_private_error_text(self):
        from skyra_file_skills.document_agent import NativeRenderError
        runner=self.runner()
        conversion=DocumentJobRequest('convert',data=self.result.artifacts[0].data,name='source.docx',target='pdf')
        with patch.object(self.agent,'convert',create=True,side_effect=NativeRenderError('renderer_conversion_timeout')):
            runner.submit(ACTOR,PROJECT,'1'*32,conversion);self.settled(runner)
        record=runner.status(ACTOR,PROJECT,'1'*32)
        self.assertEqual('renderer_conversion_timeout',record['failure'])
        runner.close(wait=True)
        restored=self.runner()
        self.assertEqual(record,restored.status(ACTOR,PROJECT,'1'*32))
        self.assertEqual('failed',record['state']);self.assertIsNone(record['artifact'])
        with self.assertRaises(ValueError):NativeRenderError('PRIVATE_PATH_OR_ERROR')

    def test_untyped_and_forged_renderer_errors_remain_generic(self):
        from skyra_file_skills.document_agent import NativeRenderError
        runner=self.runner()
        forged=NativeRenderError('renderer_process_failed');forged.code='PRIVATE_DETAIL'
        for index,error in enumerate([RuntimeError('renderer_conversion_timeout PRIVATE_DETAIL'),forged,NativeRenderError('renderer_conversion_timeout')],1):
            with patch.object(self.agent,'create',side_effect=error):
                runner.submit(ACTOR,PROJECT,str(index)*32,request());self.settled(runner)
            record=runner.status(ACTOR,PROJECT,str(index)*32)
            self.assertEqual('execution_failed',record['failure'])
            self.assertNotIn('PRIVATE',json.dumps(record))

    def test_mid_execution_revocation_cannot_publish_or_disclose_result(self):
        runner = self.runner()
        runner.submit(ACTOR, PROJECT, '1' * 32, request())
        self.assertTrue(self.agent.entered.wait(2))
        self.grants[(ACTOR, PROJECT)] = 'e' * 64
        self.agent.release.set(); self.settled(runner)
        with self.assertRaises(DocumentAgentError): runner.status(ACTOR, PROJECT, '1' * 32)
        record = runner.journal.read('1' * 32)
        self.assertEqual('permission_changed', record['failure'])
        self.assertEqual([], list(self.store.root.rglob('manifest.json')))

    def test_cancel_during_publication_cannot_return_a_completed_handle(self):
        runner = self.runner()
        publish = self.store.put
        def stop_after_publish(*args, **kwargs):
            handle = publish(*args, **kwargs)
            runner.stop(ACTOR, PROJECT, '1' * 32)
            return handle
        self.agent.release.set()
        with patch.object(self.store, 'put', side_effect=stop_after_publish):
            runner.submit(ACTOR, PROJECT, '1' * 32, request()); self.settled(runner)
        record = runner.status(ACTOR, PROJECT, '1' * 32)
        self.assertEqual(('cancelled', None), (record['state'], record['artifact']))

    def test_corrupt_journal_is_not_silently_replaced_or_replayed(self):
        path = self.journal_root / ('1' * 32 + '.json'); path.write_bytes(b'{corrupt')
        with self.assertRaises(DocumentAgentError): self.runner()
        self.assertEqual(b'{corrupt', path.read_bytes())
        self.assertEqual([], self.agent.calls)

    def test_journal_fault_blocks_new_work_and_never_claims_completion(self):
        runner = self.runner()
        with patch.object(runner.journal, 'write', side_effect=OSError('PRIVATE DISK DETAIL')):
            with self.assertRaises(DocumentAgentError): runner.submit(ACTOR, PROJECT, '1' * 32, request())
        self.assertTrue(runner.diagnostics()['journal_faulted'])
        with self.assertRaises(DocumentAgentError): runner.submit(ACTOR, PROJECT, '2' * 32, request())
        self.assertEqual([], self.agent.calls)

    def test_failed_completion_write_is_unknown_until_restart_not_success(self):
        runner = self.runner()
        write = runner.journal.write
        def fail_completion(record, **options):
            if record['state'] == 'completed': raise OSError('Synthetic completion write failure')
            return write(record, **options)
        self.agent.release.set()
        with patch.object(runner.journal, 'write', side_effect=fail_completion):
            runner.submit(ACTOR, PROJECT, '1' * 32, request()); self.settled(runner)
        self.assertTrue(runner.diagnostics()['journal_faulted'])
        with self.assertRaises(DocumentAgentError): runner.status(ACTOR, PROJECT, '1' * 32)
        runner.close()
        restarted = self.runner()
        self.assertEqual('interrupted', restarted.status(ACTOR, PROJECT, '1' * 32)['state'])

    def test_publication_failure_has_a_safe_category_and_no_completed_handle(self):
        runner = self.runner(); self.agent.release.set()
        with patch.object(self.store, 'put', side_effect=RuntimeError('PRIVATE PUBLICATION DETAIL')):
            runner.submit(ACTOR, PROJECT, '1' * 32, request()); self.settled(runner)
        record = runner.status(ACTOR, PROJECT, '1' * 32)
        self.assertEqual(('failed', 'publication_failed', None), (record['state'], record['failure'], record['artifact']))
        self.assertNotIn('PRIVATE', json.dumps(record))

    def test_log_events_are_metadata_only(self):
        events = []; runner = self.runner(emit=events.append); self.agent.release.set()
        runner.submit(ACTOR, PROJECT, '1' * 32, request('PRIVATE DOCUMENT CONTENT')); self.settled(runner)
        self.assertTrue(events)
        for event in events:
            self.assertEqual({'job_id', 'actor', 'project', 'operation', 'state', 'execution', 'failure'}, set(event))
            self.assertNotIn('PRIVATE', json.dumps(event))

    def test_actual_abrupt_host_exit_releases_lock_and_does_not_replay(self):
        code = '''
import os,sys,threading,time
from pathlib import Path
from skyra_file_skills.document_agent import DocumentArtifactStore,DocumentJobs,DocumentJobRequest
root=Path(sys.argv[1])
class Block:
    def create(self,spec):
        (root/'test-started').write_bytes(b'1')
        threading.Event().wait(30)
store=DocumentArtifactStore(root/'artifacts',lambda a,p:'c'*64)
runner=DocumentJobs(root/'jobs',Block(),store)
runner.submit('a'*32,'b'*32,'1'*32,DocumentJobRequest('create',spec={'schema_version':1,'title':'Synthetic crash check','blocks':[]}))
deadline=time.monotonic()+30
while time.monotonic()<deadline and not (root/'exit-request').exists():
 threading.Event().wait(.02)
os._exit(23)  # Abruptly exit the actual lock owner, not a Windows venv launcher.
'''
        process = subprocess.Popen([sys.executable, '-I', '-c', code, str(self.root)], stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            deadline = time.monotonic() + 6
            path = self.root / 'test-started'
            observed = False
            while time.monotonic() < deadline and process.poll() is None:
                if path.exists():
                    observed = True; break
                threading.Event().wait(.02)
            self.assertTrue(observed, 'Synthetic child must reach persisted running state')
        finally:
            if process.poll() is None:
                (self.root/'exit-request').write_bytes(b'1')
            try:process.wait(timeout=10)
            finally:
                if process.poll() is None:
                    process.terminate();process.wait(timeout=5)
        self.assertEqual(23,process.returncode)
        restarted = self.runner()
        self.assertEqual('interrupted', restarted.status(ACTOR, PROJECT, '1' * 32)['state'])
        self.assertEqual([], self.agent.calls)

    def test_retention_cap_and_invalid_requests_do_not_dispatch(self):
        runner = self.runner(max_records=1)
        for invalid in (DocumentJobRequest('shell'), DocumentJobRequest('create', spec={'bad': float('nan')}),
                        DocumentJobRequest('read', b'x', '../source.docx'), DocumentJobRequest('convert', b'x', 'source.docx', target=[]),
                        DocumentJobRequest('create', spec={'huge': 'x' * 1_700_001})):
            with self.assertRaises(DocumentAgentError): runner.submit(ACTOR, PROJECT, 'f' * 32, invalid)
        self.agent.release.set(); runner.submit(ACTOR, PROJECT, '1' * 32, request()); self.settled(runner)
        with self.assertRaises(DocumentAgentError): runner.submit(ACTOR, PROJECT, '2' * 32, request())
        self.assertEqual(1, len(self.agent.calls))

    def test_journal_and_artifact_roots_cannot_overlap(self):
        nested = self.store.root / 'nested-jobs'; nested.mkdir()
        for root in (self.store.root, nested, self.root):
            with self.assertRaises(DocumentAgentError): DocumentJobs(root, self.agent, self.store)

    def test_context_manager_closes_admission_and_releases_journal(self):
        with self.runner() as runner:
            self.agent.release.set(); runner.submit(ACTOR, PROJECT, '1' * 32, request()); self.settled(runner)
        with self.assertRaises(DocumentAgentError): runner.submit(ACTOR, PROJECT, '2' * 32, request())
        restarted = self.runner()
        self.assertEqual('completed', restarted.status(ACTOR, PROJECT, '1' * 32)['state'])

    def test_hard_linked_journal_record_is_unavailable(self):
        runner = self.runner(); self.agent.release.set()
        runner.submit(ACTOR, PROJECT, '1' * 32, request()); self.settled(runner)
        os.link(self.journal_root / ('1' * 32 + '.json'), self.root / 'record-alias')
        with self.assertRaises(DocumentAgentError): runner.status(ACTOR, PROJECT, '1' * 32)

    def test_semantically_inconsistent_records_are_rejected(self):
        runner = self.runner(); self.agent.release.set()
        runner.submit(ACTOR, PROJECT, '1' * 32, request()); self.settled(runner)
        record = runner.status(ACTOR, PROJECT, '1' * 32)
        for changes in ({'schema_version': True}, {'state': 'running'}, {'source_sha256': 'e' * 64},
                        {'artifact': None}, {'state': 'failed', 'artifact': None, 'failure': 'host_interrupted'}):
            with self.assertRaises(DocumentAgentError): JobJournal.validate({**record, **changes}, record['job_id'])


if __name__ == '__main__': unittest.main()

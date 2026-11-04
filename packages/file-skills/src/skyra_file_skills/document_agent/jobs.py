"""Bounded host-owned document execution. Stop withholds late results, not an OS kill."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
import json
from pathlib import Path
import threading

from .artifacts import DocumentArtifactStore, ID, HASH, digest, encoded
from .client import DocumentAgentError
from .job_journal import JobJournal, OPERATIONS, now
from .storage_paths import storage_path


@dataclass(frozen=True)
class DocumentJobRequest:
    operation: str
    data: bytes | None = None
    name: str | None = None
    spec: dict | None = None
    target: str | None = None

    def prepare(self):
        if not isinstance(self.operation, str) or self.operation not in OPERATIONS:
            raise DocumentAgentError('Unsupported document job operation')
        if self.operation == 'create':
            if self.data is not None or self.name is not None or not isinstance(self.spec, dict) or self.target is not None:
                raise DocumentAgentError('Invalid document creation job')
        else:
            if not isinstance(self.data, bytes) or not 1 <= len(self.data) <= 1_048_576 or not isinstance(self.name, str) or not 1 <= len(self.name) <= 160 or Path(self.name).suffix.lower() != '.docx' or any(ord(c) < 32 or c in '/\\:<>"|?*' for c in self.name):
                raise DocumentAgentError('Invalid document job input')
            if (self.operation == 'edit') != isinstance(self.spec, dict) or (self.operation != 'edit' and self.spec is not None):
                raise DocumentAgentError('Invalid document edit specification')
            if self.operation == 'convert':
                if not isinstance(self.target, str) or self.target not in {'md', 'json', 'pdf'}:
                    raise DocumentAgentError('Unsupported document conversion job')
            elif self.target is not None:
                raise DocumentAgentError('Invalid document job target')
        try:
            raw_spec = encoded(self.spec)
            if len(raw_spec) > 1_700_000:
                raise ValueError()
            spec = json.loads(raw_spec)  # Detach mutable caller-owned specifications.
            if self.operation == 'create':
                from ..formats.word.author import validate_create_spec
                validate_create_spec(spec)
            source = digest(self.data) if self.data is not None else None
            fingerprint = digest(encoded({'schema_version': 1, 'job_policy': 'document-job-v1', 'operation': self.operation,
                                          'source_sha256': source, 'name': self.name, 'spec_sha256': digest(raw_spec), 'target': self.target}))
            return replace(self, spec=spec), source, fingerprint
        except (ValueError, TypeError, RecursionError):
            raise DocumentAgentError('Invalid or oversized document job request') from None


class DocumentJobs:
    """One locked journal, one bounded pool; no automatic restart replay.

    The trusted host supplies its engine, artifact store and optional metadata log
    callback. Do not expose the constructor or injected dependencies to a model.
    """

    def __init__(self, journal_root, agent, artifacts, *, workers=2, capacity=8, per_actor=4, max_records=1000, emit=None):
        if (not isinstance(artifacts, DocumentArtifactStore) or type(workers) is not int or not 1 <= workers <= 4
                or type(capacity) is not int or not workers <= capacity <= 32 or type(per_actor) is not int or not 1 <= per_actor <= capacity
                or (emit is not None and not callable(emit))):
            raise DocumentAgentError('Invalid document job configuration')
        journal_path = storage_path(journal_root)
        if not journal_path.is_absolute() or journal_path.resolve().is_relative_to(artifacts.root) or artifacts.root.is_relative_to(journal_path.resolve()):
            raise DocumentAgentError('Document job and artifact roots must be separate')
        self.agent, self.artifacts, self.emit = agent, artifacts, emit
        self.capacity, self.per_actor = capacity, per_actor
        self.mutex = threading.RLock()
        self.active = {}
        self.closed = False
        self.faulted = False
        self.log_failures = 0
        self.journal = JobJournal(journal_root, max_records=max_records)
        try:
            for record in self.journal.records():
                if record['execution'] in {'queued', 'running'}:
                    if record['state'] != 'cancelled':
                        record.update(state='interrupted', failure='host_interrupted')
                    record.update(execution='unobserved', updated_at=now())
                    self.journal.write(record)
                    self._emit(record)
            self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix='skyra-document')
        except Exception:
            self.journal.close()
            raise DocumentAgentError('Document job recovery unavailable') from None

    def _revision(self, actor, project):
        if any(not isinstance(value, str) or not ID.fullmatch(value) for value in (actor, project)):
            raise DocumentAgentError('Invalid document job scope')
        try:
            revision = self.artifacts.authorize(actor, project)
        except Exception:
            raise DocumentAgentError('Document job access unavailable') from None
        if not isinstance(revision, str) or not HASH.fullmatch(revision):
            raise DocumentAgentError('Document job access unavailable')
        return revision

    def _owned(self, actor, project, job_id):
        revision = self._revision(actor, project)
        record = self.journal.read(job_id)
        if (record['actor'], record['project'], record['permission_revision']) != (actor, project, revision):
            raise DocumentAgentError('Document job unavailable')
        return record

    def _save(self, record, **changes):
        record = {**record, **changes, 'updated_at': now()}
        try:
            self.journal.write(record)
        except Exception:
            self.faulted = True
            raise DocumentAgentError('Document journal unavailable') from None
        return record

    def _emit(self, record):
        if self.emit is not None:
            try:
                self.emit({key: record[key] for key in ('job_id', 'actor', 'project', 'operation', 'state', 'execution', 'failure')})
            except Exception:
                self.log_failures += 1

    def submit(self, actor, project, job_id, request):
        if not isinstance(job_id, str) or not ID.fullmatch(job_id) or not isinstance(request, DocumentJobRequest):
            raise DocumentAgentError('Invalid document job submission')
        request, source, fingerprint = request.prepare()
        with self.mutex:
            if self.closed or self.faulted:
                raise DocumentAgentError('Document jobs unavailable')
            revision = self._revision(actor, project)
            path = self.journal.root / (job_id + '.json')
            if path.exists():
                record = self._owned(actor, project, job_id)
                if record['request_sha256'] != fingerprint:
                    raise DocumentAgentError('Document job identity conflict')
                if self._revision(actor, project) != revision:
                    raise DocumentAgentError('Document job permission changed')
                return record
            if len(self.active) >= self.capacity or sum(item[0] == actor for item in self.active.values()) >= self.per_actor:
                raise DocumentAgentError('Document job capacity reached')
            timestamp = now()
            record = {'schema_version': 1, 'job_id': job_id, 'actor': actor, 'project': project, 'permission_revision': revision,
                      'operation': request.operation, 'source_sha256': source, 'request_sha256': fingerprint,
                      'state': 'queued', 'execution': 'queued', 'created_at': timestamp, 'updated_at': timestamp,
                      'artifact': None, 'failure': None}
            if self.journal.count >= self.journal.max_records:
                raise DocumentAgentError('Document journal retention limit reached')
            try:
                self.journal.write(record, new=True)
            except Exception:
                self.faulted = True
                raise DocumentAgentError('Document journal unavailable') from None
            self.active[job_id] = (actor, threading.Event())
            self._emit(record)
            try:
                self.pool.submit(self._run, job_id, request)
            except Exception:
                del self.active[job_id]
                record = self._save(record, state='failed', execution='finished', failure='submission_failed')
                self._emit(record)
            return record

    def status(self, actor, project, job_id):
        with self.mutex:
            if self.faulted:
                raise DocumentAgentError('Document journal unavailable')
            record = self._owned(actor, project, job_id)
            if self._revision(actor, project) != record['permission_revision']:
                raise DocumentAgentError('Document job permission changed')
            return record

    def stop(self, actor, project, job_id):
        with self.mutex:
            if self.faulted:
                raise DocumentAgentError('Document journal unavailable')
            record = self._owned(actor, project, job_id)
            if record['state'] in {'queued', 'running'}:
                if job_id in self.active:
                    self.active[job_id][1].set()
                record = self._save(record, state='cancelled')
                self._emit(record)
            return record

    def _call(self, request):
        if request.operation == 'create':
            return self.agent.create(request.spec)
        if request.operation == 'edit':
            return self.agent.edit(request.data, request.name, request.spec)
        if request.operation == 'convert':
            return self.agent.convert(request.data, request.name, request.target)
        return getattr(self.agent, request.operation)(request.data, request.name)

    def _run(self, job_id, request):
        stage = 'execution_failed'
        try:
            with self.mutex:
                record = self.journal.read(job_id)
                if self.active[job_id][1].is_set() or self.faulted:
                    return
                stage = 'permission_changed'
                if self._revision(record['actor'], record['project']) != record['permission_revision']:
                    raise DocumentAgentError('Document job permission changed')
                record = self._save(record, state='running', execution='running')
                self._emit(record)
            stage = 'execution_failed'
            result = self._call(request)
            if result.operation != request.operation:
                raise DocumentAgentError('Document job result operation changed')
            with self.mutex:
                if self.active[job_id][1].is_set() or self.faulted:
                    return
                stage = 'permission_changed'
                if self._revision(record['actor'], record['project']) != record['permission_revision']:
                    raise DocumentAgentError('Document job permission changed')
            stage = 'publication_failed'
            handle = self.artifacts.put(record['actor'], record['project'], result, original=request.data)
            with self.mutex:
                if self.active[job_id][1].is_set() or self.faulted:
                    return
                stage = 'permission_changed'
                if self._revision(record['actor'], record['project']) != record['permission_revision']:
                    raise DocumentAgentError('Document job permission changed')
                record = self._save(record, state='completed', execution='finished', artifact={'bundle_id': handle.bundle_id, 'manifest_sha256': handle.manifest_sha256})
                self._emit(record)
        except Exception as error:
            from .render_errors import NativeRenderError,RENDER_FAILURES
            if stage == 'execution_failed' and request.operation in {'convert','render'} and isinstance(error,NativeRenderError) and type(error.code) is str and error.code in RENDER_FAILURES:
                stage=error.code
            with self.mutex:
                if not self.faulted:
                    try:
                        record = self.journal.read(job_id)
                        if record['state'] in {'queued', 'running'}:
                            record = self._save(record, state='failed', execution='finished', failure=stage)
                            self._emit(record)
                    except Exception:
                        self.faulted = True
        finally:
            with self.mutex:
                try:
                    if not self.faulted:
                        record = self.journal.read(job_id)
                        if record['state'] == 'cancelled' and record['execution'] != 'finished':
                            record = self._save(record, execution='finished')
                            self._emit(record)
                except Exception:
                    self.faulted = True
                self.active.pop(job_id, None)
                if self.closed and not self.active:
                    self.journal.close()

    def diagnostics(self):
        with self.mutex:
            return {'outstanding': len(self.active), 'capacity': self.capacity, 'closed': self.closed,
                    'journal_faulted': self.faulted, 'logging_failures': self.log_failures}

    def close(self, *, wait=True):
        with self.mutex:
            self.closed = True
            for job_id, (_, stop) in self.active.items():
                stop.set()
                if not self.faulted:
                    try:
                        record = self.journal.read(job_id)
                        if record['state'] in {'queued', 'running'}:
                            record = self._save(record, state='cancelled')
                            self._emit(record)
                    except Exception:
                        self.faulted = True
            if not self.active:
                self.journal.close()
        # Never Future.cancel(): stopped queued items must retain their physical
        # capacity until the executor actually drains them.
        self.pool.shutdown(wait=wait, cancel_futures=False)

    def __enter__(self):
        return self

    def __exit__(self, exception_type, exception, traceback):
        self.close()

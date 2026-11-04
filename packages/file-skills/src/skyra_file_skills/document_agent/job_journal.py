"""Single-writer, bounded local document-job metadata journal; never stores input."""
from datetime import datetime, timezone
import json
import os
import stat
import uuid

from ..readers import LocalFiles, FileReadError, identity, linked
from .artifacts import ID, HASH, encoded
from .client import DocumentAgentError
from .storage_paths import storage_path
from .render_errors import RENDER_FAILURES

STATES = {'queued', 'running', 'completed', 'cancelled', 'failed', 'interrupted'}
FAILURES = {None, 'execution_failed', 'publication_failed', 'permission_changed', 'host_interrupted', 'submission_failed'} | RENDER_FAILURES
OPERATIONS = {'inspect', 'read', 'create', 'edit', 'convert', 'render'}
FIELDS = {'schema_version', 'job_id', 'actor', 'project', 'permission_revision', 'operation', 'source_sha256',
          'request_sha256', 'state', 'execution', 'created_at', 'updated_at', 'artifact', 'failure'}


def now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


class JobJournal:
    """Own one dedicated existing root. Keep its process lock until work drains."""

    def __init__(self, root, *, max_records=1000):
        root = storage_path(root)
        if type(max_records) is not int or not 1 <= max_records <= 10_000:
            raise DocumentAgentError('Invalid document job journal configuration')
        self.lock = None
        try:
            reader = LocalFiles(root)
            self.root, self.root_id = reader.root, reader.root_id
            self.max_records = max_records
            path = self.root / '.document-jobs.lock'
            if path.exists():
                info = path.lstat()
                if linked(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise DocumentAgentError('Job journal lock unavailable')
            self.lock = path.open('a+b')
            info = os.fstat(self.lock.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or identity(info) != identity(path.lstat()):
                raise DocumentAgentError('Job journal lock changed')
            if not info.st_size:
                self.lock.write(b'0'); self.lock.flush()
            self.lock.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.count = 0
        except (OSError, FileReadError, DocumentAgentError):
            if self.lock is not None:
                self.lock.close(); self.lock = None
            raise DocumentAgentError('Document job journal unavailable or already owned') from None

    def _root(self):
        reader = LocalFiles(self.root)
        if reader.root_id != self.root_id:
            raise DocumentAgentError('Document job journal identity changed')

    @staticmethod
    def validate(record, job_id):
        try:
            if not isinstance(record, dict) or set(record) != FIELDS or type(record['schema_version']) is not int or record['schema_version'] != 1 or record['job_id'] != job_id:
                raise ValueError()
            if any(not isinstance(record[key], str) or not ID.fullmatch(record[key]) for key in ('job_id', 'actor', 'project')):
                raise ValueError()
            if any(not isinstance(record[key], str) or not HASH.fullmatch(record[key]) for key in ('permission_revision', 'request_sha256')):
                raise ValueError()
            if record['source_sha256'] is not None and (not isinstance(record['source_sha256'], str) or not HASH.fullmatch(record['source_sha256'])):
                raise ValueError()
            if record['operation'] not in OPERATIONS or record['state'] not in STATES or record['execution'] not in {'queued', 'running', 'finished', 'unobserved'} or record['failure'] not in FAILURES:
                raise ValueError()
            if (record['operation'] == 'create') != (record['source_sha256'] is None):
                raise ValueError()
            for key in ('created_at', 'updated_at'):
                if not isinstance(record[key], str) or len(record[key]) != 32 or datetime.fromisoformat(record[key]).utcoffset().total_seconds() != 0:
                    raise ValueError()
            if record['updated_at'] < record['created_at']:
                raise ValueError()
            artifact = record['artifact']
            if record['state'] == 'completed':
                if record['execution'] != 'finished' or record['failure'] is not None or not isinstance(artifact, dict) or set(artifact) != {'bundle_id', 'manifest_sha256'} or not isinstance(artifact['bundle_id'], str) or not ID.fullmatch(artifact['bundle_id']) or not isinstance(artifact['manifest_sha256'], str) or not HASH.fullmatch(artifact['manifest_sha256']):
                    raise ValueError()
            elif artifact is not None:
                raise ValueError()
            if record['state'] in {'queued', 'running'} and (record['execution'] != record['state'] or record['failure'] is not None):
                raise ValueError()
            if record['state'] == 'failed' and (record['execution'] != 'finished' or record['failure'] not in ({'execution_failed', 'publication_failed', 'permission_changed', 'submission_failed'} | RENDER_FAILURES)):
                raise ValueError()
            if record['failure'] in RENDER_FAILURES and record['operation'] not in {'convert','render'}:
                raise ValueError()
            if record['state'] == 'interrupted' and (record['execution'] != 'unobserved' or record['failure'] != 'host_interrupted'):
                raise ValueError()
            if record['state'] == 'cancelled' and record['failure'] is not None:
                raise ValueError()
        except (ValueError, TypeError, KeyError, AttributeError):
            raise DocumentAgentError('Document job record unavailable') from None

    def read(self, job_id):
        if not isinstance(job_id, str) or not ID.fullmatch(job_id):
            raise DocumentAgentError('Invalid document job identity')
        try:
            self._root()
            path = self.root / (job_id + '.json')
            before = path.lstat()
            if linked(before) or not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or not 1 <= before.st_size <= 8192:
                raise DocumentAgentError('Document job record unavailable')
            with path.open('rb') as stream:
                opened = os.fstat(stream.fileno())
                raw = stream.read(8193)
                after = os.fstat(stream.fileno())
            self._root()
            if len(raw) > 8192 or identity(before) != identity(opened) or identity(opened) != identity(after) or identity(after) != identity(path.lstat()):
                raise DocumentAgentError('Document job record changed')
            record = json.loads(raw)
            self.validate(record, job_id)
            return record
        except (OSError, FileReadError, ValueError, RecursionError):
            raise DocumentAgentError('Document job record unavailable') from None

    def records(self):
        """Bound discovery, including orphan temp files; never silently skip corruption."""
        try:
            self._root()
            jobs = []
            seen = 0
            for path in self.root.iterdir():
                if path.name == '.document-jobs.lock':
                    continue
                seen += 1
                if seen > self.max_records:
                    raise DocumentAgentError('Document journal retention limit reached')
                if path.name.endswith('.json') and ID.fullmatch(path.stem):
                    jobs.append(self.read(path.stem))
                elif '.pending-' not in path.name:
                    raise DocumentAgentError('Unknown document journal entry')
            self.count = seen
            return jobs
        except (OSError, FileReadError):
            raise DocumentAgentError('Document journal unavailable') from None

    def write(self, record, *, new=False):
        self.validate(record, record.get('job_id'))
        temporary = None
        try:
            if self.lock is None:
                raise DocumentAgentError('Document journal is closed')
            self._root()
            path = self.root / (record['job_id'] + '.json')
            if new:
                if self.count >= self.max_records or path.exists():
                    raise DocumentAgentError('Document journal capacity or identity conflict')
            else:
                self.read(record['job_id'])
            raw = encoded(record)
            if len(raw) > 8192:
                raise DocumentAgentError('Document job record limit exceeded')
            temporary = self.root / (record['job_id'] + '.pending-' + uuid.uuid4().hex)
            with temporary.open('xb') as stream:
                stream.write(raw); stream.flush(); os.fsync(stream.fileno())
            self._root()
            os.replace(temporary, path)
            if new:
                self.count += 1
        except (OSError, FileReadError):
            raise DocumentAgentError('Document journal write unavailable') from None

    def close(self):
        if self.lock is not None:
            self.lock.close(); self.lock = None

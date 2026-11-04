"""Canonical conversation references over host-owned document jobs.

The host supplies permission checking and the SDK principal mapping. No model may
construct this adapter or select those dependencies. This is not a route installer.
"""
import hashlib
import json
import base64
import threading
import time
from collections import OrderedDict

from jarvis_core import Conflict, Denied
from jarvis_core.store import encode
from skyra_file_skills.document_agent import DocumentJobs, DocumentJobRequest, ArtifactHandle, DocumentAgentError
from skyra_file_skills.document_agent.mcp_binding import DocumentBinding
from .attachments import ID


class DocumentAdmissionUnavailable(Conflict):
    """A recorded admission cannot be confirmed; never restart it implicitly."""


class ConversationDocuments:
    def __init__(self, jobs, principal, authorize):
        if not isinstance(jobs, DocumentJobs) or not callable(principal) or not callable(authorize):
            raise ValueError('Invalid conversation document host')
        self.jobs, self.principal, self.authorize = jobs, principal, authorize
        self._downloads = OrderedDict()
        self._download_lock = threading.RLock()

    def clear_downloads(self):
        with self._download_lock:
            self._downloads.clear()

    def _download_bytes(self, owner, project, record, name):
        # Cache only hash-verified immutable bytes, never a path/file handle or
        # permission decision. Every chunk still goes through live _owned/_scope.
        key = (owner, project, record['job_id'], record['artifact']['manifest_sha256'], name)
        with self._download_lock:
            now = time.monotonic()
            for expired in [key for key, (at, _) in self._downloads.items() if now - at > 30]:
                del self._downloads[expired]
            if key in self._downloads:
                self._downloads.move_to_end(key)
                return self._downloads[key][1]
            data = self.jobs.artifacts.read(owner, project, ArtifactHandle(**record['artifact']), name)
            while self._downloads and (len(self._downloads) >= 4 or sum(len(item[1]) for item in self._downloads.values()) + len(data) > 64_000_000):
                self._downloads.popitem(last=False)
            self._downloads[key] = (now, data)
            return data

    def _scope(self, core, actor, conversation, operation):
        project = core.conversation_project(actor, conversation)
        if self.authorize(actor, project, conversation, operation) is not True:
            raise Denied('Document operation unavailable')
        owner = self.principal(actor, conversation)
        if not isinstance(owner, str) or not ID.fullmatch(owner):
            raise Denied('Document principal unavailable')
        return owner, project

    @staticmethod
    def _request(job):
        return 'document-job:' + job

    def _owned(self, core, actor, conversation, job, operation):
        owner, project = self._scope(core, actor, conversation, operation)
        if not isinstance(job, str) or not ID.fullmatch(job):
            raise ValueError('Invalid document job')
        row = core.db.execute('SELECT role,content FROM messages WHERE conversation=? AND request_id=?',
                              (conversation, self._request(job))).fetchone()
        if row is None or row['role'] != 'tool':
            raise Denied('Conversation document job unavailable')
        intent = json.loads(row['content'])
        if intent.get('kind') != 'coding.document_requested' or intent.get('job_id') != job:
            raise Denied('Conversation document reference unavailable')
        record = self.jobs.status(owner, project, job)
        if record['request_sha256'] != intent['request_sha256']:
            raise Conflict('Document request identity changed')
        if self._scope(core, actor, conversation, operation) != (owner, project):
            raise Denied('Document principal changed')
        return owner, project, record

    def submit(self, core, actor, conversation, request_id, request, *, turn_id=None):
        if core.db.in_transaction:
            raise Conflict('Document admission requires committed chat state')
        if not isinstance(request_id, str) or not ID.fullmatch(request_id) or not isinstance(request, DocumentJobRequest):
            raise ValueError('Invalid conversation document request')
        request, _, fingerprint = request.prepare()
        owner, project = self._scope(core, actor, conversation, request.operation)
        job = hashlib.sha256(encode(['document-chat-v1', conversation, request_id]).encode()).hexdigest()[:32]
        # Persist admission before dispatch. Failed admission never launches work;
        # an interrupted admission is not silently replayed by restart recovery.
        intent = {'kind': 'coding.document_requested', 'job_id': job, 'operation': request.operation,
                  'request_sha256': fingerprint}
        if turn_id is not None:
            turn = core.model_turn(actor, turn_id)
            if turn['conversation'] != conversation or turn['state'] != 'generating':
                raise Conflict('Document turn is not running')
            intent['turn_id'] = turn_id
        prior=core.db.execute('SELECT id FROM messages WHERE conversation=? AND request_id=?',
                              (conversation,self._request(job))).fetchone()
        core.append_message(actor, conversation, 'tool', encode(intent), self._request(job))
        if self._scope(core, actor, conversation, request.operation) != (owner, project):
            raise Denied('Document principal changed')
        if prior is not None:
            # A recorded admission with no journal outcome is unknown, not a
            # license to restart it. Existing failed/cancelled jobs stay terminal.
            try:record=self.jobs.status(owner,project,job)
            except DocumentAgentError:
                raise DocumentAdmissionUnavailable('Existing document admission unavailable; no work restarted') from None
            if record['request_sha256']!=fingerprint:
                raise Conflict('Document request identity changed')
        else:
            record = self.jobs.submit(owner, project, job, request)
        return DocumentBinding.projection(record)

    def status(self, core, actor, conversation, job):
        _, _, record = self._owned(core, actor, conversation, job, 'status')
        return DocumentBinding.projection(record)

    @staticmethod
    def history_event(record):
        return {'kind': 'coding.document_status', **DocumentBinding.projection(record)}

    def record_status(self, core, actor, conversation, job):
        """Host polling may persist each observed transition once, never fake it."""
        _, _, record = self._owned(core, actor, conversation, job, 'status')
        result = DocumentBinding.projection(record)
        event = self.history_event(record)
        # Execution may still be running after Stop; keep that distinction.
        key = 'document-status:' + job + ':' + result['state'] + ':' + result['execution']
        core.append_message(actor, conversation, 'tool', encode(event), key)
        return result

    def stop(self, core, actor, conversation, job):
        owner, project, _ = self._owned(core, actor, conversation, job, 'stop')
        return DocumentBinding.projection(self.jobs.stop(owner, project, job))

    def artifacts(self, core, actor, conversation, job):
        owner, project, record = self._owned(core, actor, conversation, job, 'artifacts')
        if record['state'] != 'completed' or record['artifact'] is None:
            raise Denied('Completed conversation document unavailable')
        manifest = self.jobs.artifacts.describe(owner, project, ArtifactHandle(**record['artifact']))
        # Handles and filesystem locations remain private to the host.
        if self._scope(core, actor, conversation, 'artifacts') != (owner, project):
            raise Denied('Document principal changed')
        return {'job_id': job, 'files': [{'name': name, **entry} for name, entry in manifest['files'].items()],
                'render_verified': False}

    def content_chunk(self, core, actor, conversation, job, name, offset=0, limit=32768):
        """Host download bridge only; never register binary data as a model tool."""
        if not isinstance(name, str) or type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 32768:
            raise ValueError('Invalid document download range')
        owner, project, record = self._owned(core, actor, conversation, job, 'download')
        if record['state'] != 'completed' or record['artifact'] is None:
            raise Denied('Completed conversation document unavailable')
        data = self._download_bytes(owner, project, record, name)
        if offset > len(data):
            raise ValueError('Document download offset unavailable')
        if self._scope(core, actor, conversation, 'download') != (owner, project):
            raise Denied('Document principal changed')
        chunk = data[offset:offset + limit]
        return {'job_id': job, 'name': name, 'offset': offset, 'next_offset': offset + len(chunk),
                'size_bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
                'data': base64.b64encode(chunk).decode('ascii'), 'complete': offset + len(chunk) == len(data)}

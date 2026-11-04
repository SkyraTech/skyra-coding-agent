"""Local application-owned document workers, scoped by canonical project policy.

No new permission database: policy versions are monotonic in Core.set_policy.
Host-owned bundles never overwrite project files. Ask mode does not grant authoring.
"""
from contextlib import closing, asynccontextmanager
import hashlib
import threading
import time
import json
from pathlib import Path

from jarvis_core import Core, Denied, Conflict
from jarvis_core.store import encode
from skyra_file_skills import LocalFiles
from skyra_file_skills.document_agent import DocumentAgent, DocumentArtifactStore, DocumentJobs
from .document_chats import ConversationDocuments
from .document_inputs import _workspace
from .document_api import install_document_routes


class DocumentHost:
    def __init__(self, database, root, python, *, agent=None, renderer=None):
        self.database = database
        self.turn_lock = threading.RLock()
        self._changes = threading.Condition()
        self._change_version = 0
        self.closed = False
        root = Path(root)
        LocalFiles(root)  # Existing trusted private host directory, no linked ancestors.
        for name in ('document-artifacts', 'document-jobs'):
            (root / name).mkdir(mode=0o700, exist_ok=True)
            LocalFiles(root / name)
        store = DocumentArtifactStore(root / 'document-artifacts', self.revision)
        self.jobs = DocumentJobs(root / 'document-jobs', agent or DocumentAgent(python, renderer=renderer), store)
        # Conversation UUIDs are globally unique canonical scope IDs, not user input
        # identity assertions. ConversationDocuments verifies actual owner first.
        self.documents = ConversationDocuments(self.jobs, lambda actor, conversation: conversation, self.authorize)
        self.jobs.emit = self._record_event
        # Recovery runs before this adapter exists. Persist recovered state only;
        # journal recovery never repeats document execution.
        try:
            self._reconcile_history()
        except Exception:
            self.jobs.close(wait=False)
            raise

    def _reconcile_history(self):
        # One read connection for the journal, rather than reopening multiple Core
        # connections for every already-recorded historical completion. Missing or
        # changed observations still take the full authenticated callback path.
        with closing(Core(self.database)) as core:
            for record in self.jobs.journal.records():
                key = 'document-status:' + record['job_id'] + ':' + record['state'] + ':' + record['execution']
                row = core.db.execute('SELECT role,content FROM messages WHERE conversation=? AND request_id=?',
                                      (record['actor'], key)).fetchone()
                expected = encode(self.documents.history_event(record))
                if row is not None and row['role'] == 'tool' and row['content'] == expected:
                    continue
                self.jobs._emit(record)

    def _record_event(self, event):
        try:
            with closing(Core(self.database)) as core:
                row = core.db.execute('SELECT owner FROM projects WHERE id=?', (event['project'],)).fetchone()
                if row is None:
                    raise Denied('Document project unavailable')
                self.documents.record_status(core, row['owner'], event['actor'], event['job_id'])
        finally:
            self._wake_waiters()

    def _wake_waiters(self):
        with self._changes:
            self._change_version += 1
            self._changes.notify_all()

    def _policy(self, core, actor, conversation):
        project, _, identity = _workspace(core, actor, conversation)
        policy = core._owned(actor, project)
        return project, policy, identity

    def revision(self, conversation, project):
        """SDK callbacks re-open Core per worker thread; no shared SQLite handle."""
        with closing(Core(self.database)) as core:
            row = core.db.execute('SELECT owner FROM projects WHERE id=?', (project,)).fetchone()
            if row is None:
                return None
            current, policy, identity = self._policy(core, row['owner'], conversation)
            if current != project:
                return None
            return hashlib.sha256(encode(['document-host-v1', row['owner'], conversation, project,
                                         policy['version'], policy['mode'], identity]).encode()).hexdigest()

    def authorize(self, actor, project, conversation, operation):
        with closing(Core(self.database)) as core:
            current, policy, _ = self._policy(core, actor, conversation)
            if current != project:
                raise Denied('Document project unavailable')
            if operation in {'inspect', 'read', 'status', 'artifacts', 'download', 'stop'}:
                return True
            # Full permission permits private document output, not deployment or
            # source replacement. Ask/read-only cannot silently become authoring.
            return operation in {'create', 'edit', 'convert', 'render'} and policy['mode'] == 'full'

    def check_turn(self, core, actor, data):
        current = core.model_turn(actor, data['id'])
        if self.closed or current['conversation'] != data['conversation'] or current['state'] != 'generating':
            raise Conflict('Document chat execution interrupted')

    def submit_turn(self, core, actor, data, request_id, request):
        # Serialize admission with dispatcher Stop, not with document execution.
        with self.turn_lock:
            self.check_turn(core, actor, data)
            result = self.documents.submit(core, actor, data['conversation'], request_id, request, turn_id=data['id'])
            try:
                self.check_turn(core, actor, data)
            except Conflict:
                self.documents.stop(core, actor, data['conversation'], result['job_id'])
                raise
            return result

    def wait_source(self, core, actor, data, job, *, seconds=300):
        """Wait without model calls or a database transaction; Stop stays responsive."""
        if core.db.in_transaction:
            raise Conflict('Document dependency cannot wait inside a database transaction')
        if type(seconds) not in (int, float) or not 0 <= seconds <= 300:
            raise ValueError('Invalid document dependency deadline')
        deadline = time.monotonic() + seconds
        waiting = False
        while True:
            with self._changes:
                observed = self._change_version
            self.check_turn(core, actor, data)
            record = self.documents.status(core, actor, data['conversation'], job)
            if record['state'] not in {'queued', 'running'}:
                if waiting:
                    self._dependency_event(core, actor, data, job, 'ready' if record['state'] == 'completed' else 'source_terminal')
                return record
            if not waiting:
                self._dependency_event(core, actor, data, job, 'waiting')
                waiting = True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._dependency_event(core, actor, data, job, 'deadline')
                return record
            # Completion/Stop wakes immediately. A bounded fallback covers external
            # controller interruptions even if a metadata callback was unavailable.
            with self._changes:
                if observed == self._change_version:
                    self._changes.wait(min(1.0, remaining))

    def _dependency_event(self, core, actor, data, job, phase):
        with self.turn_lock:
            self.check_turn(core, actor, data)
            event = {'kind': 'coding.document_dependency', 'turn_id': data['id'], 'job_id': job, 'phase': phase}
            core.append_message(actor, data['conversation'], 'tool', encode(event),
                                'document-dependency:' + data['id'] + ':' + job + ':' + phase)

    def cancel_turn(self, actor, turn_id):
        """Only jobs admitted by this turn, never prior or foreign chat work."""
        with self.turn_lock, closing(Core(self.database)) as core:
            turn = core.model_turn(actor, turn_id)
            if turn['state'] != 'interrupted':
                return {'cancelled': 0, 'unavailable': 0}
            rows = core.db.execute("SELECT content FROM messages WHERE conversation=? AND role='tool' AND json_extract(CASE WHEN json_valid(content) THEN content ELSE '{}' END,'$.kind')='coding.document_requested' AND json_extract(CASE WHEN json_valid(content) THEN content ELSE '{}' END,'$.turn_id')=? LIMIT 4", (turn['conversation'], turn_id)).fetchall()
            result = {'cancelled': 0, 'unavailable': 0}
            for row in rows:
                try:
                    job = json.loads(row['content'])['job_id']
                    status = self.documents.stop(core, actor, turn['conversation'], job)
                    result['cancelled'] += int(status['state'] == 'cancelled')
                except (Denied, ValueError, OSError):
                    # Already-revoked/missing output stays unavailable, not replayed.
                    result['unavailable'] += 1
            self._wake_waiters()
            return result

    def close(self):
        with self.turn_lock:
            self.closed = True
            self._wake_waiters()
            self.documents.clear_downloads()
            self.jobs.close(wait=False)


def install_document_host(app, database, root, python, *, renderer=None):
    host = DocumentHost(database, root, python, renderer=renderer)
    try:
        install_document_routes(app, database, host.documents)
        previous = app.router.lifespan_context
        @asynccontextmanager
        async def lifespan(application):
            try:
                async with previous(application) as state:
                    yield state
            finally:
                host.close()
        app.router.lifespan_context = lifespan
        app.state.document_host = host
        return host
    except Exception:
        host.close()
        raise

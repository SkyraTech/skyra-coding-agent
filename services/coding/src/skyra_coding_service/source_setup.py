"""Reviewed non-executing source/test preparation using the canonical snapshot engine."""
import hashlib
import json
from pathlib import Path
import threading

from jarvis_core.store import Conflict, Denied
from .canonical import encode
from .workspaces import _directory


class SourceSetup:
    def __init__(self, root):
        self.root = Path(root)
        self.lock = threading.RLock()

    def _binding(self, core, caller, project):
        if caller.role != 'controller': raise Denied('Owner controller required')
        core._owned(caller.actor, project)
        row = core.db.execute('SELECT directory,identity FROM coding_workspaces WHERE project=?', (project,)).fetchone()
        if row is None: raise Denied('Review and register a project folder first')
        try: directory, identity = _directory(row['directory'])
        except (ValueError, OSError) as exc: raise Conflict('Registered folder is unavailable') from exc
        if encode(identity) != row['identity']: raise Conflict('Registered folder identity changed')
        from skyra_coding.admission import ProjectAdmission
        from skyra_coding.scaffold import _parent
        # Private host state only, never a directory chosen by the renderer.
        _parent(self.root.parent)
        target = self.root.resolve()
        if target == directory or target.is_relative_to(directory) or directory.is_relative_to(target):
            raise Conflict('Snapshot state must be outside the source project')
        self.root.mkdir(exist_ok=True)
        admission = ProjectAdmission({'project-' + project: directory}, self.root)
        return admission, identity

    def _name(self, project, request_id):
        if type(request_id) is not str or not 1 <= len(request_id) <= 200:
            raise ValueError('Stable bounded preparation identity required')
        return 's-' + hashlib.sha256(encode([project, request_id]).encode()).hexdigest()[:40]

    def preview(self, core, caller, project, files, protected_paths, request_id):
        admission, identity = self._binding(core, caller, project)
        if (type(files) is not list or not 1 <= len(files) <= 20 or len(set(files)) != len(files)
                or type(protected_paths) is not list or not protected_paths
                or len(set(protected_paths)) != len(protected_paths) or not set(protected_paths) <= set(files)):
            raise ValueError('Select 1..20 unique files including protected tests')
        for path in files:
            if any(part.casefold() in {'.aws', '.ssh', '.codex', 'auth.json', 'connection.json'} for part in path.split('/')):
                raise ValueError('Private application credentials cannot be selected')
        selection = admission.preview('project-' + project, self._name(project, request_id), files)
        plan = {'version': 1, 'project_id': project, 'request_id': request_id,
                'name': selection['plan']['name'], 'directory': selection['plan']['source_directory'],
                'directory_identity': identity, 'files': files, 'protected_paths': protected_paths,
                'input_hashes': selection['plan']['input_hashes'], 'admission_sha256': selection['sha256'],
                'execution_enabled': False, 'provider_calls': False, 'policy_changes': False}
        return {'plan': plan, 'sha256': hashlib.sha256(encode(plan).encode()).hexdigest()}

    def prepare(self, core, caller, project, files, protected_paths, request_id, expected_sha256):
        with self.lock:
            with core.transaction():
                self._binding(core, caller, project)
                old = core.db.execute('SELECT * FROM coding_source_preparations WHERE project=? AND request_id=?', (project, request_id)).fetchone()
                if old:
                    if old['state'] == 'withdrawn': raise Conflict('Source preparation was withdrawn')
                    if old['digest'] != expected_sha256: raise Conflict('Preparation identity reused with another review')
                    previous = json.loads(old['config'])
                    if (hashlib.sha256(encode(previous).encode()).hexdigest() != old['digest']
                            or previous['name'] != self._name(project, request_id)):
                        raise Conflict('Source preparation record integrity changed')
                    if old['state'] == 'prepared' or (self.root / previous['name']).exists():
                        return self.status(core, caller, project, request_id)
                review = self.preview(core, caller, project, files, protected_paths, request_id)
                if review['sha256'] != expected_sha256: raise Conflict('Review current selected source and tests')
                if core.db.execute('SELECT count(*) FROM coding_source_preparations WHERE project=?', (project,)).fetchone()[0] >= 100:
                    raise Conflict('Source preparation history capacity reached')
                if old is None:
                    core.db.execute('INSERT INTO coding_source_preparations VALUES(?,?,?,?,?,?)',
                                    (project, request_id, expected_sha256, encode(review['plan']), 'preparing', core.clock()))
                    core._event(project, 'coding_source.requested', request_id)
            # Durable intent precedes filesystem side effects. Partial output is retained.
            admission, _ = self._binding(core, caller, project)
            admission.materialize('project-' + project, review['plan']['name'], files,
                                  expected_sha256=review['plan']['admission_sha256'])
            return self.status(core, caller, project, request_id)

    def status(self, core, caller, project, request_id):
        admission, _ = self._binding(core, caller, project)
        self._name(project, request_id)
        row = core.db.execute('SELECT * FROM coding_source_preparations WHERE project=? AND request_id=?', (project, request_id)).fetchone()
        if row is None: return {'preparation': None}
        plan = json.loads(row['config'])
        if row['state'] == 'withdrawn': return {'preparation': {'state': 'withdrawn', 'request_id': request_id, 'execution_enabled': False}}
        if (hashlib.sha256(encode(plan).encode()).hexdigest() != row['digest'] or plan['project_id'] != project
                or plan['request_id'] != request_id or plan['name'] != self._name(project, request_id)):
            raise Conflict('Source preparation record integrity changed')
        state, intact, current = row['state'], False, False
        activated = core.db.execute("SELECT 1 FROM coding_source_activations WHERE project=? AND preparation=? AND state='registered'", (project, request_id)).fetchone() is not None
        working_changes = 0
        try:
            _, workspace = admission.binding(plan['name'], plan['admission_sha256'])
            changes = workspace.diff()['changes']; working_changes = len(changes)
            protected_intact = all(workspace.read(p)['sha256'] == plan['input_hashes'][p] for p in plan['protected_paths'])
            intact = not changes or (activated and protected_intact)
            current = admission.preview('project-' + project, plan['name'], plan['files'])['sha256'] == plan['admission_sha256']
        except (ValueError, OSError, KeyError): pass
        if state == 'preparing' and intact and current:
            with core.transaction():
                changed = core.db.execute("UPDATE coding_source_preparations SET state='prepared' WHERE project=? AND request_id=? AND state='preparing'", (project, request_id)).rowcount
                if changed: core._event(project, 'coding_source.prepared', request_id)
            state = 'prepared'
        return {'preparation': {'state': state, 'request_id': request_id, 'review_sha256': row['digest'],
                'plan': plan, 'snapshot_intact': bool(intact), 'source_current': bool(current),
                'activated': activated, 'working_changes': working_changes,
                'reconciliation_required': not intact or not current or state != 'prepared', 'execution_enabled': False}}

    def withdraw(self, core, caller, project, request_id, expected_sha256):
        with self.lock, core.transaction():
            self._binding(core, caller, project)
            self._name(project, request_id)
            row = core.db.execute('SELECT digest FROM coding_source_preparations WHERE project=? AND request_id=?', (project, request_id)).fetchone()
            if row is None:
                core.db.execute('INSERT INTO coding_source_preparations VALUES(?,?,?,?,?,?)', (project, request_id, expected_sha256, '{}', 'withdrawn', core.clock()))
                core._event(project, 'coding_source.withdrawn', request_id)
            elif row['digest'] != expected_sha256: raise Conflict('Preparation review differs')
            return self.status(core, caller, project, request_id)

    def history(self, core, caller, project):
        self._binding(core, caller, project)
        return {'preparations': [dict(row) for row in core.db.execute('SELECT request_id,state,created FROM coding_source_preparations WHERE project=? ORDER BY created DESC,rowid DESC LIMIT 20', (project,))]}

"""Controller-reviewed handoff to the canonical snapshot workflow and assignment runner."""
from dataclasses import asdict
import hashlib
import json
import os
import re
import threading

# Primary Coding Agent errors, responses, and skills (explicit standalone imports)
from .canonical import encode
from .code_proposal import prepare
from .responses import parse_object
from skyra_file_skills import LocalFiles
from .workspaces import _directory

# Legacy Jarvis compatibility boundary (targeting solely ModuleNotFoundError for standalone decoupling)
try:
    from jarvis_core import Conflict, Denied
except ModuleNotFoundError as e:
    if e.name is None or (e.name != "jarvis_core" and not e.name.startswith("jarvis_core.")):
        raise
    from .errors import Conflict, Denied
from .errors import Denied as CodingDenied, Conflict as CodingConflict

ID = re.compile(r'^[a-f0-9]{32}$')


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def _is_store(target):
    if target is None:
        return False
    from .store.coding_store import CodingStore
    return isinstance(target, CodingStore) or hasattr(target, "create_proposal_review")


class ProposalReview:
    def __init__(self, worker=None, credentials=(), store=None):
        self.worker = worker
        self.credentials = tuple(credentials)
        self.store = store
        self.lock = threading.RLock()
        if worker is not None:
            try:
                from skyra_coding.workflow import CodingWorkflow
                from jarvis_core.assignments import Assignments
                self.workflow = CodingWorkflow(worker)
                self.assignments = Assignments(self.workflow)
            except ModuleNotFoundError:
                self.workflow = None
                self.assignments = None
        else:
            self.workflow = None
            self.assignments = None

    def _resolve_backend(self, core):
        if core is not None:
            return core
        if self.store is not None:
            return self.store
        raise ValueError("No storage backend provided")

    def _load(self, core, caller, chat, proposal, *, verification=False):
        backend = self._resolve_backend(core)
        is_store = _is_store(backend)
        if caller is None or not hasattr(caller, 'role') or not hasattr(caller, 'actor'):
            raise (CodingDenied if is_store else Denied)('Controller review required')
        caller_token = getattr(caller, 'token_sha256', None) or getattr(caller, 'fingerprint', None)
        if not caller_token or not isinstance(caller_token, str) or len(caller_token) != 64:
            raise (CodingDenied if is_store else Denied)('Controller review required')
        if caller.role != 'controller':
            from .goal_verification_policy import VerificationAuthority, validate
            if not verification or not isinstance(caller, VerificationAuthority):
                raise (CodingDenied if is_store else Denied)('Controller review required')
            if not is_store:
                validate(self.worker, backend, caller.actor, chat, proposal, caller.reference)
        if is_store:
            return self._owned_proposal_store(backend, caller.actor, chat, proposal)
        return self._owned_proposal(backend, caller.actor, chat, proposal)

    def _owned_proposal_store(self, store, actor, chat, proposal):
        if not all(isinstance(v, str) and ID.fullmatch(v) for v in [chat, proposal]):
            raise ValueError('Invalid proposal reference')
        project = store.conversation_project(actor, chat)
        p = store.get_code_proposal(actor, chat, proposal)
        if p is None:
            raise CodingDenied('Canonical chat proposal unavailable')
        if p.get('state') == 'withdrawn':
            raise CodingConflict('Cannot review withdrawn proposal')
        if p.get('state') == 'superseded':
            raise CodingConflict('Cannot review superseded proposal')
        if p.get('state') != 'proposed':
            raise CodingConflict(f"Proposal is in invalid state for review: {p.get('state')}")

        turn = store.get_model_turn(actor, p['turn_id'])
        if turn['conversation'] != chat:
            raise CodingConflict('Associated model turn conversation mismatch')
        if turn['project'] != project:
            raise CodingConflict('Associated model turn project mismatch')
        if turn['state'] != 'completed':
            raise CodingConflict(f"Cannot review proposal from turn in state '{turn['state']}'; turn must be 'completed'")

        binding = store.db.execute('SELECT directory, identity FROM coding_workspaces WHERE project=?', (project,)).fetchone()
        if binding is None:
            raise CodingConflict('Workspace binding changed')
        if turn.get('context') and isinstance(turn['context'], dict) and 'workspace_identity' in turn['context']:
            if binding['identity'] != turn['context'].get('workspace_identity'):
                raise CodingConflict('Workspace binding changed')
        root, identity = _directory(binding['directory'])
        if encode(identity) != binding['identity']:
            raise CodingConflict('Workspace identity changed')
        return project, None, p, root

    def _owned_proposal(self, core, actor, chat, proposal):
        if not all(isinstance(v, str) and ID.fullmatch(v) for v in [chat, proposal]):
            raise ValueError('Invalid proposal reference')
        project = core.conversation_project(actor, chat)
        rows = core.db.execute("""SELECT id,content FROM messages WHERE conversation=? AND role='tool' AND length(content)<=16000
            AND CASE WHEN json_valid(content) THEN json_extract(content,'$.kind')='coding.investigation_result'
            AND json_extract(content,'$.action')='change' AND json_extract(content,'$.result.proposal_id')=? ELSE 0 END
            ORDER BY id DESC LIMIT 2""", (chat, proposal)).fetchall()
        found = []
        for row in rows:
            try:
                record = parse_object(row['content'], 16000)
                p = record.get('result')
                if not isinstance(p, dict):
                    continue
                if record.get('kind') != 'coding.investigation_result' or record.get('action') != 'change' or p.get('proposal_id') != proposal:
                    continue
                turn = core.model_turn(actor, p['turn_id'])
                if record['turn_id'] != turn['id'] or turn['conversation'] != chat or turn['state'] != 'completed' or p['state'] != 'proposed' or p['applied'] is not False or p['tests_run'] is not False:
                    continue
                identity = {key: p[key] for key in ['turn_id', 'path', 'source_sha256', 'proposed_sha256', 'before', 'after']}
                if digest(identity)[:32] != proposal:
                    continue
                found.append((row, p, turn))
            except (ValueError, KeyError, TypeError, RecursionError):
                continue
        if len(found) != 1:
            raise Denied('Canonical chat proposal unavailable')
        row, p, turn = found[0]
        binding = core.db.execute('SELECT directory,identity FROM coding_workspaces WHERE project=?', (project,)).fetchone()
        if binding is None or binding['identity'] != turn['context'].get('workspace_identity'):
            raise Conflict('Workspace binding changed')
        root, identity = _directory(binding['directory'])
        if encode(identity) != binding['identity']:
            raise Conflict('Workspace identity changed')
        return project, row, p, root

    def _receipt(self, core, chat, proposal):
        backend = self._resolve_backend(core)
        if _is_store(backend):
            row = backend.db.execute(
                "SELECT * FROM coding_proposal_reviews WHERE conversation=? AND proposal_id=? ORDER BY created DESC, rowid DESC LIMIT 1",
                (chat, proposal),
            ).fetchone()
            if row is None:
                return None
            return backend._format_proposal_review(row)
        row = backend.db.execute('SELECT content FROM messages WHERE conversation=? AND request_id=?', (chat, 'change-review:' + proposal)).fetchone()
        if row is None:
            return None
        value = parse_object(row['content'], 16000)
        if value.get('kind') != 'coding.change_approved' or value.get('proposal_id') != proposal:
            raise Conflict('Approval record changed')
        return value

    def _eligible(self, core, caller, project):
        for c in self.credentials:
            if c.role == 'worker' and c.actor == caller.actor:
                if project in getattr(c, 'projects', ()):
                    return True
                if hasattr(core, 'db'):
                    try:
                        if core.db.execute("SELECT 1 FROM coding_source_activations WHERE project=? AND owner=? AND worker=? AND state='registered'", (project, caller.actor, c.token_sha256)).fetchone():
                            return True
                    except Exception:
                        pass
        return False

    def _revision_parent(self, core, caller, project, resource, workspace):
        rows = core.db.execute("""SELECT m.conversation,m.content FROM messages m JOIN conversations c ON c.id=m.conversation
            WHERE c.project=? AND m.role='tool' AND length(m.content)<=16000
            AND CASE WHEN json_valid(m.content) THEN json_extract(m.content,'$.kind')='coding.change_approved'
            AND json_extract(m.content,'$.plan.resource')=? AND json_extract(m.content,'$.plan.workspace_sha256')=? ELSE 0 END
            ORDER BY m.id DESC LIMIT 1""", (project, resource, digest(str(workspace.directory)))).fetchall()
        if not rows:
            raise Conflict('Changed snapshot has no reviewed terminal baseline')
        receipt = parse_object(rows[0]['content'], 16000)
        chat = rows[0]['conversation']
        proposal = receipt['proposal_id']
        status = self.observe(core, caller.actor, chat, proposal)
        run = self.workflow.get(core, caller.actor, status['run_id'])
        if status['state'] not in {'failed', 'completed'} or run['state'] not in {'failed', 'ready_for_review'} or not status['integrity_confirmed'] or not status['checks'] or not all(c['cleanup_confirmed'] for c in status['checks']):
            raise Conflict('Previous verification requires reconciliation')
        _, _, p, _ = self._owned_proposal(core, caller.actor, chat, proposal)
        expected = dict(workspace.original_hashes)
        if run['position'] >= 2:
            expected[p['path']] = p['proposed_sha256']
        if any(workspace.read(path)['sha256'] != sha for path, sha in expected.items()):
            raise Conflict('Previous snapshot has unreviewed changes')
        return run['id']

    def _approved_source_baseline(self, core, caller, project, resource, workspace, root):
        from .proposal_delivery import record
        targets = [target for (prj, target), (space, directory) in self.worker.delivery.targets.items() if prj == project and space == resource and os.path.normcase(str(directory)) == os.path.normcase(str(root))]
        rows = core.db.execute("""SELECT m.conversation,m.content FROM messages m JOIN conversations c ON c.id=m.conversation
            WHERE c.project=? AND m.role='tool' AND length(m.content)<=16000
            AND CASE WHEN json_valid(m.content) THEN json_extract(m.content,'$.kind')='coding.source_delivery_approved' ELSE 0 END
            ORDER BY m.id DESC LIMIT 100""", (project,)).fetchall()
        for row in rows:
            receipt = parse_object(row['content'], 16000)
            if receipt['plan']['target'] not in targets:
                continue
            result = record(self, core, caller.actor, row['conversation'], receipt['proposal_id'])
            if result['outcome'] not in {'delivered', 'not_applied'}:
                raise Conflict('Latest source state is not confirmed')
            if result['outcome'] == 'not_applied' and result.get('recovery', {}).get('classification') != 'baseline_version':
                raise Conflict('Baseline recovery is not confirmed')
            task = core.task(caller.actor, result['task_id'])
            payload = parse_object(task['payload'], 128000)
            baseline = payload['inputs'] if result['outcome'] == 'delivered' else payload['baseline']
            if set(baseline) != set(workspace.selected):
                raise Conflict('Delivered baseline selection changed')
            self.worker.delivery.check_source(root, baseline)
            return baseline, result['task_id'], result['run_id'], result.get('recovery', {}).get('id')
        raise Conflict('Source differs from the registered baseline; review its changes')

    def review(self, core, caller, chat, proposal):
        backend = self._resolve_backend(core)
        is_store = _is_store(backend)
        project, row, p, root = self._load(backend, caller, chat, proposal, verification=True)
        receipt = self._receipt(backend, chat, proposal)
        if receipt is not None:
            return {'available': False, 'reason': 'already_queued', 'receipt': self.status(backend, caller, chat, proposal)}

        if is_store and self.worker is None:
            backend.verify_project_ownership(caller.actor, project)
            plan = {
                'chat': chat,
                'project': project,
                'proposal_id': proposal,
                'proposal_message_id': None,
                'proposal_sha256': digest(p),
                'path': p['path'],
                'source_sha256': p['source_sha256'],
                'proposed_sha256': p['proposed_sha256'],
                'resource': 'default',
                'profile': 'isolated',
                'profile_sha256': digest({'name': 'isolated', 'argv': ['python']}),
                'executable_sha256': digest('python'),
                'baseline_sha256': p['source_sha256'],
                'workspace_sha256': digest(str(root)),
                'policy_version': 1,
                'permission_mode': 'ask',
                'protected_test_count': 0,
                'execution_scope': 'registered_snapshot',
                'source_delivery': 'separate_review_required',
                'native_access': 'isolated_store',
                'maximum_steps': 4,
                'deadline_seconds': 300,
            }
            fingerprint = caller.fingerprint if caller.role == 'goal_verification_policy' else caller.token_sha256
            return {'available': True, 'reason': 'review_required', 'plan': plan, 'sha256': digest([fingerprint, caller.role, plan]), 'receipt': None}

        policy = dict(backend._owned(caller.actor, project))
        from skyra_coding.native import NativeExecutor
        if self.worker is None or not isinstance(self.worker.sandbox, NativeExecutor) or not self._eligible(backend, caller, project):
            return {'available': False, 'reason': 'execution_unavailable', 'receipt': None}
        if policy['mode'] not in {'ask', 'full'}:
            return {'available': False, 'reason': 'project_read_only', 'receipt': None}
        resources = json.loads(policy['resources']) if isinstance(policy['resources'], str) else policy['resources']
        candidates = []
        for (target_project, _target), (resource, directory) in self.worker.delivery.targets.items():
            if target_project != project or resource not in resources or os.path.normcase(str(directory)) != os.path.normcase(str(root)):
                continue
            workspace = self.worker.workspaces.get((project, resource))
            if workspace is None or p['path'] not in workspace.selected:
                continue
            bound = self.worker.profile_bindings.get((project, resource))
            names = [bound] if bound else list(self.worker.sandbox.profiles)
            for name in names:
                profile = self.worker.profile(project, resource, name)
                if p['path'] in profile.protected_paths or not set(profile.protected_paths) <= set(workspace.selected):
                    continue
                candidates.append((resource, workspace, profile))
        candidates = list({(resource, profile.name): (resource, workspace, profile) for resource, workspace, profile in candidates}.values())
        if len(candidates) != 1:
            return {'available': False, 'reason': 'workspace_selection_required', 'receipt': None}
        resource, workspace, profile = candidates[0]
        from skyra_coding.toolchains import executable_digest
        baseline = workspace.original_hashes
        baseline_delivery = None
        baseline_recovery = None
        revision = None
        try:
            self.worker.delivery.check_source(root, baseline)
        except Conflict:
            baseline, baseline_delivery, revision, baseline_recovery = self._approved_source_baseline(backend, caller, project, resource, workspace, root)
            if any(baseline[path] != workspace.original_hashes[path] for path in profile.protected_paths):
                raise Conflict('Protected source tests changed')
        if baseline_delivery or workspace.diff()['changes']:
            if backend.db.execute("SELECT 1 FROM coding_runs WHERE project=? AND resource=? AND state NOT IN ('failed','ready_for_review','cancelled')", (project, resource)).fetchone():
                raise Conflict('Previous verification is still active')
            if not baseline_delivery:
                revision = self._revision_parent(backend, caller, project, resource, workspace)
        value = {'expected_sha256': p['source_sha256'], 'before': p['before'], 'after': p['after']}
        observed = [{'action': 'read', 'path': p['path'], 'result': {'sha256': p['source_sha256'], 'content': p['before']}}]
        current = prepare(LocalFiles(root), {'id': p['turn_id']}, p['path'], value, observed)
        if current != p or (not revision and workspace.read(p['path'])['sha256'] != p['source_sha256']):
            raise (CodingConflict if is_store else Conflict)('Proposal or snapshot changed')
        plan = {
            'chat': chat,
            'project': project,
            'proposal_id': proposal,
            'proposal_message_id': row['id'] if (row and hasattr(row, '__getitem__') and 'id' in row.keys()) else None,
            'proposal_sha256': digest(p),
            'path': p['path'],
            'source_sha256': p['source_sha256'],
            'proposed_sha256': p['proposed_sha256'],
            'resource': resource,
            'profile': profile.name,
            'profile_sha256': digest(asdict(profile)),
            'executable_sha256': executable_digest(profile.argv[0]),
            'baseline_sha256': digest(baseline),
            'workspace_sha256': digest(str(workspace.directory)),
            'policy_version': policy.get('version', 1),
            'permission_mode': policy.get('mode', 'ask'),
            'protected_test_count': len(profile.protected_paths),
            'execution_scope': 'registered_snapshot',
            'source_delivery': 'separate_review_required',
            'native_access': 'current_windows_account',
            'maximum_steps': 4,
            'deadline_seconds': min(3600, max(60, profile.timeout * 2 + 120)),
        }
        if revision:
            from .revision_snapshot import destination
            plan.update(snapshot_kind='private_revision', prior_run_id=revision,
                        registered_workspace_sha256=plan['workspace_sha256'],
                        workspace_sha256=digest(str(destination(self.worker, project, proposal))))
        if baseline_delivery:
            plan['baseline_delivery_task_id'] = baseline_delivery
        if baseline_recovery:
            plan['baseline_recovery_id'] = baseline_recovery
        fingerprint = caller.fingerprint if caller.role == 'goal_verification_policy' else caller.token_sha256
        return {'available': True, 'reason': 'review_required', 'plan': plan, 'sha256': digest([fingerprint, caller.role, plan]), 'receipt': None}

    def confirm(self, core, caller, chat, proposal, expected_sha256, request_id, allow_native_execution):
        backend = self._resolve_backend(core)
        is_store = _is_store(backend)
        if not isinstance(request_id, str) or not ID.fullmatch(request_id):
            raise ValueError('Stable approval request required')
        if allow_native_execution is not True:
            raise (CodingDenied if is_store else Denied)('Explicit native execution consent required')

        conflict_cls = CodingConflict if is_store else Conflict
        with self.lock, backend.transaction():
            project, row, p, root = self._load(backend, caller, chat, proposal, verification=True)
            previous = self._receipt(backend, chat, proposal)
            if previous is not None:
                if previous['request_id'] != request_id or previous['review_sha256'] != expected_sha256:
                    raise conflict_cls('Proposal already approved by another intent')
                return self.status(backend, caller, chat, proposal)

            withdrawn = digest([caller.actor, chat, proposal, request_id])
            if backend.db.execute("SELECT 1 FROM events WHERE project=? AND kind='coding.change_withdrawn' AND subject=?", (project, withdrawn)).fetchone():
                raise conflict_cls('Approval intent withdrawn')

            review = self.review(backend, caller, chat, proposal)
            if not review['available'] or review['sha256'] != expected_sha256:
                raise conflict_cls('Review current proposal, source and permissions')
            plan = review['plan']

            if is_store:
                backend.create_proposal_review(
                    actor=caller.actor,
                    conversation_id=chat,
                    proposal_id=proposal,
                    reviewer=caller.actor,
                    role=caller.role,
                    request_id=request_id,
                    review_sha256=expected_sha256,
                    plan=plan,
                    state='approved',
                )
                return self.status(backend, caller, chat, proposal)

            newline = '\r\n' if p['line_ending'] == 'CRLF' else '\n'
            patch = {'path': p['path'], 'expected_sha256': p['source_sha256'], 'old': p['before'].replace('\n', newline), 'new': p['after'].replace('\n', newline)}
            workflow = self.workflow
            if 'snapshot_kind' in plan:
                from .revision_snapshot import materialize, scoped_worker
                from skyra_coding.workflow import CodingWorkflow
                workspace = materialize(self.worker, project, proposal, plan, root)
                workflow = CodingWorkflow(scoped_worker(self.worker, project, plan['resource'], workspace))
            run = workflow.create(backend, caller.actor, project, plan['resource'], plan['profile'], [patch], request_id='chat-change:' + proposal, mode='feature')
            if caller.role == 'goal_verification_policy':
                steps = workflow.get(backend, caller.actor, run)['steps']
                for step in steps:
                    step['policy_guard'] = 'goal-verification-v1'
                backend.db.execute('UPDATE coding_runs SET plan=? WHERE id=?', (encode(steps), run))
            assignment = self.assignments.create(backend, caller.actor, project, run, 'Verify approved chat change ' + proposal, 4, plan['deadline_seconds'], 'chat-change:' + proposal)
            receipt = {'kind': 'coding.change_approved', 'proposal_id': proposal, 'request_id': request_id, 'review_sha256': expected_sha256,
                       'run_id': run, 'assignment_id': assignment['id'], 'plan': plan}
            if caller.role == 'goal_verification_policy':
                receipt['authorization'] = caller.reference
            backend.append_message(caller.actor, chat, 'tool', encode(receipt), 'change-review:' + proposal)
            return self.status(backend, caller, chat, proposal)

    def create_review(self, core, caller, chat, proposal, request_id, plan=None, state='approved', expected_sha256=None):
        """Directly create and persist an independent proposal review record in CodingStore Schema v8."""
        backend = self._resolve_backend(core)
        if not _is_store(backend):
            raise NotImplementedError("Direct review creation requires CodingStore backend")
        if not isinstance(request_id, str) or not ID.fullmatch(request_id):
            raise ValueError('Stable approval request required')
        with self.lock, backend.transaction():
            project, _, p, root = self._load(backend, caller, chat, proposal, verification=True)
            if plan is None:
                rev = self.review(backend, caller, chat, proposal)
                plan = rev['plan']
                computed_sha = rev['sha256']
            else:
                fingerprint = caller.fingerprint if caller.role == 'goal_verification_policy' else caller.token_sha256
                computed_sha = digest([fingerprint, caller.role, plan])
            if expected_sha256 is not None and expected_sha256 != computed_sha:
                raise CodingConflict('Review digest mismatch')
            backend.create_proposal_review(
                actor=caller.actor,
                conversation_id=chat,
                proposal_id=proposal,
                reviewer=caller.actor,
                role=caller.role,
                request_id=request_id,
                review_sha256=computed_sha,
                plan=plan,
                state=state,
            )
            return self.status(backend, caller, chat, proposal)

    def status(self, core, caller, chat, proposal):
        backend = self._resolve_backend(core)
        loaded = self._load(backend, caller, chat, proposal, verification=True)
        return self._status(backend, caller.actor, chat, proposal, loaded)

    def observe(self, core, actor, chat, proposal):
        backend = self._resolve_backend(core)
        if _is_store(backend):
            project = backend.conversation_project(actor, chat)
            p = backend.get_code_proposal(actor, chat, proposal)
            loaded = (project, None, p, None)
            return self._status(backend, actor, chat, proposal, loaded)
        return self._status(backend, actor, chat, proposal, self._owned_proposal(backend, actor, chat, proposal))

    def _status(self, core, actor, chat, proposal, loaded):
        backend = self._resolve_backend(core)
        project, _, p, _ = loaded
        receipt = self._receipt(backend, chat, proposal)
        if receipt is None:
            return None
        if _is_store(backend):
            return {
                'chat': chat,
                'proposal_id': proposal,
                'review_id': receipt.get('id') or receipt.get('review_id'),
                'request_id': receipt['request_id'],
                'reviewer': receipt.get('reviewer'),
                'role': receipt.get('role'),
                'review_sha256': receipt['review_sha256'],
                'state': receipt['state'],
                'plan': receipt['plan'],
                'created': receipt.get('created'),
                'integrity_confirmed': True,
                'scope': 'registered_snapshot',
                'source_delivery': 'not_requested',
            }

        if self.worker is None:
            raise Conflict('Execution service unavailable')
        run = self.workflow.get(backend, actor, receipt['run_id'])
        assignment = self.assignments.get(backend, actor, receipt['assignment_id'])
        if run['project'] != project or assignment['run'] != run['id'] or assignment['project'] != project:
            raise Conflict('Verification scope changed')
        plan = receipt['plan']
        if plan['chat'] != chat or plan['project'] != project or plan['proposal_id'] != proposal or digest(p) != plan['proposal_sha256'] or run['resource'] != plan['resource']:
            raise Conflict('Approved proposal integrity changed')
        from .revision_snapshot import resolve
        workspace = resolve(self.worker, project, proposal, plan)
        intact = False
        try:
            from skyra_coding.toolchains import executable_digest
            profile = self.worker.profile(project, plan['resource'], plan['profile'])
            intact = (
                workspace is not None
                and digest(asdict(profile)) == plan['profile_sha256']
                and executable_digest(profile.argv[0]) == plan['executable_sha256']
                and digest(workspace.original_hashes) == plan['baseline_sha256']
                and digest(str(workspace.directory)) == plan['workspace_sha256']
                and all(workspace.read(path)['sha256'] == workspace.original_hashes[path] for path in profile.protected_paths)
            )
        except (ValueError, OSError, KeyError):
            pass
        checks = []
        for index, item in enumerate(run['results']):
            if run['steps'][index]['action'] != 'execute':
                continue
            if not item['evidence']:
                raise Conflict('Verification evidence missing')
            report = self.worker.evidence(item['evidence'][0])
            if not isinstance(report, dict) or report.get('task_id') != item['task_id'] or report.get('operation') != 'test' or not isinstance(report.get('result'), dict):
                raise Conflict('Verification evidence identity changed')
            value = report['result']
            expected = dict(workspace.original_hashes) if workspace is not None else {}
            if index != 0:
                expected[p['path']] = p['proposed_sha256']
            valid = value.get('profile') == plan['profile'] and value.get('input_hashes') == expected
            if not valid:
                intact = False
            code = value.get('exit_code')
            code = code if type(code) is int and -4294967295 <= code <= 4294967295 else None
            from .test_diagnostics import summarize
            checks.append({
                'phase': 'before' if index == 0 else 'after',
                'passed': valid and value.get('passed') is True and code == 0 and value.get('cleanup_confirmed') is True and value.get('termination') is None,
                'exit_code': code,
                'cleanup_confirmed': value.get('cleanup_confirmed') is True,
                'diagnostics': summarize(value, expected, intact and valid),
            })
        approval = None
        if run['task']:
            row = backend.db.execute("SELECT id FROM approvals WHERE task=? AND state='pending' ORDER BY rowid DESC LIMIT 1", (run['task'],)).fetchone()
            if row is not None:
                approval = {'id': row['id'], 'action': run['steps'][run['position']]['action']}
        from .proposal_delivery import record
        delivery = record(self, backend, actor, chat, proposal, loaded)
        return {
            'chat': chat,
            'proposal_id': proposal,
            'request_id': receipt['request_id'],
            'run_id': run['id'],
            'assignment_id': assignment['id'],
            'state': assignment['state'],
            'run_state': run['state'],
            'position': run['position'],
            'maximum_steps': 4,
            'control': assignment['control'],
            'integrity_confirmed': intact,
            'checks': checks,
            'approval': approval,
            'source_delivery': delivery['outcome'] if delivery else 'not_requested',
            **({'source_current': delivery['source_current']} if delivery else {}),
            **({'source_recovery': delivery['recovery']} if delivery and 'recovery' in delivery else {}),
            'scope': 'registered_snapshot',
        }

    def control(self, core, caller, chat, proposal, action):
        backend = self._resolve_backend(core)
        self._load(backend, caller, chat, proposal)
        receipt = self._receipt(backend, chat, proposal)
        if receipt is None:
            raise Conflict('No approved verification')
        self.assignments.control(backend, caller.actor, receipt['assignment_id'], action)
        return self.status(backend, caller, chat, proposal)

    def approve_step(self, core, caller, chat, proposal, approval_id):
        backend = self._resolve_backend(core)
        if caller.role != 'controller':
            raise Denied('Controller step approval required')
        with self.lock, backend.transaction():
            status = self.status(backend, caller, chat, proposal)
            if status is None or not status['integrity_confirmed'] or status['approval'] is None or status['approval']['id'] != approval_id:
                raise Conflict('Review current verification step')
            backend.decide(caller.actor, approval_id, True)
            return self.status(backend, caller, chat, proposal)

    def withdraw(self, core, caller, chat, proposal, request_id):
        backend = self._resolve_backend(core)
        is_store = _is_store(backend)
        if not isinstance(request_id, str) or not ID.fullmatch(request_id):
            raise ValueError('Invalid approval intent')
        conflict_cls = CodingConflict if is_store else Conflict
        with self.lock, backend.transaction():
            project, _, _, _ = self._load(backend, caller, chat, proposal)
            receipt = self._receipt(backend, chat, proposal)
            if receipt is not None:
                return {'withdrawn': False, 'receipt': self.status(backend, caller, chat, proposal)}
            subject = digest([caller.actor, chat, proposal, request_id])
            if not backend.db.execute("SELECT 1 FROM events WHERE project=? AND kind='coding.change_withdrawn' AND subject=?", (project, subject)).fetchone():
                backend._event(project, 'coding.change_withdrawn', subject)
            return {'withdrawn': True, 'receipt': None}

    def request(self, core, caller, chat, proposal, request_id):
        backend = self._resolve_backend(core)
        is_store = _is_store(backend)
        if not isinstance(request_id, str) or not ID.fullmatch(request_id):
            raise ValueError('Invalid approval intent')
        conflict_cls = CodingConflict if is_store else Conflict
        project, _, _, _ = self._load(backend, caller, chat, proposal)
        receipt = self._receipt(backend, chat, proposal)
        if receipt is not None:
            if receipt['request_id'] != request_id:
                raise conflict_cls('Another approval intent owns this proposal')
            return {'withdrawn': False, 'receipt': self.status(backend, caller, chat, proposal)}
        subject = digest([caller.actor, chat, proposal, request_id])
        withdrawn = backend.db.execute("SELECT 1 FROM events WHERE project=? AND kind='coding.change_withdrawn' AND subject=?", (project, subject)).fetchone() is not None
        return {'withdrawn': withdrawn, 'receipt': None}

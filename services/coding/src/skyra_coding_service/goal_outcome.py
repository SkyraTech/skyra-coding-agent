"""Explicit owner acceptance, distinct from machine-verified goal completion."""
import threading

try:
    from jarvis_core import Conflict as JarvisConflict, Denied as JarvisDenied
except ImportError:
    JarvisConflict = None
    JarvisDenied = None

from .errors import Conflict as LocalConflict, Denied as LocalDenied
from .store.coding_store import CodingStore


def _exceptions(core=None):
    if isinstance(core, CodingStore):
        return LocalConflict, LocalDenied
    return (JarvisConflict or LocalConflict), (JarvisDenied or LocalDenied)


Conflict = JarvisConflict or LocalConflict
Denied = JarvisDenied or LocalDenied

CONFLICT_ERRORS = tuple(e for e in (JarvisConflict, LocalConflict) if e is not None)
DENIED_ERRORS = tuple(e for e in (JarvisDenied, LocalDenied) if e is not None)

from jarvis_runtime.responses import parse_object
from .canonical import encode
from .goal_runs import ID, digest, start_record, source_plan


def record(core, actor, chat, run, *, store=None):
    target = store() if callable(store) else (store if store is not None else (core() if callable(core) else core))
    ConflictCls, _ = _exceptions(target)
    start = start_record(target, actor, chat, run)
    row = target.db.execute(
        "SELECT content FROM messages WHERE conversation=? AND role='tool' AND request_id=?",
        (chat, 'goal-outcome:' + run),
    ).fetchone()
    if row is None:
        return None
    p = parse_object(row['content'], 16000)
    plan = p.get('plan', {})
    if (
        not isinstance(plan, dict)
        or p.get('kind') != 'coding.goal_outcome'
        or p.get('run_id') != run
        or p.get('owner_reviewed') is not True
        or not isinstance(p.get('request_id'), str)
        or not ID.fullmatch(p['request_id'])
        or plan.get('chat') != chat
        or plan.get('project') != start['plan']['project']
        or plan.get('run_id') != run
        or plan.get('start_sha256') != digest(start)
        or plan.get('scope') != 'owner_acceptance'
        or plan.get('source_writes') is not False
        or plan.get('model_calls_authorized') is not False
    ):
        raise ConflictCls('Owner outcome record changed')
    criteria = plan.get('criteria')
    if (
        not isinstance(criteria, list)
        or not 1 <= len(criteria) <= 8
        or any(
            not isinstance(c, dict)
            or set(c) != {'id', 'description'}
            or c['id'] != str(i)
            or not isinstance(c['description'], str)
            or not 1 <= len(c['description']) <= 500
            for i, c in enumerate(criteria, 1)
        )
    ):
        raise ConflictCls('Owner acceptance criteria changed')
    return p


class GoalOutcome:
    def __init__(self, manager=None, store=None, store_factory=None):
        self.manager = manager
        self.store = store
        self.store_factory = store_factory
        self._local = threading.local()
        if store is not None:
            self._store_thread_id = threading.get_ident()
        elif isinstance(manager, CodingStore):
            self.store = manager
            self._store_thread_id = threading.get_ident()
        else:
            self._store_thread_id = None

    def _resolve(self, core, store=None):
        if store is not None:
            return store() if callable(store) else store
        if self.store is not None:
            current_tid = threading.get_ident()
            if current_tid == self._store_thread_id:
                return self.store
            thread_store = getattr(self._local, 'store', None)
            if thread_store is not None:
                return thread_store
            if callable(self.store_factory):
                thread_store = self.store_factory()
                self._local.store = thread_store
                return thread_store
            db_path = getattr(self.store, 'path', None)
            if db_path and db_path != ':memory:':
                thread_store = CodingStore(db_path)
                self._local.store = thread_store
                return thread_store
            return self.store
        if callable(self.store_factory):
            thread_store = getattr(self._local, 'store', None)
            if thread_store is None:
                thread_store = self.store_factory()
                self._local.store = thread_store
            return thread_store
        return core() if callable(core) else core

    def _owner(self, target, caller, chat):
        if self.manager is not None and hasattr(self.manager, '_owner'):
            return self.manager._owner(target, caller, chat)
        _, DeniedCls = _exceptions(target)
        if getattr(caller, 'role', None) != 'controller':
            raise DeniedCls('Owner goal review required')
        return target.conversation_project(caller.actor, chat)

    def evidence(self, core, actor, chat, run, status, *, store=None):
        target = self._resolve(core, store)
        ConflictCls, _ = _exceptions(target)
        start = start_record(target, actor, chat, run)
        project, row, goal, request, identity = source_plan(target, actor, chat, start['plan']['goal_id'])
        from .goal_runs import text_digest
        if (
            row['id'] != start['plan']['goal_message_id']
            or text_digest(row['content']) != start['plan']['goal_sha256']
            or text_digest(request) != start['plan']['request_sha256']
            or identity != start['plan']['workspace_identity']
        ):
            raise ConflictCls('Original goal scope changed')
        if not status['turn_id'] or not status['proposal_ids'] or len(status['proposal_ids']) > 3:
            raise ConflictCls('No delivered coding outcome to review')
        turn = target.model_turn(actor, status['turn_id'])
        if turn['conversation'] != chat or turn['state'] != 'completed' or turn['context'].get('goal_run', {}).get('run_id') != run:
            raise ConflictCls('Goal investigation is unfinished')
        callback = getattr(getattr(self.manager, 'runtime', None), 'verification_observer', None)
        if not callable(callback):
            raise ConflictCls('Verification observer unavailable')
        proofs = []
        for proposal in status['proposal_ids']:
            p = callback(target, actor, chat, proposal)
            checks = p.get('checks') if isinstance(p, dict) else None
            if not isinstance(checks, list) or len(checks) != 2 or not all(isinstance(c, dict) for c in checks):
                raise ConflictCls('Verification checks unavailable')
            if (
                p.get('chat') != chat
                or p.get('proposal_id') != proposal
                or p.get('scope') != 'registered_snapshot'
                or p.get('state') != 'completed'
                or p.get('run_state') != 'ready_for_review'
                or p.get('position') != 4
                or p.get('maximum_steps') != 4
                or p.get('integrity_confirmed') is not True
                or p.get('source_delivery') != 'delivered'
                or p.get('source_current') is not True
                or checks[-1].get('passed') is not True
                or not all(c.get('cleanup_confirmed') is True for c in checks)
            ):
                raise ConflictCls('Current verified source delivery is required')
            proofs.append(digest(p))
        criteria = [{'id': c['id'], 'description': c['description']} for c in goal['acceptance']]
        evidence = {
            'turn_id': turn['id'],
            'response_sha256': digest(turn['response']),
            'proposal_ids': status['proposal_ids'],
            'proof_sha256': proofs,
            'criteria': criteria,
        }
        return project, evidence

    def current(self, core, actor, chat, run, status, saved, *, store=None):
        target = self._resolve(core, store)
        try:
            _, evidence = self.evidence(target, actor, chat, run, status)
            return digest(evidence) == saved['plan']['evidence_sha256']
        except (DENIED_ERRORS + CONFLICT_ERRORS + (ValueError, KeyError, TypeError, OSError)):
            return False

    def review(self, core, caller, chat, run, *, store=None):
        target = self._resolve(core, store)
        ConflictCls, _ = _exceptions(target)
        self._owner(target, caller, chat)
        if record(target, caller.actor, chat, run):
            raise ConflictCls('Goal already has an owner outcome')
        status = self.manager.status(target, caller.actor, chat, run) if self.manager and hasattr(self.manager, 'status') else None
        if not status or status['state'] not in {'waiting_change_review', 'budget_limited', 'stopped', 'blocked'}:
            raise ConflictCls('Goal work must be settled before acceptance')
        project, evidence = self.evidence(target, caller.actor, chat, run, status)
        plan = {
            'chat': chat,
            'project': project,
            'run_id': run,
            'start_sha256': digest(start_record(target, caller.actor, chat, run)),
            'criteria': evidence['criteria'],
            'evidence_sha256': digest(evidence),
            'proposal_ids': evidence['proposal_ids'],
            'scope': 'owner_acceptance',
            'source_writes': False,
            'model_calls_authorized': False,
        }
        return {'sha256': digest([caller.token_sha256, plan]), 'plan': plan}

    def lookup(self, core, caller, chat, run, intent, *, store=None):
        target = self._resolve(core, store)
        project = self._owner(target, caller, chat)
        if not isinstance(intent, str) or not ID.fullmatch(intent):
            raise ValueError('Invalid acceptance intent')
        saved = record(target, caller.actor, chat, run)
        if saved and saved['request_id'] == intent:
            receipt = self.manager.status(target, caller.actor, chat, run) if self.manager and hasattr(self.manager, 'status') else {'state': 'owner_accepted'}
            return {'state': 'accepted', 'request_id': intent, 'receipt': receipt}
        withdrawn = target.db.execute(
            "SELECT 1 FROM events WHERE project=? AND kind='goal.outcome_withdrawn' AND subject=?",
            (project, digest([caller.actor, chat, run, intent])),
        ).fetchone()
        return {'state': 'withdrawn' if withdrawn else 'not_observed', 'request_id': intent, 'receipt': None}

    def withdraw(self, core, caller, chat, run, request_id, *, store=None):
        target = self._resolve(core, store)
        ConflictCls, _ = _exceptions(target)
        with target.transaction():
            value = self.lookup(target, caller, chat, run, request_id)
            if value['state'] == 'accepted':
                raise ConflictCls('Owner acceptance is already recorded')
            if value['state'] != 'withdrawn':
                target._event(target.conversation_project(caller.actor, chat), 'goal.outcome_withdrawn', digest([caller.actor, chat, run, request_id]))
        return self.lookup(target, caller, chat, run, request_id)

    def confirm(self, core, caller, chat, run, expected_sha256, request_id, criterion_ids, acknowledge_acceptance, *, store=None):
        target = self._resolve(core, store)
        ConflictCls, DeniedCls = _exceptions(target)
        if acknowledge_acceptance is not True:
            raise DeniedCls('Explicit owner acceptance required')
        with target.transaction():
            previous = self.lookup(target, caller, chat, run, request_id)
            if previous['state'] == 'withdrawn':
                raise ConflictCls('Acceptance intent withdrawn')
            saved = record(target, caller.actor, chat, run)
            if saved:
                if saved['request_id'] != request_id or saved['review_sha256'] != expected_sha256 or criterion_ids != [c['id'] for c in saved['plan']['criteria']]:
                    raise ConflictCls('Owner outcome intent changed')
                return previous['receipt']
            review = self.review(target, caller, chat, run)
            if review['sha256'] != expected_sha256 or criterion_ids != [c['id'] for c in review['plan']['criteria']]:
                raise ConflictCls('Review every original acceptance criterion')
            value = {'kind': 'coding.goal_outcome', 'run_id': run, 'request_id': request_id, 'review_sha256': expected_sha256, 'owner_reviewed': True, 'plan': review['plan']}
            target.append_message(caller.actor, chat, 'tool', encode(value), 'goal-outcome:' + run)
        return self.manager.status(target, caller.actor, chat, run) if self.manager and hasattr(self.manager, 'status') else {'state': 'owner_accepted'}

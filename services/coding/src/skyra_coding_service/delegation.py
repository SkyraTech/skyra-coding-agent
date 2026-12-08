"""One canonical delegation capability; the host supplies persistence and execution.

No model calls, desktop automation, new permissions or copied coding loop here.
"""
import hashlib
import json
import math
import uuid


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


class DelegationService:
    def __init__(self, builds, *, denied=PermissionError, conflict=ValueError):
        self.builds, self.denied, self.conflict = builds, denied, conflict

    def _prepare(self, core, caller, project, delegate, template, total_calls, expires,
               expected_policy_version, request_id):
        if caller.role != 'controller': raise self.denied('Owner approval required')
        if (type(total_calls) is not int or not 1 <= total_calls <= 64
                or type(expires) is not int or not core.clock() + 60 <= expires <= core.clock() + 604800
                or type(expected_policy_version) is not int or not isinstance(request_id, str)
                or not 1 <= len(request_id) <= 256):
            raise ValueError('Bounded connection approval required')
        if delegate.role not in {'coding_agent', 'controller'} or delegate.actor != caller.actor or (delegate.role != 'controller' and project not in delegate.projects):
            raise self.denied('Delegate must have the same owner and project scope')
        cfg = dict(template)
        if cfg['provider'] == 'auto':
            from .goal_runs import resolve_goal_provider
            cfg['provider'] = resolve_goal_provider(self.builds.runtime, caller.actor, project, None)
        if (cfg['allow_model_calls'] is not True or cfg['conversation'] is not None
                or cfg['start_at'] is not None or cfg['max_calls'] > total_calls
                or type(cfg['auto_accept']) is not bool):
            raise ValueError('Explicit model consent and review setting required')
        # Pins the host-owned executable/profile/provider and current skill revisions.
        binding = self.builds.binding(core, caller.actor, project, cfg['resource'], cfg['profile'], cfg['provider'])
        self.builds.runtime.check_skill_bindings(cfg['skills'], cfg['expected_skills'])
        if cfg['skills'] and cfg['expected_skills'] is None:
            raise ValueError('Delegation requires pinned skill revisions')
        if len(set(cfg['files'])) != len(cfg['files']) or len(set(cfg['skills'])) != len(cfg['skills']):
            raise ValueError('Unique selected files and skills required')
        workspace = self.builds.worker.workspaces[(project, cfg['resource'])]
        protected = self.builds.worker.profile(project, cfg['resource'], cfg['profile']).protected_paths
        if not set(protected) <= set(cfg['files']):
            raise ValueError('Protected test files required')
        for path in cfg['files']: workspace.read(path)
        cfg.pop('goal'); cfg.pop('request_id'); cfg.pop('conversation')
        cfg.pop('start_at'); cfg.pop('start_window_seconds')
        cfg['binding_sha256'] = binding
        digest = hashlib.sha256(encoded([delegate.token_sha256, cfg, total_calls, expires, expected_policy_version]).encode()).hexdigest()
        return cfg, digest

    def create(self, core, caller, project, delegate, template, total_calls, expires,
               expected_policy_version, request_id):
        cfg, digest = self._prepare(core, caller, project, delegate, template, total_calls,
                                    expires, expected_policy_version, request_id)
        with core.transaction():
            policy = core._owned(caller.actor, project)
            prior = core.db.execute('SELECT * FROM coding_connections WHERE project=? AND request_id=?', (project, request_id)).fetchone()
            if prior:
                if prior['digest'] != digest: raise self.conflict('Connection approval request reused')
                return self.connection(core, caller, prior['id'])
            if (policy['version'] != expected_policy_version or policy['mode'] == 'read_only'
                    or cfg['resource'] not in json.loads(policy['resources'])
                    or (cfg['auto_accept'] and policy['mode'] != 'full')):
                raise self.denied('Current project permission approval required')
            if core.db.execute('SELECT count(*) FROM coding_connections WHERE project=?', (project,)).fetchone()[0] >= 100:
                raise self.conflict('Connection history limit reached')
            identity = uuid.uuid4().hex
            core.db.execute('INSERT INTO coding_connections VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (identity, project, delegate.token_sha256, encoded(cfg), total_calls, 0, expires,
                 policy['version'], 'active', request_id, digest, core.clock(), caller.actor, delegate.role))
            core._event(project, 'coding_connection.created', identity)
            return self.connection(core, caller, identity)

    def _row(self, core, caller, identity):
        if caller.role not in {'controller', 'coding_agent'}: raise self.denied('Coding role required')
        row = core.db.execute('SELECT * FROM coding_connections WHERE id=?', (identity,)).fetchone()
        if row is None: raise self.denied('Coding connection unavailable')
        core._owned(caller.actor, row['project'])
        if caller.role != 'controller' and (row['delegate'] != caller.token_sha256 or row['project'] not in caller.projects):
            raise self.denied('Coding connection outside credential scope')
        return row

    def connection(self, core, caller, identity):
        row = self._row(core, caller, identity)
        policy = core._owned(caller.actor, row['project'])
        status = row['state'] if row['state'] != 'active' else (
            'expired' if core.clock() >= row['expires'] else
            'policy_changed' if policy['version'] != row['policy_version'] else 'active')
        config=json.loads(row['config'])
        if status=='active' and config['provider'].startswith('catalogue_'):
            provider=self.builds.runtime.providers.get(config['provider']) if self.builds.runtime else None
            if provider is None:status='provider_unavailable'
            elif callable(getattr(provider,'check_scope',None)):
                try:provider.check_scope(caller.actor,row['project'])
                except (ValueError,RuntimeError):status='provider_unavailable'
        return {'schema_version': 1, 'id': row['id'], 'project_id': row['project'],
                'credential_matches': row['delegate'] == caller.token_sha256 and row['delegate_role'] == caller.role,
                'state': status, 'expires': row['expires'], 'total_calls': row['total_calls'],
                'reserved_calls': row['reserved_calls'], 'remaining_calls': row['total_calls'] - row['reserved_calls'],
                'template': config}

    def connections(self, core, caller, project):
        if caller.role not in {'controller', 'coding_agent'}: raise self.denied('Coding role required')
        core._owned(caller.actor, project)
        rows = core.db.execute('SELECT id FROM coding_connections WHERE project=? AND (? OR delegate=?) ORDER BY created DESC,id LIMIT 100',
                               (project, caller.role == 'controller', caller.token_sha256))
        return [self.connection(core, caller, row['id']) for row in rows]

    def submit(self, core, caller, connection, goal, session, request_id):
        if (not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 8000
                or not isinstance(session, str) or not 1 <= len(session) <= 256
                or not isinstance(request_id, str) or not 1 <= len(request_id) <= 256):
            raise ValueError('Goal, session and stable request identity required')
        digest = hashlib.sha256(encoded([goal, session]).encode()).hexdigest()
        with core.transaction():
            row = self._row(core, caller, connection)
            # A controller can inspect/revoke others' grants, but cannot impersonate a delegate.
            if row['delegate'] != caller.token_sha256 or row['delegate_role'] != caller.role:
                raise self.denied('Credential does not match connection')
            prior = core.db.execute('SELECT * FROM coding_delegated_tasks WHERE connection=? AND request_id=?', (connection, request_id)).fetchone()
            if prior:
                if prior['digest'] != digest: raise self.conflict('Delegated request reused')
                return self.task(core, caller, prior['job'])
            if self.connection(core, caller, connection)['state'] != 'active':
                raise self.denied('Connection no longer approved')
            if core.conversation_project(caller.actor, session) != row['project']:
                raise self.denied('Session must belong to the approved project')
            cfg = json.loads(row['config'])
            binding = cfg.pop('binding_sha256')
            if self.builds.binding(core, caller.actor, row['project'], cfg['resource'], cfg['profile'], cfg['provider']) != binding:
                raise self.conflict('Approved coding configuration changed')
            if row['reserved_calls'] + cfg['max_calls'] > row['total_calls']:
                raise self.conflict('Connection model-call reservation budget exhausted')
            duration = min(cfg['duration_seconds'], math.floor(row['expires'] - core.clock()))
            if duration < 60: raise self.denied('Connection has insufficient remaining lifetime')
            cfg['duration_seconds'] = duration
            core.db.execute('UPDATE coding_connections SET reserved_calls=reserved_calls+? WHERE id=?', (cfg['max_calls'], connection))
            # Nested host transaction keeps reservation, job and provenance atomic.
            upstream_id = 'delegated:' + hashlib.sha256(encoded([connection, request_id]).encode()).hexdigest()
            job = self.builds.create(core, caller.actor, row['project'], goal=goal,
                                    conversation=session, request_id=upstream_id, **cfg)
            core.db.execute('UPDATE build_jobs SET deadline=MIN(deadline,?) WHERE id=?', (row['expires'], job['id']))
            origin = 'jarvis' if caller.role == 'coding_agent' else 'desktop'
            core.db.execute('INSERT INTO coding_delegated_tasks VALUES(?,?,?,?,?,?,?)',
                            (job['id'], connection, request_id, digest, session, origin, core.clock()))
            core._event(row['project'], 'coding_task.submitted', job['id'])
            return self.task(core, caller, job['id'])

    def task(self, core, caller, identity, *, observe=False):
        row = core.db.execute('SELECT * FROM coding_delegated_tasks WHERE job=?', (identity,)).fetchone()
        if row is None: raise self.denied('Delegated task unavailable')
        connection = self._row(core, caller, row['connection'])
        job = self.builds.get(core, caller.actor, identity)
        return {'schema_version': 1, 'task_id': identity, 'connection_id': row['connection'],
                'project_id': connection['project'], 'session_id': row['conversation'], 'origin': row['origin'],
                'state': job['state'], 'phase': job['phase'], 'calls': job['calls'], 'steps': job['steps'],
                'control': job['control'], 'deadline': job['deadline'], 'proposal_id': job['proposal'], 'run_id': job['run'],
                **({'checkpoint_reason': job['summary']['reason']} if job['state']=='budget_limited'
                   and (job.get('summary') or {}).get('reason') in {
                       'candidate_output_checkpoint','candidate_validation_checkpoint'} else {}),
                **({'diagnostics': self._observation(core, caller, connection, job)} if observe else {})}

    def _observation(self, core, caller, connection, job):
        # Only explicit status reads include changing telemetry. Command receipts and
        # conversation observations must remain stable across idempotent replay.
        from jarvis_core.runner_contact import read as runner_contact
        contact = runner_contact(core, caller.actor, connection['project'])
        return {'observed_at': core.clock(), 'last_progress_at': job['updated'],
                'next_due': job['next_due'], 'runner_state': contact['state'],
                'runner_age_seconds': contact.get('age_seconds')}

    def lookup(self, core, caller, connection, request_id):
        self._row(core, caller, connection)
        row = core.db.execute('SELECT job FROM coding_delegated_tasks WHERE connection=? AND request_id=?', (connection, request_id)).fetchone()
        return self.task(core, caller, row['job']) if row else None

    def cancel(self, core, caller, identity):
        self.task(core, caller, identity)
        self.builds.control(core, caller.actor, identity, 'cancel')
        return self.task(core, caller, identity)

    def revoke(self, core, caller, identity):
        if caller.role != 'controller': raise self.denied('Owner revocation required')
        with core.transaction():
            row = self._row(core, caller, identity)
            core.db.execute("UPDATE coding_connections SET state='revoked' WHERE id=?", (identity,))
            core.db.execute("UPDATE build_jobs SET control='cancel' WHERE id IN (SELECT job FROM coding_delegated_tasks WHERE connection=?) AND state NOT IN ('completed','failed','cancelled')", (identity,))
            core._event(row['project'], 'coding_connection.revoked', identity)
        jobs = list(core.db.execute("SELECT d.job FROM coding_delegated_tasks d JOIN build_jobs b ON b.id=d.job WHERE d.connection=? AND b.state NOT IN ('completed','failed','cancelled')", (identity,)))
        if self.builds.runtime is not None:
            for job in jobs:
                try:
                    self.builds.control(core, caller.actor, job['job'], 'cancel')
                except self.conflict:
                    # A worker may finish after selection. Revocation already
                    # succeeded; completed history is not cancellable work.
                    if self.builds.get(core, caller.actor, job['job'])['state'] not in {'completed', 'failed', 'cancelled'}:
                        raise
        return self.connection(core, caller, identity)

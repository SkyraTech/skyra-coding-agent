"""Owner-reviewed promotion of tested snapshots using the canonical source writer."""
import json
from jarvis_core import Conflict, Denied
from .delegation import encoded
import hashlib


def checksum(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


class SourceDelivery:
    def __init__(self, delegation, worker):
        self.delegation, self.worker = delegation, worker

    def task(self, core, caller, identity):
        if caller.role != 'controller': raise Denied('Owner review required')
        task = self.delegation.task(core, caller, identity)
        if task['state'] != 'completed' or not task['run_id']:
            raise Conflict('Completed tested coding task required')
        return task

    def options(self, core, caller, identity):
        task = self.task(core, caller, identity)
        cfg = json.loads(core.db.execute('SELECT config FROM coding_connections WHERE id=?',
                                        (task['connection_id'],)).fetchone()[0])
        targets = sorted(resource for (project, resource), (workspace, _) in self.worker.delivery.targets.items()
                         if project == task['project_id'] and workspace == cfg['resource'])
        return {'task_id': identity, 'run_id': task['run_id'], 'targets': targets,
                'deliveries': self.worker.delivery.list(core, caller.actor, task['run_id'])}

    def preview(self, core, caller, identity, target):
        task = self.task(core, caller, identity)
        if target not in self.options(core, caller, identity)['targets']:
            raise Denied('Target is not bound to this coding task')
        policy = core._owned(caller.actor, task['project_id'])
        if policy['mode'] == 'read_only': raise Denied('Project is read only')
        result = self.worker.delivery.preview(core, caller.actor, task['run_id'], target,
                                              require_source_grant=False)
        plan = {'task_id': identity, 'project_id': task['project_id'], 'run_id': task['run_id'],
                'target': target, 'source_directory': str(self.worker.delivery.targets[(task['project_id'], target)][1]),
                'policy_version': policy['version'], 'mode': policy['mode'],
                'grants_source_write': target not in json.loads(policy['resources']),
                'delivery': result['plan'], 'delivery_sha256': result['sha256']}
        return {'plan': plan, 'sha256': checksum([caller.token_sha256, plan])}

    def confirm(self, core, caller, identity, target, expected_sha256, request_id):
        task = self.task(core, caller, identity)
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= 128:
            raise ValueError('Stable delivery request required')
        subject = 'coding-delivery:' + checksum([identity, request_id])
        with core.transaction():
            prior = core.db.execute('SELECT task FROM task_requests WHERE project=? AND request_id=?',
                                    (task['project_id'], 'delivery:' + subject)).fetchone()
            if prior:
                saved = core.db.execute("SELECT 1 FROM events WHERE kind=? AND subject=? AND project=?",
                                        ('coding_delivery.reviewed:' + expected_sha256, prior['task'], task['project_id'])).fetchone()
                result = self.worker.delivery.status(core, caller.actor, prior['task'])
                if not saved or result['target'] != target: raise Conflict('Delivery request reused')
                return result
            if core.db.execute("SELECT 1 FROM events WHERE project=? AND kind='coding_delivery.withdrawn' AND subject=?",
                               (task['project_id'], subject)).fetchone():
                raise Conflict('Delivery intent was withdrawn')
            deliveries = self.worker.delivery.list(core, caller.actor, task['run_id'])
            if len(deliveries) >= 100 or any(d['state'] in {'queued', 'waiting_approval', 'running', 'interrupted',
                                                          'cancellation_requested', 'cancellation_unconfirmed'} for d in deliveries):
                raise Conflict('Resolve the existing delivery before creating another')
            review = self.preview(core, caller, identity, target)
            if review['sha256'] != expected_sha256: raise Conflict('Review current source and policy')
            plan = review['plan']
            policy = core._owned(caller.actor, task['project_id'])
            resources = json.loads(policy['resources'])
            if target not in resources:
                core.set_policy(caller.actor, task['project_id'], policy['mode'], [*resources, target],
                                expected_version=plan['policy_version'])
            result = self.worker.delivery.prepare(core, caller.actor, task['run_id'], target,
                                                  plan['delivery_sha256'], subject)
            core._event(task['project_id'], 'coding_delivery.reviewed:' + expected_sha256, result['id'])
            core._event(task['project_id'], 'coding_delivery.queued', result['id'])
            return result

    def request(self, core, caller, identity, request_id):
        task = self.task(core, caller, identity)
        subject = 'coding-delivery:' + checksum([identity, request_id])
        row = core.db.execute('SELECT task FROM task_requests WHERE project=? AND request_id=?',
                              (task['project_id'], 'delivery:' + subject)).fetchone()
        return {'delivery': self.worker.delivery.status(core, caller.actor, row['task']) if row else None}

    def withdraw(self, core, caller, identity, request_id):
        with core.transaction():
            task = self.task(core, caller, identity)
            result = self.request(core, caller, identity, request_id)
            if result['delivery'] is not None: return result
            subject = 'coding-delivery:' + checksum([identity, request_id])
            if not core.db.execute("SELECT 1 FROM events WHERE project=? AND kind='coding_delivery.withdrawn' AND subject=?",
                                   (task['project_id'], subject)).fetchone():
                core._event(task['project_id'], 'coding_delivery.withdrawn', subject)
            return result

    def tick(self, core, actor, project):
        core._owned(actor, project)
        from jarvis_core.dispatch import busy
        with core.transaction():
            if busy(core, project): return None
            row = core.db.execute("SELECT t.id FROM tasks t JOIN events e ON e.subject=t.id AND e.project=t.project "
                                  "WHERE t.project=? AND e.kind='coding_delivery.queued' AND t.state IN ('queued','waiting_approval') "
                                  "ORDER BY e.id LIMIT 1", (project,)).fetchone()
            if row is None: return None
            claim = core.start(actor, row['id'])
        if claim['state'] == 'running':
            self.worker.perform(core, actor, row['id'], claim['lease_token'])
        return self.worker.delivery.status(core, actor, row['id'])

"""Direct-owner connection review. Never changes project policy or host sources."""
from dataclasses import asdict
import hashlib
import json

from jarvis_core.store import Conflict, Denied
from .canonical import encode


class OwnerSetup:
    def __init__(self, service):
        self.service = service

    def options(self, core, caller, project):
        if caller.role != 'controller': raise Denied('Owner controller required')
        policy = core._owned(caller.actor, project)
        builds = self.service.builds
        worker = builds.worker
        scopes = []
        resources = json.loads(policy['resources'])
        if worker and worker.sandbox:
            for (owner_project, resource), workspace in sorted(worker.workspaces.items()):
                if owner_project != project or resource not in resources: continue
                profiles = []
                for name in sorted(worker.sandbox.profiles):
                    try: profile = worker.profile(project, resource, name)
                    except ValueError: continue
                    profiles.append({'name': name, 'protected_paths': list(profile.protected_paths)})
                if profiles:
                    scopes.append({'resource': resource, 'files': list(workspace.selected), 'profiles': profiles})
        providers = []
        for key,value in sorted(list(builds.runtime.providers.items())):
            if callable(getattr(value,'check_scope',None)):
                try:value.check_scope(caller.actor,project)
                except (ValueError,RuntimeError):continue
            providers.append({'name':key,'model':value.model})
        if not providers: scopes = []
        return {'schema_version': 1, 'project_id': project, 'policy_version': policy['version'],
                'permission_mode': policy['mode'], 'scopes': scopes,
                'providers': providers,
                'policy_changes_allowed': False, 'host_configuration_required': not bool(scopes)}

    def preview(self, core, caller, project, template, total_calls, expires):
        if caller.role != 'controller': raise Denied('Owner controller required')
        policy = core._owned(caller.actor, project)
        cfg, _ = self.service._prepare(core, caller, project, caller, template, total_calls,
                                       expires, policy['version'], 'owner-review')
        if (policy['mode'] == 'read_only' or cfg['resource'] not in json.loads(policy['resources'])
                or cfg['auto_accept'] and policy['mode'] != 'full'):
            raise Denied('Current project permission approval required')
        worker = self.service.builds.worker
        workspace = worker.workspaces[(project, cfg['resource'])]
        profile = worker.profile(project, cfg['resource'], cfg['profile'])
        provider = self.service.builds.runtime.providers[cfg['provider']]
        plan = {'schema_version': 1, 'project_id': project, 'policy_version': policy['version'],
                'permission_mode': policy['mode'], 'template': cfg, 'total_calls': total_calls,
                'expires': expires, 'test_profile': asdict(profile),
                'model': self.service.builds.runtime.providers[cfg['provider']].model,
                'provider_settings': {key: getattr(provider, key, None) for key in
                                      ('timeout', 'max_output_tokens', 'thinking_level')},
                'selected_hashes': {p: workspace.read(p)['sha256'] for p in cfg['files']},
                'starts_work': False, 'changes_policy': False, 'credential': 'current-owner-controller'}
        if callable(getattr(provider,'review_settings',None)):
            plan['provider_binding']=provider.review_settings()
        # Bind the hidden native identity without returning its digest to the renderer.
        digest = hashlib.sha256(encode([caller.token_sha256, caller.role, plan]).encode()).hexdigest()
        return {'plan': plan, 'sha256': digest}

    def confirm(self, core, caller, project, template, total_calls, expires, expected_sha256, request_id):
        with core.transaction():
            if self._withdrawn(core, caller, project, request_id):
                raise Conflict('Owner approval intent was withdrawn')
            review = self.preview(core, caller, project, template, total_calls, expires)
            if review['sha256'] != expected_sha256: raise Conflict('Review the current connection scope')
            connection = self.service.create(core, caller, project, caller, template, total_calls, expires,
                                             review['plan']['policy_version'], 'owner-setup:' + request_id)
            workspace = self.service.builds.worker.workspaces[(project, template['resource'])]
            if (connection['template'] != review['plan']['template'] or
                    {p: workspace.read(p)['sha256'] for p in template['files']} != review['plan']['selected_hashes']):
                raise Conflict('Source or execution binding changed during confirmation')
            return connection

    def lookup(self, core, caller, project, request_id):
        if caller.role != 'controller': raise Denied('Owner controller required')
        core._owned(caller.actor, project)
        row = core.db.execute('SELECT id,delegate,delegate_role FROM coding_connections WHERE project=? AND request_id=?',
                              (project, 'owner-setup:' + request_id)).fetchone()
        if row is None: return {'connection': None, 'withdrawn': self._withdrawn(core, caller, project, request_id)}
        if row['delegate'] != caller.token_sha256 or row['delegate_role'] != caller.role:
            raise Denied('Connection belongs to a different credential')
        return {'connection': self.service.connection(core, caller, row['id']), 'withdrawn': False}

    def _subject(self, caller, project, request_id):
        return hashlib.sha256(encode([caller.token_sha256, caller.role, project, request_id]).encode()).hexdigest()

    def _withdrawn(self, core, caller, project, request_id):
        return core.db.execute("SELECT 1 FROM events WHERE project=? AND kind='coding_setup.withdrawn' AND subject=? LIMIT 1",
                               (project, self._subject(caller, project, request_id))).fetchone() is not None

    def withdraw(self, core, caller, project, request_id):
        with core.transaction():
            result = self.lookup(core, caller, project, request_id)
            if result['connection'] is not None: return {'withdrawn': False, 'connection': result['connection']}
            if not result['withdrawn']:
                core._event(project, 'coding_setup.withdrawn', self._subject(caller, project, request_id))
            return {'withdrawn': True, 'connection': None}

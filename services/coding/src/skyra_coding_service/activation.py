"""Owner-reviewed prepared-source activation; reuse canonical registry and worker."""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from jarvis_core.store import Conflict, Denied
from .canonical import encode
from skyra_coding.registry import ScaffoldRegistry
from skyra_coding.native import NativeExecutor, NativeProfile
from skyra_coding.workspace import digest, read_bytes
from skyra_coding.toolchains import executable_digest, verify_typescript, selected_typescript_argv, SELECTED_TYPESCRIPT_CONFIG


def checksum(value): return hashlib.sha256(encode(value).encode()).hexdigest()


class ActivationRegistry(ScaffoldRegistry):
    def __init__(self, source_setup, worker, credentials, enabled, typescript_toolchain=None):
        # Source state is created only through reviewed preparation, not here.
        self.typescript_toolchain = verify_typescript(typescript_toolchain) if typescript_toolchain is not None else None
        self.source_setup, self.worker, self.credentials = source_setup, worker, tuple(credentials)
        self.root = source_setup.root
        self.host_enabled = enabled
        self.lock = worker.registration_lock; self.loaded = set(); self.errors = {}

    @property
    def enabled(self):
        return self.host_enabled and self.worker is not None and isinstance(self.worker.sandbox, NativeExecutor)

    def options(self, core, caller, project):
        if caller.role != 'controller': raise Denied('Owner controller required')
        policy = core._owned(caller.actor, project)
        runtimes = {}
        if self.enabled:
            for profile in self.worker.sandbox.profiles.values():
                executable = Path(profile.argv[0])
                kind = {'python.exe': 'python-unittest', 'python3.exe': 'python-unittest', 'node.exe': 'node-test'}.get(executable.name.lower())
                if kind:
                    sha = executable_digest(str(executable)); identity = checksum([str(executable), sha, kind])
                    runtimes[identity] = {'id': identity, 'kind': kind, 'executable': str(executable), 'sha256': sha}
        if self.enabled and self.typescript_toolchain is not None:
            tools = verify_typescript(self.typescript_toolchain)
            identity = checksum(['node-typescript-selected-v1', tools])
            runtimes[identity] = {'id': identity, 'kind': 'node-typescript-selected-v1',
                                  'executable': tools['node'], 'sha256': tools['node_sha256'],
                                  'toolchain': tools}
        workers = [{'id': checksum([c.token_sha256, c.role]), 'name': c.actor + ' · background worker ' + checksum([c.token_sha256, c.role])[:8]} for c in self.credentials if c.role == 'worker' and c.actor == caller.actor]
        return {'version': 1, 'project_id': project, 'available': bool(runtimes and workers),
                'runtimes': list(runtimes.values()), 'workers': workers,
                'activations': [{'request_id': r['request_id'], 'preparation': r['preparation']} for r in core.db.execute('SELECT request_id,preparation FROM coding_source_activations WHERE project=? ORDER BY created DESC,rowid DESC LIMIT 20', (project,))],
                'permission_mode': policy['mode'], 'policy_version': policy['version'],
                'execution_isolation': 'trusted-windows-account'}

    def preview(self, core, caller, project, preparation, runtime_id, worker_id, mode, timeout):
        choices = self.options(core, caller, project)
        if not choices['available']: raise Denied('Owner-enabled native host runtimes and a worker credential are required')
        runtime = next((r for r in choices['runtimes'] if r['id'] == runtime_id), None)
        worker = next((w for w in choices['workers'] if w['id'] == worker_id), None)
        if runtime is None or worker is None: raise Denied('Choose an approved host runtime and worker')
        selected_worker = next(c for c in self.credentials if c.role == 'worker' and c.actor == caller.actor and checksum([c.token_sha256, c.role]) == worker_id)
        approved = set(selected_worker.projects) | {r['project'] for r in core.db.execute("SELECT project FROM coding_source_activations WHERE worker=? AND owner=? AND state='registered'", (selected_worker.token_sha256, caller.actor))} | {project}
        if len(approved) > 100: raise Conflict('Background worker project capacity reached')
        if mode not in {'ask', 'full'} or type(timeout) is not int or not 1 <= timeout <= 300:
            raise ValueError('Explicit permission mode and bounded test timeout required')
        result = self.source_setup.status(core, caller, project, preparation)['preparation']
        if not result or result['state'] != 'prepared' or result['reconciliation_required']:
            raise Conflict('Fresh intact prepared source selection required')
        plan = result['plan']; tests = plan['protected_paths']
        if runtime['kind'] == 'node-typescript-selected-v1':
            if SELECTED_TYPESCRIPT_CONFIG in {p.casefold() for p in plan['files']} or not any(p.startswith('src/') and p.endswith('.ts') for p in plan['files']):
                raise ValueError('Selected src/**/*.ts files and no reserved host config required')
            package = json.loads(read_bytes(self.root / plan['name'] / 'snapshot' / 'files', 'package.json')) if 'package.json' in plan['files'] else None
            if not isinstance(package, dict) or package.get('type') != 'module':
                raise ValueError('Selected package.json with type module required')
            argv = selected_typescript_argv(runtime['toolchain'], tests)
        elif runtime['kind'] == 'python-unittest':
            if any(not p.endswith('.py') or not all(part.isidentifier() for part in p[:-3].split('/')) for p in tests):
                raise ValueError('Python unittest requires importable .py test paths')
            bootstrap = "import os,sys,unittest;sys.path.insert(0,os.getcwd());unittest.main(module=None,argv=['unittest',*sys.argv[1:]])"
            argv = [runtime['executable'], '-I', '-c', bootstrap, *tests]
        else:
            if any(Path(p).suffix.lower() not in {'.js', '.cjs', '.mjs', '.ts'} for p in tests):
                raise ValueError('Node test requires JavaScript/TypeScript test paths')
            argv = [runtime['executable'], '--test', '--test-reporter=spec', '--', *tests]
        name = plan['name']; profile = NativeProfile('prepared-' + checksum([project, preparation])[:24], tuple(argv), tuple(tests), timeout)
        target = self.root / name
        config = {'kind': 'prepared-source', 'project': project, 'name': name, 'directory': str(target),
                  'preparation': preparation, 'plan_sha256': plan['admission_sha256'],
                  'workspace': 'workspace:' + name, 'source': 'source:' + name,
                  'source_directory': plan['directory'], 'selected': plan['files'], 'profile': asdict(profile),
                  'manifest_sha256': digest(read_bytes(target/'snapshot', 'manifest.json')),
                  'runtime': {'kind': 'fixed-executable-v1'}, 'executable_sha256': runtime['sha256']}
        if runtime['kind'] == 'node-typescript-selected-v1':
            config['runtime'] = {'kind': runtime['kind'], 'toolchain': runtime['toolchain'], 'test_paths': list(tests)}
        config = json.loads(encode(config))
        self._candidate(config)
        policy = core._owned(caller.actor, project)
        review = {'version': 1, 'project_id': project, 'preparation': preparation,
                  'config': config, 'runtime_id': runtime_id, 'worker_id': worker_id, 'mode': mode,
                  'policy_version': policy['version'], 'existing_resources': json.loads(policy['resources']),
                  'granted_resources': [config['workspace']], 'starts_work': False,
                  'native_access': 'current Windows account; no OS sandbox'}
        if runtime['kind'] == 'node-typescript-selected-v1':
            review['validation'] = {'typecheck': 'host-fixed strict src/**/*.ts', 'tests': 'selected protected Node tests',
                                    'project_scripts_executed': False, 'project_tsconfig_used': False,
                                    'dependencies_provisioned': False, 'generated_config': 'execution-temp-only'}
        return {'plan': review, 'sha256': checksum([caller.token_sha256, caller.role, review])}

    def confirm(self, core, caller, project, preparation, runtime_id, worker_id, mode, timeout, expected_sha256, request_id, allow_native_execution):
        if allow_native_execution is not True: raise Denied('Explicit native execution consent required')
        if caller.role != 'controller': raise Denied('Owner controller required')
        core._owned(caller.actor, project)
        with self.lock, core.transaction():
            prior = core.db.execute('SELECT * FROM coding_source_activations WHERE project=? AND request_id=?', (project, request_id)).fetchone()
            if prior:
                if prior['digest'] != expected_sha256: raise Conflict('Activation identity reused')
                return self.status(core, caller, project, request_id)
            if core.db.execute("SELECT 1 FROM events WHERE project=? AND kind='coding_activation.withdrawn' AND subject=?", (project, checksum([caller.token_sha256, caller.role, request_id]))).fetchone():
                raise Conflict('Activation intent was withdrawn')
            review = self.preview(core, caller, project, preparation, runtime_id, worker_id, mode, timeout)
            if review['sha256'] != expected_sha256: raise Conflict('Review current runtime, source and permissions')
            cfg = review['plan']['config']
            if core.db.execute('SELECT 1 FROM coding_source_activations WHERE project=? AND preparation=?', (project, preparation)).fetchone():
                raise Conflict('Prepared selection already activated; recover its activation')
            worker = next(c for c in self.credentials if c.role == 'worker' and c.actor == caller.actor and checksum([c.token_sha256, c.role]) == worker_id)
            core.db.execute('INSERT INTO coding_source_activations VALUES(?,?,?,?,?,?,?,?,?,?)',
                            (project, request_id, preparation, caller.actor, worker.token_sha256, expected_sha256,
                             encode(cfg), checksum(cfg), 'registered', core.clock()))
            resources = [*review['plan']['existing_resources'], cfg['workspace']]
            core.set_policy(caller.actor, project, mode, resources, expected_version=review['plan']['policy_version'])
            core._event(project, 'coding_source.activated', request_id)
        self.sync(core)
        return self.status(core, caller, project, request_id)

    def _source(self, config, target):
        from skyra_coding.admission import ProjectAdmission
        admission = ProjectAdmission({'project-' + config['project']: config['source_directory']}, self.root)
        plan, _ = admission.binding(config['name'], config['plan_sha256'])
        if plan['files'] != config['selected']: raise Conflict('Prepared source selection changed')
        return Path(config['source_directory'])

    def sync(self, core):
        if not self.enabled: return
        with self.lock:
            for row in core.db.execute("SELECT * FROM coding_source_activations WHERE state='registered' ORDER BY rowid"):
                identity = row['project'] + ':' + row['request_id']
                if identity in self.loaded or identity in self.errors: continue
                try:
                    cfg = json.loads(row['config'])
                    if checksum(cfg) != row['config_sha256'] or cfg['project'] != row['project']: raise Conflict('Activation integrity changed')
                    self.source_setup._binding(core, SimpleNamespace(role='controller', actor=row['owner']), row['project'])
                    workspace, profile, targets = self._candidate(cfg)
                    self._publish(cfg, workspace, profile, targets, identity)
                except (ValueError, OSError, KeyError, TypeError):
                    self.errors[identity] = 'Runtime/source registration requires reconciliation'

    def status(self, core, caller, project, request_id):
        if caller.role != 'controller': raise Denied('Owner controller required')
        core._owned(caller.actor, project)
        row = core.db.execute('SELECT config FROM coding_source_activations WHERE project=? AND request_id=?', (project, request_id)).fetchone()
        if row is None: return {'activation': None}
        identity = project + ':' + request_id
        return {'activation': {'project_id': project, 'request_id': request_id, 'active': identity in self.loaded,
                'reconciliation_required': identity in self.errors, 'config': json.loads(row['config']), 'starts_work': False}}

    def withdraw(self, core, caller, project, request_id, expected_sha256):
        if caller.role != 'controller': raise Denied('Owner controller required')
        with self.lock, core.transaction():
            core._owned(caller.actor, project)
            row = core.db.execute('SELECT digest FROM coding_source_activations WHERE project=? AND request_id=?', (project, request_id)).fetchone()
            if row:
                if row['digest'] != expected_sha256: raise Conflict('Activation review differs')
                return {'withdrawn': False, **self.status(core, caller, project, request_id)}
            subject = checksum([caller.token_sha256, caller.role, request_id])
            if not core.db.execute("SELECT 1 FROM events WHERE project=? AND kind='coding_activation.withdrawn' AND subject=?", (project, subject)).fetchone():
                core._event(project, 'coding_activation.withdrawn', subject)
            return {'withdrawn': True, 'activation': None}

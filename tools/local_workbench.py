"""Persistent real-project workbench host; execution remains separately configured.

Default mode has no provider or execution. Explicit reviewed E2E mode loads the
shared engine and a separately recorded bounded grant, never a fixture provider.
Starting the host submits no task. State and protected credentials stay outside
the repository. Source promotion and Git operations are never automatic.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

PRODUCT = Path(__file__).resolve().parents[1]
JARVIS = PRODUCT.parent / 'skyra-jarvis'
DOCUMENT_PYTHON = PRODUCT / '.runtime/document-reader-env/Scripts/python.exe'
if DOCUMENT_PYTHON.is_file():os.environ.setdefault('SKYRA_FILE_READER_PYTHON',str(DOCUMENT_PYTHON))
for directory in (JARVIS / 'services/core/src', JARVIS / 'apps/desktop',
                  JARVIS / 'packages/agent-runtime/src', JARVIS / 'workers/coding/src',
                  PRODUCT / 'services/coding/src', PRODUCT / 'packages/file-skills/src'):
    # Development workbench uses this checkout's shared SDK, not an older wheel
    # left in the separate application interpreter. Distribution uses built wheels.
    sys.path.insert(0, str(directory))


def scope_provider(root, directory, selected, item, project, source, key_resolver):
    """Create an explicit binding; registering code alone never authorizes Gemini."""
    sys.path.insert(0, str(JARVIS / 'workers/coding'))
    import build_e2e
    from jarvis_runtime.providers import OnlineProvider
    choice = item.get('online_provider', selected['online_provider'])
    if choice not in {'groq', 'gemini'}:
        raise ValueError('Explicit supported provider required')
    settings = build_e2e.provider_settings({'online_provider': choice})
    output_limit = 4096
    context_limit = item.get('max_context_bytes', selected.get('max_context_bytes', 12000))
    views = item.get('source_views', selected.get('source_views'))
    thinking_level = settings['thinking_level']
    if choice == 'gemini':
        thinking_level = item.get('thinking_level', thinking_level)
        if thinking_level not in {'minimal', 'low', 'medium', 'high'}:
            raise ValueError('Supported Gemini thinking level required')
    if choice == 'gemini' or item.get('grant') is not None:
        if type(item.get('grant')) is not str:
            raise ValueError('An explicit Gemini grant is required' if choice == 'gemini' else 'An explicit provider grant is required')
        grant_path = (root / item['grant']).resolve()
        if not grant_path.is_relative_to(root.resolve()) or grant_path.stat().st_size > 16384:
            raise ValueError('Private bounded provider grant required')
        grant = json.loads(grant_path.read_text(encoding='utf-8'))
        if (grant.get('provider') != choice or grant.get('project') != project
                or grant.get('source') != str(source.resolve()) or grant.get('model') != settings['model']
                or type(grant.get('maximum_calls')) is not int or not 1 <= grant['maximum_calls'] <= 64
                or type(grant.get('max_output_tokens')) is not int or not 256 <= grant['max_output_tokens'] <= 32768
                or grant.get('max_context_bytes') != context_limit):
            raise ValueError('Provider grant does not match the reviewed scope')
        output_limit = grant['max_output_tokens']
        if not isinstance(views, dict):
            raise ValueError('An explicit bounded source view is required for this grant')
    provider = build_e2e.AuditedProvider(OnlineProvider(choice, settings['model'],
        key_resolver(settings['key_env']), timeout=90, max_output_tokens=output_limit,
        thinking_level=thinking_level), directory)
    if views is not None:
        provider = build_e2e.SourceWindowProvider(provider, directory, views,
            max_context_bytes=context_limit,
            max_diagnostic_bytes=item.get('max_diagnostic_bytes', selected.get('max_diagnostic_bytes')))
    return provider


def register_additional_scope(root, directory, selected, item, project, source, key_resolver, workers, providers, engine):
    """A stale optional execution scope must not disable read-only history or other scopes."""
    name = item['provider']
    try:
        scoped = scope_provider(root, directory, selected, item, project, source, key_resolver)
        additional = None
        if item.get('provider_only') is True:
            identity = (project, selected.get('resource', 'workspace:e2e'))
            matches = [w.workspaces[identity] for w in workers if identity in w.workspaces]
            if len(matches) != 1 or matches[0].directory != (directory / 'snapshot').resolve():
                raise ValueError('Provider alias must bind an already registered exact snapshot')
        else:
            additional, _ = engine.runtime_for_scope(directory, scoped)
    except (ValueError, OSError) as exc:
        reason = 'reviewed_dependency_changed' if str(exc) == 'Reviewed installed dependency changed' else 'reviewed_scope_validation_failed'
        print(json.dumps(dict(event='coding_scope.unavailable', provider=name[:128], reason=reason)), file=sys.stderr)
        return False
    if additional is not None: workers.append(additional.worker)
    providers[name] = scoped
    return True


def main():
    ocr=Path('C:/Program Files/Tesseract-OCR/tesseract.exe')
    if ocr.is_file():os.environ.setdefault('SKYRA_OCR_EXECUTABLE',str(ocr))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path)
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8127)
    parser.add_argument('--reviewed-e2e', action='store_true',
                        help='Load an existing, explicitly approved E2E session scope; no work is submitted')
    parser.add_argument('--reviewed-auto-scope', type=Path,
                        help='Load a prepared private E2E snapshot with the approved Auto route')
    args = parser.parse_args()
    if os.name != 'nt' or not os.environ.get('LOCALAPPDATA'):
        parser.error('Windows protected user storage is required')
    if not 1024 <= args.port <= 65535:
        parser.error('Invalid loopback port')
    from bootstrap import initialize
    from jarvis_core import Core
    from jarvis_core.api import Credential, create_app
    from skyra_coding_service import workspaces
    import uvicorn

    root = (args.state or Path(os.environ['LOCALAPPDATA']) /
            'SkyraTech/CodingAgent/Workbench').resolve()
    if not root.exists():
        initialize(root, args.port)
    config = json.loads((root / 'desktop.json').read_text(encoding='utf-8'))
    if config['port'] != args.port:
        parser.error('Existing state uses a different port; refuse to replace it')
    entries = json.loads((root / 'auth.json').read_text(encoding='utf-8'))
    credentials = [Credential(e['token_sha256'], e['actor'], e['role'],
                              frozenset(e.get('projects', []))) for e in entries]
    owner = next(c for c in credentials if c.role == 'controller')
    database = root / 'core.sqlite3'
    core = Core(database)
    try:
        review = workspaces.preview(core, owner, str(args.project.resolve()),
                                    'Skyra E2E Suite')
        request_id = 'workbench-folder-' + review['sha256']
        registration = workspaces.register(core, owner, str(args.project.resolve()),
                                           'Skyra E2E Suite', review['sha256'], request_id)
        project = registration['project_id']
        # Create once; restarts preserve both the project and its conversation.
        marker = root / 'supervision-session.json'
        if not marker.exists():
            conversation = core.create_conversation(owner.actor, project)
            core.append_message(owner.actor, conversation, 'tool',
                'Supervisor (Codex): This is the real Skyra E2E Suite project. '
                'Next task: duplicate a test case in the dashboard, preserving '
                'independent steps, unique IDs, save guards and responsive layout. '
                'Preparation only: no model request or implementation has run. '
                'Execution access and a fresh bounded provider grant are pending.',
                'supervision-initial-context')
            with marker.open('x', encoding='utf-8') as stream:
                json.dump({'project': project, 'conversation': conversation,
                           'source': str(args.project.resolve())}, stream, indent=2)
    finally:
        core.close()
    # Native transport accepts only the encrypted controller credential.
    connection = root / 'connection.json'
    if not connection.exists():
        with connection.open('x', encoding='utf-8') as stream:
            json.dump({'port': args.port,
                       'controller_token_dpapi': config['controller_token_dpapi']}, stream)
    runtime = None
    if args.reviewed_e2e and args.reviewed_auto_scope:
        parser.error('Choose one reviewed execution mode')
    if args.reviewed_auto_scope:
        sys.path.insert(0, str(JARVIS / 'workers/coding'))
        import build_e2e
        from types import SimpleNamespace
        from skyra_coding_service.credentials import CredentialVault
        from skyra_coding_service.model_bindings import BindingStore, restore_auto_routes
        from skyra_coding_service.online_provider import create_online_provider
        from skyra_coding_service.postgres import Database, private_dsn
        from bootstrap import protect

        scope = args.reviewed_auto_scope.resolve()
        if scope == root or not scope.is_relative_to(root):
            parser.error('Auto execution scope must be inside private workbench state')
        selected = json.loads((scope / 'session.json').read_text(encoding='utf-8'))
        if selected['project'] != project or not selected.get('source_views'):
            parser.error('Auto execution requires a project-matched bounded source projection')
        db = Database(private_dsn(root))
        approved = SimpleNamespace(providers={})
        aliases = restore_auto_routes(root / 'auto-model-routes.json', approved, BindingStore(db),
                                      CredentialVault(db, protect), owner.actor, create_online_provider)
        alias = aliases.get(project)
        if alias is None:
            parser.error('The E2E project has no approved Auto route')
        scoped = build_e2e.LineAnchoredSourceProvider(
            approved.providers[alias], scope, selected['source_views'],
            max_context_bytes=selected['max_context_bytes'],
            max_diagnostic_bytes=selected['max_diagnostic_bytes'],
        )
        runtime, _ = build_e2e.runtime_for_scope(scope, scoped)
        workspace = runtime.worker.workspaces[(project, selected['resource'])]
        scoped.syntax_check = lambda originals, patches: build_e2e.candidate_typescript_check(
            selected['toolchain'], originals, patches,
            dashboard_workspace=workspace if selected['test_driver']=='tests/frontend-run.mjs' else None)
        runtime.providers = {alias: scoped}
    if args.reviewed_e2e:
        sys.path.insert(0, str(JARVIS / 'workers/coding'))
        import build_e2e
        from dotenv import dotenv_values
        from jarvis_runtime.providers import OnlineProvider
        cfg = json.loads((root / 'session.json').read_text(encoding='utf-8'))
        grant = json.loads((root / 'provider-grant.json').read_text(encoding='utf-8'))
        if (cfg['project'] != project or cfg['online_provider'] != 'groq'
                or type(grant['maximum_calls']) is not int
                or not 1 <= grant['maximum_calls'] <= 64
                or grant['max_output_tokens'] != 4096
                or grant['source'] != str(args.project.resolve())
                or cfg['max_calls'] > grant['maximum_calls']):
            raise ValueError('Reviewed provider scope does not match this project')
        settings = build_e2e.provider_settings(cfg)
        key = dotenv_values(JARVIS / '.env').get(settings['key_env'])
        provider = build_e2e.AuditedProvider(OnlineProvider('groq', settings['model'],
            key, timeout=90, max_output_tokens=4096), root)
        if cfg.get('source_views') is not None:
            provider = build_e2e.SourceWindowProvider(provider, root, cfg['source_views'],
                max_context_bytes=cfg.get('max_context_bytes', 24000),
                max_diagnostic_bytes=cfg.get('max_diagnostic_bytes'))
        state, runtime, _, _ = build_e2e.connect(root, provider)
        state.close()
        registry = root / 'supervision-scopes.json'
        if registry.exists():
            from skyra_coding import FileWorker
            from skyra_coding.native import NativeExecutor
            from jarvis_runtime import RepairRuntime
            workers = [runtime.worker]
            providers = dict(runtime.providers)
            scopes = json.loads(registry.read_text(encoding='utf-8'))
            if not isinstance(scopes, list) or not 1 <= len(scopes) <= 12:
                raise ValueError('Bounded reviewed scope registry required')
            for item in scopes:
                directory = (root / item['directory']).resolve()
                if not directory.is_relative_to(root) or directory == root:
                    raise ValueError('Scope must be inside private workbench state')
                name = item['provider']
                if type(name) is not str or name in providers:
                    raise ValueError('Distinct provider binding required for each scope')
                selected = json.loads((directory / 'session.json').read_text(encoding='utf-8'))
                if selected['project'] != project:
                    raise ValueError('Scope belongs to another project')
                register_additional_scope(root, directory, selected, item, project,
                    args.project, dotenv_values(JARVIS / '.env').get, workers, providers, build_e2e)
            registrations, profiles, targets = {}, {}, []
            for worker in workers:
                for identity, workspace in worker.workspaces.items():
                    if identity in registrations:
                        raise ValueError('Scope resource already registered')
                    registrations[identity] = workspace
                for name, profile in worker.sandbox.profiles.items():
                    if name in profiles:
                        raise ValueError('Scope profile already registered')
                    profiles[name] = profile
                targets.extend(dict(project_id=project_id, resource_id=target,
                    workspace_resource=value[0], directory=str(value[1]))
                    for (project_id, target), value in worker.delivery.targets.items())
            combined = FileWorker(registrations, root / 'evidence',
                NativeExecutor(list(profiles.values()), owner_enabled=True), targets)
            for worker in workers:
                combined.profile_bindings.update(worker.profile_bindings)
                combined.interpreter_bindings.update(worker.interpreter_bindings)
                combined.toolchain_bindings.update(worker.toolchain_bindings)
            runtime = RepairRuntime(combined, providers, skills=list(runtime.skills.values()))
    if runtime is not None:
        from skyra_coding_service.reviewed_worker import ReviewedFileWorker
        from skyra_coding.workflow import CodingWorkflow
        runtime.worker=ReviewedFileWorker.adapt(runtime.worker)
        runtime.workflow=CodingWorkflow(runtime.worker)
    from skyra_coding_service.observability import LogHub, LoggedApplication
    logging = LogHub(root / 'logs')
    from skyra_coding_service.project_chat import ProjectConversation
    chat_runtime = ProjectConversation(runtime.providers if runtime and not args.reviewed_auto_scope else {})
    if runtime is not None and not args.reviewed_auto_scope:
        chat_runtime.providers = runtime.providers
    app = create_app(database, credentials,
                file_worker=runtime.worker if runtime else None,
                repair_runtime=runtime, unattended_enabled=bool(runtime), conversation_runtime=chat_runtime)
    from skyra_coding_service.attachments_api import install_attachments
    install_attachments(app, database)
    if DOCUMENT_PYTHON.is_file():
        from skyra_coding_service.document_host import install_document_host
        renderer = None
        office = PRODUCT / '.runtime/libreoffice-26.8.1/extracted/program/soffice.com'
        if office.is_file() and hashlib.sha256(office.read_bytes()).hexdigest() == 'df5ddd2d93b29160e2ef6eee089d996db4312541d835f9b1a85d022855fb166c':
            from skyra_file_skills.document_agent.rendering import LibreOfficeRenderer
            renderer = LibreOfficeRenderer(str(office), str(DOCUMENT_PYTHON), version='26.8.1')
        chat_runtime.document_host = install_document_host(app, database, root, str(DOCUMENT_PYTHON), renderer=renderer)
    from skyra_coding_service.chat_dispatch import install_chat_dispatch
    chat_dispatcher=install_chat_dispatch(app,database,chat_runtime)
    from skyra_coding_service.goal_api import install_goal_routes
    goal_manager=install_goal_routes(app,database,chat_runtime,chat_dispatcher)
    from skyra_coding_service.goal_supervisor import install_goal_supervisor
    install_goal_supervisor(app,goal_manager,credentials)
    from skyra_coding_service.proposal_api import install_proposal_routes
    proposal_review=install_proposal_routes(app,database,runtime.worker if runtime else None,credentials)
    chat_runtime.verification_observer=proposal_review.observe
    chat_runtime.verification_service=proposal_review
    from skyra_coding_service.postgres import Database, private_dsn
    from skyra_coding_service.provider_catalog import ProviderCatalogue
    from skyra_coding_service.provider_catalog_api import install_provider_catalog
    catalogue = None
    vault = None
    models = None
    bindings = None
    auto_routes = {}
    if (root / 'postgres.json').exists():
        db = Database(private_dsn(root))
        catalogue = ProviderCatalogue(db)
        from bootstrap import protect
        from skyra_coding_service.credentials import CredentialVault
        vault = CredentialVault(db, protect)
        from skyra_coding_service.model_catalog import ModelCatalogue
        models = ModelCatalogue(db, vault)
        from skyra_coding_service.model_bindings import BindingStore,register_bindings,restore_auto_routes
        bindings = BindingStore(db)
        from skyra_coding_service.online_provider import create_online_provider
        from skyra_coding_service.postgres import DatabaseUnavailable
        if runtime is not None and not args.reviewed_auto_scope:
            try:register_bindings(runtime,bindings,vault,owner.actor,create_online_provider)
            except DatabaseUnavailable:pass  # Legacy bindings stay usable; catalogue APIs report unavailability.
        auto_routes = restore_auto_routes(root / 'auto-model-routes.json', chat_runtime, bindings, vault,
                                          owner.actor, create_online_provider)
    install_provider_catalog(app, catalogue, vault, models)
    from skyra_coding_service.model_bindings_api import install_model_bindings
    def catalogue_provider_factory(*args,**settings):
        from skyra_coding_service.online_provider import create_online_provider
        return create_online_provider(*args,**settings)
    install_model_bindings(app,bindings,vault,None if args.reviewed_auto_scope else runtime,database,catalogue_provider_factory,
                           chat_runtime=chat_runtime,auto_routes=auto_routes)
    try:
        uvicorn.run(LoggedApplication(app, logging), host='127.0.0.1',
                    port=args.port, access_log=False, log_level='warning',
                    proxy_headers=False, limit_concurrency=32, timeout_keep_alive=5)
    finally:
        logging.close()


if __name__ == '__main__':
    main()

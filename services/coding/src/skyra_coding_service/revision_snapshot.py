"""Host-derived private revision copies; no reset, deletion or resource expansion."""
import hashlib

# Primary Coding Agent errors and tools (explicit standalone imports)
from .canonical import encode
from .workspaces import _directory

# Legacy Jarvis compatibility boundary (targeting solely ModuleNotFoundError for standalone decoupling)
try:
    from jarvis_core import Conflict
except ModuleNotFoundError as e:
    if e.name is None or (e.name != "jarvis_core" and not e.name.startswith("jarvis_core.")):
        raise
    from .errors import Conflict
from .errors import Conflict as CodingConflict

try:
    from skyra_coding import FileWorker, Workspace
except ModuleNotFoundError as e:
    if e.name is None or (e.name != "skyra_coding" and not e.name.startswith("skyra_coding.")):
        raise
    FileWorker = None
    Workspace = None


def digest(value):return hashlib.sha256(encode(value).encode()).hexdigest()


def destination(worker,project,proposal):
    _directory(str(worker.evidence_root))
    return worker.evidence_root/'review-snapshots'/digest([project,proposal])


def resolve(worker,project,proposal,plan):
    base=worker.workspaces[(project,plan['resource'])]
    if 'snapshot_kind' not in plan:return base
    if plan['snapshot_kind']!='private_revision' or plan['registered_workspace_sha256']!=digest(str(base.directory)):
        raise Conflict('Registered revision scope changed')
    path=destination(worker,project,proposal)
    if plan['workspace_sha256']!=digest(str(path)):raise Conflict('Revision destination changed')
    _directory(str(path));_directory(str(path/'files'));_directory(str(path/'baseline'))
    from skyra_coding.workspace import read_bytes
    read_bytes(path,'manifest.json')
    workspace=Workspace(path)
    evolved='baseline_delivery_task_id' in plan
    if workspace.selected!=base.selected or workspace.create_paths!=base.create_paths or digest(workspace.original_hashes)!=plan['baseline_sha256'] or (not evolved and workspace.original_hashes!=base.original_hashes):
        raise Conflict('Revision manifest changed')
    if evolved:
        from .proposal_review import ID
        reference=plan['baseline_delivery_task_id']
        if not isinstance(reference,str) or not ID.fullmatch(reference):raise Conflict('Invalid baseline delivery identity')
        if 'baseline_recovery_id' in plan and (not isinstance(plan['baseline_recovery_id'],str) or not ID.fullmatch(plan['baseline_recovery_id'])):raise Conflict('Invalid baseline recovery identity')
        profile=worker.profile(project,plan['resource'],plan['profile'])
        if any(workspace.original_hashes[name]!=base.original_hashes[name] for name in profile.protected_paths):raise Conflict('Protected baseline changed')
    for name,checksum in workspace.original_hashes.items():
        if checksum=='absent':
            from skyra_coding.workspace import checked
            if checked(workspace.baseline,name).exists():raise Conflict('Revision baseline changed')
        elif hashlib.sha256(read_bytes(workspace.baseline,name)).hexdigest()!=checksum:
            raise Conflict('Revision baseline changed')
    return workspace


def materialize(worker,project,proposal,plan,source):
    if 'snapshot_kind' not in plan:return resolve(worker,project,proposal,plan)
    path=destination(worker,project,proposal);parent=path.parent
    if not parent.exists():parent.mkdir(exist_ok=True)
    _directory(str(parent))
    base=worker.workspaces[(project,plan['resource'])]
    # A crash before database admission may leave a clean copy. Never remove or overwrite it.
    if not path.exists():
        Workspace.snapshot(source,path,[p for p in base.selected if p not in base.create_paths],base.create_paths)
    workspace=resolve(worker,project,proposal,plan)
    if any(workspace.read(p)['sha256']!=sha for p,sha in workspace.original_hashes.items()):
        raise Conflict('Revision copy requires reconciliation')
    return workspace


def scoped_worker(worker,project,resource,workspace):
    targets=[{'project_id':p,'resource_id':target,'workspace_resource':binding[0],'directory':str(binding[1])}
             for (p,target),binding in worker.delivery.targets.items()]
    spaces=dict(worker.workspaces);spaces[(project,resource)]=workspace
    view=FileWorker(spaces,worker.evidence_root,worker.sandbox,targets)
    for name in ['profile_bindings','interpreter_bindings','toolchain_bindings']:
        getattr(view,name).update(getattr(worker,name))
    return view

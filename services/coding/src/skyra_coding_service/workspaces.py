"""Owner-reviewed folder bookmarks, deliberately independent of execution grants.

Inspect directory identity only: no source reads, recursive scans or project code.
Host-approved admission/protected test configuration remains a separate boundary.
"""
import hashlib
import os
from pathlib import Path
import stat

try:
    from jarvis_core.store import Conflict as JarvisConflict, Denied as JarvisDenied
except ImportError:
    JarvisConflict = None
    JarvisDenied = None

from .canonical import encode
from .errors import Conflict as LocalConflict, Denied as LocalDenied
from .store.coding_store import CodingStore


def _exceptions(core):
    if isinstance(core, CodingStore):
        return LocalConflict, LocalDenied
    return (JarvisConflict or LocalConflict), (JarvisDenied or LocalDenied)


def _directory(value):
    if type(value) is not str or not value.strip() or len(value) > 4096:
        raise ValueError('Absolute local project directory required')
    path = Path(value)
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Absolute local project directory required')
    # UNC/device paths and junctions/symlinks are not silently followed.
    if str(path).startswith(('\\\\', '//')):
        raise ValueError('Local project directory required')
    for part in [path, *path.parents]:
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            raise ValueError('Linked project directory requires separate host review')
    path = path.resolve(strict=True)
    if not path.is_dir() or path == Path(path.anchor) or path == Path.home():
        raise ValueError('Select a project directory, not a drive or home directory')
    info = path.stat()
    return path, {'device': info.st_dev, 'inode': info.st_ino}


def preview(core, caller, directory, name):
    Conflict, Denied = _exceptions(core)
    if caller.role != 'controller':
        raise Denied('Workspace onboarding requires the owner controller')
    if type(name) is not str or not 1 <= len(name.strip()) <= 256:
        raise ValueError('Project name required')
    try:
        path, identity = _directory(directory)
    except OSError as exc:
        raise Conflict('Project directory is unavailable; select it again') from exc
    plan = {'version': 1, 'directory': os.path.normcase(str(path)),
            'name': name.strip(), 'identity': identity, 'mode': 'read_only',
            'execution_enabled': False, 'source_access_granted': False}
    row = core.db.execute('SELECT project,owner,identity FROM coding_workspaces WHERE directory=?',
                          (plan['directory'],)).fetchone()
    if row and row['owner'] != caller.actor:
        raise Denied('Directory is already registered to another owner')
    if row and row['identity'] != encode(identity):
        raise Conflict('Registered directory identity changed; host review required')
    existing = row['project'] if row else None
    if not row and not isinstance(core, CodingStore):
        # Preserve history for host-admitted projects predating this catalogue.
        # Read only stored registration metadata, not any source files.
        registrations = core.db.execute("SELECT r.project,json_extract(r.config,'$.source_directory') AS directory FROM scaffold_registrations r JOIN projects p ON p.id=r.project WHERE p.owner=? AND json_extract(r.config,'$.kind')='existing-project'", (caller.actor,)).fetchall()
        matches = {r['project'] for r in registrations if type(r['directory']) is str
                   and os.path.normcase(r['directory']) == plan['directory']}
        if len(matches) > 1:
            raise Conflict('Folder belongs to multiple registered projects; choose the existing project explicitly')
        existing = next(iter(matches), None)
        if existing and core.db.execute('SELECT 1 FROM coding_workspaces WHERE project=?', (existing,)).fetchone():
            raise Conflict('Existing project already has another folder binding; host review required')
    plan['existing_project'] = existing
    if existing:
        plan['mode'] = core._owned(caller.actor, existing)['mode']
    digest = hashlib.sha256(encode(plan).encode()).hexdigest()
    return {'plan': plan, 'sha256': digest, 'existing_project': existing}


def register(core, caller, directory, name, expected_sha256, request_id, open_chat=False):
    Conflict, Denied = _exceptions(core)
    if caller.role != 'controller':
        raise Denied('Workspace onboarding requires the owner controller')
    if type(request_id) is not str or not 1 <= len(request_id) <= 256:
        raise ValueError('Stable workspace request identity required')
    if type(open_chat) is not bool:
        raise ValueError('Explicit chat selection required')
    def receipt(project, created):
        result = {'project_id': project, 'created': created, 'execution_enabled': False}
        if open_chat:
            event = 'workspace.chat:' + hashlib.sha256(encode([caller.actor, request_id]).encode()).hexdigest()
            row = core.db.execute('SELECT subject FROM events WHERE project=? AND kind=?', (project, event)).fetchone()
            conversation = row['subject'] if row else core.create_conversation(caller.actor, project)
            if not row: core._event(project, event, conversation)
            result['conversation_id'] = conversation
        return result
    with core.transaction():
        old = core.db.execute('SELECT project,digest FROM coding_workspace_requests WHERE owner=? AND request_id=?',
                              (caller.actor, request_id)).fetchone()
        if old and old['digest'] != expected_sha256:
            raise Conflict('Workspace request identity already used for another review')
        if old:
            return receipt(old['project'], False)
        review = preview(core, caller, directory, name)
        if review['sha256'] != expected_sha256:
            raise Conflict('Review the current project directory before registration')
        created = review['existing_project'] is None
        project = review['existing_project'] or core.create_project(caller.actor, review['plan']['name'])
        if isinstance(core, CodingStore):
            try:
                core.get_workspace(caller.actor, project)
            except (LocalConflict, JarvisConflict):
                core.register_workspace(caller.actor, project, review['plan']['directory'],
                                        encode(review['plan']['identity']), request_id=None,
                                        digest=expected_sha256)
        else:
            if not core.db.execute('SELECT 1 FROM coding_workspaces WHERE project=?', (project,)).fetchone():
                core.db.execute('INSERT INTO coding_workspaces VALUES(?,?,?,?,?)',
                                (project, caller.actor, review['plan']['directory'],
                                 encode(review['plan']['identity']), core.clock()))
                core._event(project, 'workspace.registered', project)
        core.db.execute('INSERT INTO coding_workspace_requests VALUES(?,?,?,?)',
                        (caller.actor, request_id, expected_sha256, project))
        return receipt(project, created)


def get(core, caller, project):
    Conflict, Denied = _exceptions(core)
    if caller.role != 'controller':
        raise Denied('Workspace metadata requires the owner controller')
    if isinstance(core, CodingStore):
        core.verify_project_ownership(caller.actor, project)
        try:
            ws = core.get_workspace(caller.actor, project)
        except (LocalConflict, JarvisConflict):
            return {'workspace': None}
        try:
            _, identity = _directory(ws['directory'])
            available = encode(identity) == ws['identity']
        except (OSError, ValueError):
            available = False
        return {'workspace': {'directory': ws['directory'], 'available': available,
                              'execution_enabled': False, 'source_access_granted': False}}
    else:
        core._owned(caller.actor, project)
        row = core.db.execute('SELECT directory,identity FROM coding_workspaces WHERE project=?', (project,)).fetchone()
        if not row:
            return {'workspace': None}
        try:
            _, identity = _directory(row['directory'])
            available = encode(identity) == row['identity']
        except (OSError, ValueError):
            available = False
        return {'workspace': {'directory': row['directory'], 'available': available,
                              'execution_enabled': False, 'source_access_granted': False}}

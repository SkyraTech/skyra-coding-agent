"""Owned chat presentation metadata; never task, message or permission mutation."""
import hashlib
import json
import unicodedata

try:
    from jarvis_core import Conflict as JarvisConflict, Denied as JarvisDenied
except ImportError:
    JarvisConflict = None
    JarvisDenied = None

from .errors import Conflict as LocalConflict, Denied as LocalDenied
from .store.coding_store import CodingStore


def _exceptions(core):
    if isinstance(core, CodingStore):
        return LocalConflict, LocalDenied
    return (JarvisConflict or LocalConflict), (JarvisDenied or LocalDenied)


def title(value):
    value = ''.join(char for char in value if not unicodedata.category(char).startswith('C') or char.isspace())
    return ' '.join(value.split())[:120]


def _chat(core, conversation):
    row = core.db.execute(
        "SELECT c.id,cm.title,COALESCE(cm.pinned,0) pinned,COALESCE(cm.archived,0) archived,"
        "COALESCE(cm.revision,0) revision,(SELECT COUNT(*) FROM messages WHERE conversation=c.id) message_count,"
        "(SELECT substr(content,1,512) FROM messages WHERE conversation=c.id AND role='user' ORDER BY id LIMIT 1) automatic_title "
        "FROM conversations c LEFT JOIN coding_chat_metadata cm ON cm.conversation=c.id WHERE c.id=?",
        (conversation,)).fetchone()
    return dict(id=row['id'], title=row['title'] or title(row['automatic_title'] or '') or 'New chat',
                custom_title=row['title'] is not None, pinned=bool(row['pinned']),
                archived=bool(row['archived']), revision=row['revision'], message_count=row['message_count'])


def catalog(core, actor, project, search='', archived=False, limit=50):
    if (not isinstance(search, str) or len(search) > 120 or type(archived) is not bool
            or type(limit) is not int or not 1 <= limit <= 100):
        raise ValueError('Bounded chat search required')
    if isinstance(core, CodingStore):
        return core.list_chats(actor, project, search=search, archived=archived, limit=limit)
    core.db.execute('SAVEPOINT coding_chat_catalog')
    try:
        return _catalog(core, actor, project, search, archived, limit)
    finally:
        core.db.execute('RELEASE coding_chat_catalog')


def _catalog(core, actor, project, search, archived, limit):
    core._owned(actor, project)
    # Limit is applied after matching so older matching titles remain discoverable.
    # Canonical conversation index bounds each message lookup; no content is copied.
    rows = core.db.execute(
        "SELECT c.id FROM conversations c LEFT JOIN coding_chat_metadata cm ON cm.conversation=c.id "
        "WHERE c.project=? AND COALESCE(cm.archived,0)=? "
        "ORDER BY COALESCE(cm.pinned,0) DESC,MAX("
        "COALESCE((SELECT MAX(e.id) FROM events e WHERE e.project=c.project AND e.kind='conversation.created' AND e.subject=c.id),0),"
        "COALESCE((SELECT MAX(e.id) FROM events e JOIN messages m ON e.subject=CAST(m.id AS TEXT) WHERE e.project=c.project AND e.kind='message.appended' AND m.conversation=c.id),0)) DESC,c.rowid DESC",
        (project, int(archived)))
    matches = []
    needle = search.strip().casefold()
    for row in rows:
        chat = _chat(core, row['id'])
        if needle in chat['title'].casefold():
            matches.append(chat)
            if len(matches) > limit: break
    return {'project_id': project, 'chats': matches[:limit], 'has_more': len(matches) > limit}


def update(core, actor, conversation, request_id, expected_revision, **changes):
    Conflict, Denied = _exceptions(core)
    if isinstance(core, CodingStore):
        return core.update_chat_metadata(actor, conversation, request_id, expected_revision, **changes)
    if (not isinstance(request_id, str) or not 1 <= len(request_id) <= 128
            or type(expected_revision) is not int or not 0 <= expected_revision <= 9007199254740991
            or not changes or not set(changes) <= {'title', 'pinned', 'archived'}):
        raise ValueError('Invalid chat update')
    if 'title' in changes and changes['title'] is not None:
        value = changes['title']
        if (not isinstance(value, str) or not 1 <= len(value) <= 120 or not value.strip()
                or any(unicodedata.category(char).startswith('C') for char in value)):
            raise ValueError('Invalid chat title')
        changes['title'] = title(value)
    for key in ('pinned', 'archived'):
        if key in changes and type(changes[key]) is not bool: raise ValueError('Invalid chat flag')
    payload = json.dumps([expected_revision, changes], sort_keys=True, separators=(',', ':'))
    digest = hashlib.sha256(payload.encode()).hexdigest()
    with core.transaction():
        project = core.conversation_project(actor, conversation)
        prior = core.db.execute('SELECT digest,result FROM coding_chat_requests WHERE conversation=? AND request_id=?',
                                (conversation, request_id)).fetchone()
        if prior:
            if prior['digest'] != digest:
                raise Conflict('Chat request identity reused')
            return json.loads(prior['result'])
        current = _chat(core, conversation)
        if current['revision'] != expected_revision:
            raise Conflict('Chat changed; refresh before editing')
        stored = core.db.execute('SELECT title FROM coding_chat_metadata WHERE conversation=?', (conversation,)).fetchone()
        values = dict(title=stored['title'] if stored else None, pinned=current['pinned'], archived=current['archived'])
        values.update(changes)
        core.db.execute('INSERT INTO coding_chat_metadata(conversation,title,pinned,archived,revision,updated) VALUES(?,?,?,?,?,?) '
                        'ON CONFLICT(conversation) DO UPDATE SET title=excluded.title,pinned=excluded.pinned,archived=excluded.archived,revision=excluded.revision,updated=excluded.updated',
                        (conversation, values['title'], int(values['pinned']), int(values['archived']), expected_revision+1, core.clock()))
        result = _chat(core, conversation)
        core.db.execute('INSERT INTO coding_chat_requests VALUES(?,?,?,?)',
                        (conversation, request_id, digest, json.dumps(result, sort_keys=True)))
        core._event(project, 'coding.chat_updated', conversation)
        return result


def info(core, actor, project, conversation):
    Conflict, Denied = _exceptions(core)
    if isinstance(core, CodingStore):
        return core.get_chat_info(actor, project, conversation)
    core._owned(actor, project)
    if core.conversation_project(actor, conversation) != project:
        raise Denied('Chat outside project')
    return {'project_id': project, 'chat': _chat(core, conversation)}

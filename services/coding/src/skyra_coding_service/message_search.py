"""Owned literal message search. No inference, transcript mutation or search-term logs."""
from .chats import _chat


def _snippet(content, needle):
    position = content.casefold().find(needle)
    folded = 0
    start = 0
    for index, char in enumerate(content):
        folded += len(char.casefold())
        if folded > position:
            start = index
            break
    left = max(0, start - 60)
    right = min(len(content), left + 240)
    return ('…' if left else '') + content[left:right] + ('…' if right < len(content) else '')


def search(core, actor, project, query, include_archived=False, include_tools=False, before=0, snapshot=0, limit=20):
    if (not isinstance(query, str) or not query.strip() or len(query) > 120
            or type(include_archived) is not bool or type(include_tools) is not bool
            or any(type(value) is not int or not 0 <= value <= 9007199254740991 for value in (before, snapshot))
            or type(limit) is not int or not 1 <= limit <= 50):
        raise ValueError('Bounded message search required')
    core.db.execute('SAVEPOINT coding_message_search')
    try:
        core._owned(actor, project)
        for cursor in (before, snapshot):
            if cursor and not core.db.execute(
                    'SELECT 1 FROM messages m JOIN conversations c ON c.id=m.conversation WHERE c.project=? AND m.id=?',
                    (project, cursor)).fetchone():
                raise ValueError('Invalid search cursor')
        if not snapshot:
            snapshot = core.db.execute('SELECT COALESCE(MAX(m.id),0) FROM messages m JOIN conversations c ON c.id=m.conversation WHERE c.project=?', (project,)).fetchone()[0]
        if before and before > snapshot: raise ValueError('Invalid search cursor')
        # Fixed SQL function; user input is always bound data, never a regex or SQL expression.
        core.db.create_function('coding_message_casefold', 1, lambda value: value.casefold(), deterministic=True)
        rows = list(core.db.execute(
            "SELECT m.id,m.conversation,m.role,m.content FROM messages m JOIN conversations c ON c.id=m.conversation "
            "LEFT JOIN coding_chat_metadata cm ON cm.conversation=c.id "
            "WHERE c.project=? AND m.id<=? AND (?=0 OR m.id<?) "
            "AND (? OR COALESCE(cm.archived,0)=0) AND (? OR m.role IN ('user','assistant')) "
            "AND instr(coding_message_casefold(m.content),?)>0 ORDER BY m.id DESC LIMIT ?",
            (project, snapshot, before, before, int(include_archived), int(include_tools), query.strip().casefold(), limit+1)))
        titles = {}
        results = []
        for row in rows[:limit]:
            conversation = row['conversation']
            if conversation not in titles: titles[conversation] = _chat(core, conversation)
            chat = titles[conversation]
            results.append(dict(conversation_id=conversation, message_id=row['id'], role=row['role'],
                                title=chat['title'], archived=chat['archived'], snippet=_snippet(row['content'], query.strip().casefold())))
        more = len(rows) > limit
        return dict(project_id=project, query=query.strip(), snapshot=snapshot, results=results,
                    has_more=more, next_before=results[-1]['message_id'] if more else 0)
    finally:
        core.db.execute('RELEASE coding_message_search')

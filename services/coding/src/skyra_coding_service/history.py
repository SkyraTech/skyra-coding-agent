"""Bounded, read-only conversation pages over the canonical message store."""


def read_page(core, actor, conversation, before=0, limit=20):
    if (type(before) is not int or not 0 <= before <= 9223372036854775807
            or type(limit) is not int or not 1 <= limit <= 50):
        raise ValueError('Bounded conversation cursor required')
    core.db.execute('SAVEPOINT coding_message_page')
    try:
        core.conversation_project(actor, conversation)
        if before and not core.db.execute(
                'SELECT 1 FROM messages WHERE conversation=? AND id=?',
                (conversation, before)).fetchone():
            raise ValueError('Invalid conversation cursor')
        rows = list(core.db.execute(
            'SELECT id,role,content FROM messages WHERE conversation=? '
            'AND (?=0 OR id<?) ORDER BY id DESC LIMIT ?',
            (conversation, before, before, limit + 1)))
        page = rows[:limit]
        more = len(rows) > limit
        return {'messages': [dict(row) for row in reversed(page)],
                'has_more': more, 'next_before': page[-1]['id'] if more else 0}
    finally:
        core.db.execute('RELEASE coding_message_page')


def read_window(core, actor, conversation, message, limit=20):
    if (type(message) is not int or not 1 <= message <= 9007199254740991
            or type(limit) is not int or not 1 <= limit <= 50):
        raise ValueError('Bounded message window required')
    core.db.execute('SAVEPOINT coding_message_window')
    try:
        project = core.conversation_project(actor, conversation)
        if not core.db.execute('SELECT 1 FROM messages WHERE conversation=? AND id=?', (conversation, message)).fetchone():
            raise ValueError('Invalid message anchor')
        half = limit // 2
        newer = list(core.db.execute('SELECT id FROM messages WHERE conversation=? AND id>? ORDER BY id LIMIT ?', (conversation, message, half+1)))
        before = newer[half]['id'] if len(newer) > half else 0
        page = read_page(core, actor, conversation, before, limit)
        if not any(row['id'] == message for row in page['messages']): raise ValueError('Invalid message window')
        return dict(page, project_id=project, conversation_id=conversation, anchor_id=message, has_newer=bool(before))
    finally:
        core.db.execute('RELEASE coding_message_window')

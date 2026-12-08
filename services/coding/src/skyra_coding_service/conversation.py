"""Explicit conversation commands, with execution and history in one transaction.

Model replies are never parsed for commands. The trusted caller supplies an approved
connection and stable intent identity, not permissions or arbitrary tool payloads.
"""
import hashlib

from .delegation import encoded


class ConversationCodingDispatcher:
    def __init__(self, service):
        self.service = service

    def _key(self, conversation, request_id):
        if (not isinstance(request_id, str) or not 1 <= len(request_id) <= 256):
            raise ValueError('Stable conversation request identity required')
        return hashlib.sha256(encoded([conversation, request_id]).encode()).hexdigest()

    def _bound(self, core, caller, conversation, task):
        core.conversation_project(caller.actor, conversation)
        if task['session_id'] != conversation:
            raise self.service.denied('Task outside conversation')
        return task

    def submit(self, core, caller, conversation, connection, goal, request_id):
        key = self._key(conversation, request_id)
        with core.transaction():
            core.conversation_project(caller.actor, conversation)
            # A durable withdrawal closes even a delayed/retried submission.
            if hasattr(core, 'get_message_by_request_id'):
                withdrawn = core.get_message_by_request_id(caller.actor, conversation, 'coding-withdrawn:' + key)
            else:
                withdrawn = core.db.execute('SELECT 1 FROM messages WHERE conversation=? AND request_id=?',
                                            (conversation, 'coding-withdrawn:' + key)).fetchone()
            if withdrawn:
                self.service._row(core, caller, connection)
                raise self.service.conflict('Conversation request withdrawn')
            task = self.service.submit(core, caller, connection, goal, conversation,
                                       'conversation:' + key)
            # Delegates record tool requests, never impersonate an owner's user message.
            role = 'user' if caller.role == 'controller' else 'tool'
            content = goal if role == 'user' else encoded(
                {'schema_version': 1, 'kind': 'coding.request', 'goal': goal})
            request_message = core.append_message(caller.actor, conversation, role,
                                                  content, 'coding-request:' + key)
            receipt = {'schema_version': 1, 'kind': 'coding.submitted',
                       'connection_id': connection, 'task_id': task['task_id'],
                       'session_id': conversation, 'origin': task['origin'],
                       'interpretation': 'Submission acknowledged; not completion or delivery.'}
            receipt_message = core.append_message(caller.actor, conversation, 'tool',
                                                   encoded(receipt), 'coding-receipt:' + key)
            return self._receipt(conversation, task, request_message, receipt_message)

    def _receipt(self, conversation, task, request_message, receipt_message):
        return {'schema_version': 1, 'conversation_id': conversation, 'task': task,
                'request_message_id': request_message, 'receipt_message_id': receipt_message}

    def lookup(self, core, caller, conversation, connection, request_id):
        key = self._key(conversation, request_id)
        with core.transaction():
            core.conversation_project(caller.actor, conversation)
            task = self.service.lookup(core, caller, connection, 'conversation:' + key)
            if task is None: return None
            self._bound(core, caller, conversation, task)
            ids = []
            for prefix in ('coding-request:', 'coding-receipt:'):
                if hasattr(core, 'get_message_by_request_id'):
                    row = core.get_message_by_request_id(caller.actor, conversation, prefix + key)
                else:
                    row = core.db.execute('SELECT id FROM messages WHERE conversation=? AND request_id=?',
                                          (conversation, prefix + key)).fetchone()
                if row is None:
                    raise self.service.conflict('Conversation receipt missing; reconcile task history')
                ids.append(row['id'])
            return self._receipt(conversation, task, *ids)

    def status(self, core, caller, conversation, task_id, *, cancel=False):
        with core.transaction():
            task = self._bound(core, caller, conversation, self.service.task(core, caller, task_id))
            if cancel and task['state'] not in {'completed', 'failed', 'cancelled'} and task['control'] != 'cancel':
                task = self.service.cancel(core, caller, task_id)
            # No timestamps: unchanged polls reuse the same durable observation.
            content = encoded({'schema_version': 1, 'kind': 'coding.observed', 'task': task,
                               'interpretation': 'Recorded engine status; not a delivery approval.'})
            key = hashlib.sha256(content.encode()).hexdigest()
            message = core.append_message(caller.actor, conversation, 'tool', content,
                                          'coding-observation:' + key)
            return {'schema_version': 1, 'conversation_id': conversation,
                    'task': task, 'status_message_id': message}

    def withdraw(self, core, caller, conversation, connection, request_id):
        """Seal an unadmitted intent, or reconcile its already-admitted command.

        This does not refund a reservation or silently cancel an existing job.
        The same write lock orders this tombstone against delayed submissions.
        """
        key = self._key(conversation, request_id)
        with core.transaction():
            project = core.conversation_project(caller.actor, conversation)
            row = self.service._row(core, caller, connection)
            if (row['project'] != project or row['delegate'] != caller.token_sha256
                    or row['delegate_role'] != caller.role):
                raise self.service.denied('Credential does not match conversation connection')
            command = self.lookup(core, caller, conversation, connection, request_id)
            if command is not None:
                return {'schema_version': 1, 'withdrawn': False, 'conversation_id': conversation,
                        'connection_id': connection, 'command': command}
            content = encoded({'schema_version': 1, 'kind': 'coding.withdrawn',
                               'connection_id': connection, 'session_id': conversation,
                               'interpretation': 'Unadmitted intent sealed; delayed retries cannot create a job.'})
            message = core.append_message(caller.actor, conversation, 'tool', content,
                                          'coding-withdrawn:' + key)
            return {'schema_version': 1, 'withdrawn': True, 'conversation_id': conversation,
                    'connection_id': connection, 'command': None, 'message_id': message}

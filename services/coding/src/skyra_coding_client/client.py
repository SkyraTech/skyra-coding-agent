"""Host-side coding client. No UI, provider calls, ambient proxies or automatic retries."""
import json
import re
import urllib.error
import urllib.request


class CodingServiceError(RuntimeError):
    def __init__(self, code, *, uncertain=False):
        self.code, self.uncertain = code, uncertain
        super().__init__(code)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def identity(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', value):
        raise ValueError('Logical identifier required')
    return value


class CodingClient:
    def __init__(self, port, token, *, timeout=15):
        if (type(port) is not int or not 1024 <= port <= 65535
                or not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,256}', token)
                or type(timeout) is not int or not 1 <= timeout <= 120):
            raise ValueError('Explicit loopback connection required')
        self._base = f'http://127.0.0.1:{port}'
        self._token, self._timeout = token, timeout
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def _call(self, method, path, body=None):
        data = None if body is None else json.dumps(body, allow_nan=False).encode()
        if data is not None and len(data) > 65536: raise ValueError('Request exceeds limit')
        request = urllib.request.Request(self._base + path, data=data, method=method,
            headers={'Authorization': 'Bearer ' + self._token, 'Content-Type': 'application/json'})
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                raw = response.read(1048577)
                if len(raw) > 1048576: raise CodingServiceError('response_too_large', uncertain=method != 'GET')
                result = json.loads(raw)
                if not isinstance(result, dict): raise ValueError('Object response required')
                return result
        except urllib.error.HTTPError as error:
            # Never expose arbitrary backend/proxy error bodies or credentials.
            code = error.code
            error.close()
            raise CodingServiceError('http_' + str(code), uncertain=method != 'GET' and (code >= 500 or code < 400)) from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise CodingServiceError('connection_failed', uncertain=method != 'GET') from None
        except (ValueError, UnicodeError):
            raise CodingServiceError('invalid_response', uncertain=method != 'GET') from None

    def capabilities(self): return self._call('GET', '/v1/coding-service')

    def connections(self, project):
        return self._call('GET', f'/v1/projects/{identity(project)}/coding-connections')

    def approve_connection(self, project, *, delegate_token_sha256, template, total_calls,
                           expires, expected_policy_version, request_id):
        return self._call('POST', f'/v1/projects/{identity(project)}/coding-connections',
            dict(delegate_token_sha256=delegate_token_sha256, template=template, total_calls=total_calls,
                 expires=expires, expected_policy_version=expected_policy_version, request_id=request_id))

    def revoke_connection(self, connection):
        return self._call('POST', f'/v1/coding-connections/{identity(connection)}/revoke')

    def submit(self, connection, goal, session, request_id):
        if (not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 8000
                or not isinstance(request_id, str) or not 1 <= len(request_id) <= 256):
            raise ValueError('Bounded goal and stable request identity required')
        return self._call('POST', f'/v1/coding-connections/{identity(connection)}/tasks',
                          {'goal': goal, 'session_id': identity(session), 'request_id': request_id})

    def task(self, task): return self._call('GET', f'/v1/coding-tasks/{identity(task)}')

    def lookup(self, connection, request_id):
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= 256:
            raise ValueError('Stable request identity required')
        return self._call('POST', f'/v1/coding-connections/{identity(connection)}/task-request', {'request_id': request_id})

    def cancel(self, task): return self._call('POST', f'/v1/coding-tasks/{identity(task)}/cancel')

    def conversation_submit(self, connection, goal, session, request_id):
        if (not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 8000
                or not isinstance(request_id, str) or not 1 <= len(request_id) <= 256):
            raise ValueError('Bounded goal and stable request identity required')
        return self._call('POST', f'/v1/conversations/{identity(session)}/coding-commands',
                          dict(connection_id=identity(connection), goal=goal, request_id=request_id))

    def conversation_lookup(self, connection, session, request_id):
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= 256:
            raise ValueError('Stable request identity required')
        return self._call('POST', f'/v1/conversations/{identity(session)}/coding-command-request',
                          dict(connection_id=identity(connection), request_id=request_id))

    def conversation_status(self, session, task, *, cancel=False):
        if type(cancel) is not bool: raise ValueError('Explicit cancellation flag required')
        operation = 'cancel' if cancel else 'observe'
        return self._call('POST', f'/v1/conversations/{identity(session)}/coding-tasks/{identity(task)}/{operation}')

    def conversation_withdraw(self, connection, session, request_id):
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= 256:
            raise ValueError('Stable request identity required')
        return self._call('POST', f'/v1/conversations/{identity(session)}/coding-command-withdraw',
                          dict(connection_id=identity(connection), request_id=request_id))


class JarvisCodingTool:
    """Host binds connection/session; an agent supplies a goal, never new permissions.

    This callable adapter is not an automatically installed conversation dispatcher.
    """
    name = 'coding.submit'

    def __init__(self, client, connection, session):
        self.client = client
        self.connection, self.session = identity(connection), identity(session)

    def submit(self, goal, request_id):
        return self._bound(self.client.submit(self.connection, goal, self.session, request_id))

    def _bound(self, result):
        if (not isinstance(result, dict) or result.get('connection_id') != self.connection
                or result.get('session_id') != self.session):
            raise CodingServiceError('task_outside_tool_binding')
        return result

    def status(self, task): return self._bound(self.client.task(task))

    def cancel(self, task):
        self.status(task)
        return self._bound(self.client.cancel(task))


class ConversationCodingTool(JarvisCodingTool):
    """Explicit host-dispatched command with atomic durable conversation receipts.

    The caller must persist request_id before submission. This does not infer a
    command from an ordinary chat reply or grant authority to model text.
    """
    name = 'conversation.coding'

    def _receipt(self, result, expected_task=None):
        if (not isinstance(result, dict) or result.get('schema_version') != 1
                or result.get('conversation_id') != self.session):
            raise CodingServiceError('invalid_conversation_receipt', uncertain=True)
        try:
            self._bound(result.get('task'))
        except CodingServiceError:
            raise CodingServiceError('invalid_conversation_receipt', uncertain=True) from None
        fields = ('status_message_id',) if expected_task else ('request_message_id', 'receipt_message_id')
        if (any(type(result.get(field)) is not int or result[field] < 1 for field in fields)
                or (expected_task is not None and result['task'].get('task_id') != expected_task)):
            raise CodingServiceError('invalid_conversation_receipt', uncertain=True)
        return result

    def submit(self, goal, request_id):
        return self._receipt(self.client.conversation_submit(self.connection, goal, self.session, request_id))

    def lookup(self, request_id):
        result = self.client.conversation_lookup(self.connection, self.session, request_id)
        if not isinstance(result, dict) or 'command' not in result:
            raise CodingServiceError('invalid_conversation_receipt', uncertain=True)
        return None if result['command'] is None else self._receipt(result['command'])

    def status(self, task):
        # Check the complete host binding before appending any observation.
        self._bound(self.client.task(task))
        return self._receipt(self.client.conversation_status(self.session, task), task)

    def cancel(self, task):
        self._bound(self.client.task(task))
        return self._receipt(self.client.conversation_status(self.session, task, cancel=True), task)

    def withdraw(self, request_id):
        result = self.client.conversation_withdraw(self.connection, self.session, request_id)
        if (not isinstance(result, dict) or result.get('schema_version') != 1
                or result.get('conversation_id') != self.session or result.get('connection_id') != self.connection
                or type(result.get('withdrawn')) is not bool):
            raise CodingServiceError('invalid_withdrawal_receipt', uncertain=True)
        if result['withdrawn']:
            if result.get('command') is not None or type(result.get('message_id')) is not int or result['message_id'] < 1:
                raise CodingServiceError('invalid_withdrawal_receipt', uncertain=True)
        else:
            self._receipt(result.get('command'))
        return result

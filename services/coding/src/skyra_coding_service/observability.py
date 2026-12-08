"""Internal LogHub adapter for Skyra Coding Agent. Operational events never replace canonical activity/history."""
import asyncio
import os
from pathlib import Path
import queue
import re
import threading
import uuid

PROJECT_ID = 'skyra-coding-agent'
DEFAULT_SERVICE = 'coding-service'
VALID_SERVICES = frozenset({'coding-service', 'coding-cli'})
VALID_ENVIRONMENTS = frozenset({'local', 'development', 'test', 'staging', 'production'})

EVENTS = frozenset({
    'application.started', 'application.startup.failed', 'application.shutdown',
    'http.request.completed', 'http.request.failed',
})


class CodingLogHub:
    """One process-owned root with bounded, best-effort off-thread delivery for Skyra Coding Agent."""
    def __init__(self, directory, *, service='coding-service', environment='local', enabled=True):
        if service not in VALID_SERVICES:
            raise ValueError('Unsupported logging service')
        if environment not in VALID_ENVIRONMENTS:
            raise ValueError('Unsupported logging environment')
        self.directory = Path(directory)
        self.service, self.environment = service, environment
        self.instance = f'process-{os.getpid()}-{uuid.uuid4()}'
        self._queue = queue.Queue(maxsize=512)
        self._lock = threading.Lock()
        self._closed = False
        self._counts = {'errors': 0, 'dropped': 0, 'shutdown_timeouts': 0}
        self._thread = None
        if enabled:
            self._thread = threading.Thread(target=self._work, daemon=True, name='coding-loghub')
            try:
                self._thread.start()
            except RuntimeError:
                self._thread = None
                self._count('errors')

    def _count(self, key, amount=1):
        with self._lock:
            self._counts[key] += amount

    def diagnostics(self):
        with self._lock:
            return dict(self._counts)

    def event(self, action, **fields):
        with self._lock:
            if action not in EVENTS or self._closed or self._thread is None:
                return
        safe = {}
        for key, value in fields.items():
            if key in {'project_id', 'core_request_id', 'request_id', 'correlation_id'} and isinstance(value, str) and re.fullmatch(r'[a-f0-9-]{32,36}', value):
                safe[key] = value
            elif key == 'method' and isinstance(value, str) and value in {'GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS'}:
                safe[key] = value
            elif key == 'status_code' and type(value) is int and 100 <= value <= 599:
                safe[key] = value
            elif key == 'route' and isinstance(value, str) and re.fullmatch(r'/v1/(?:[a-z-]+|\{[a-z_]+\})(?:/(?:[a-z-]+|\{[a-z_]+\}))*', value):
                safe[key] = value
            elif key == 'failure_reason' and isinstance(value, str) and value in {'unhandled_exception', 'cancelled', 'internal_error'}:
                safe[key] = value
        try:
            self._queue.put_nowait(('event', action, safe))
        except queue.Full:
            self._count('dropped')

    def _work(self):
        sdk = None
        try:
            from skyra_logger import create_skyra_logger
            sdk = create_skyra_logger(
                project_id=PROJECT_ID, service_name=self.service,
                environment=self.environment, instance_id=self.instance,
                transport={'type': 'file', 'directory': str(self.directory)},
                on_error=lambda _error: self._count('errors'),
                on_drop=lambda count, _reason: self._count('dropped', count),
            )
        except Exception:
            self._count('errors')
        while True:
            kind, value, fields = self._queue.get()
            try:
                if kind == 'event' and sdk is not None:
                    failed = value.endswith('failed')
                    sdk.log('error' if failed else 'info', value,
                            {'action': value, 'outcome': 'failure' if failed else 'success',
                             'component': self.service, **fields})
                elif kind == 'event':
                    self._count('dropped')
                elif kind in {'flush', 'close'}:
                    if sdk is not None:
                        getattr(sdk, kind)(timeout=1.0)
            except Exception:
                self._count('errors')
            finally:
                self._queue.task_done()
                if kind in {'flush', 'close'}:
                    value.set()
            if kind == 'close':
                return

    def _control(self, kind):
        if self._thread is None:
            return
        done = threading.Event()
        try:
            self._queue.put((kind, done, {}), timeout=1.0)
        except queue.Full:
            if kind == 'close':
                try:
                    self._queue.get_nowait()
                    self._queue.task_done()
                    self._count('dropped')
                    self._queue.put_nowait((kind, done, {}))
                except Exception:
                    self._count('shutdown_timeouts')
                    return
            else:
                self._count('shutdown_timeouts')
                return
        if not done.wait(2.0):
            self._count('shutdown_timeouts')

    def flush(self):
        with self._lock:
            if self._closed:
                return
        self._control('flush')

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self._control('close')
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)


LogHub = CodingLogHub


class LoggedApplication:
    """ASGI observer for Coding Agent; credentials, URLs, headers and bodies are never inspected."""
    def __init__(self, app, logger):
        self.app, self.logger = app, logger

    async def __call__(self, scope, receive, send):
        scope_type = scope.get('type')
        if scope_type == 'lifespan':
            async def lifespan_send(message):
                msg_type = message.get('type')
                if msg_type == 'lifespan.startup.complete':
                    try:
                        self.logger.event('application.started')
                    except Exception:
                        pass
                elif msg_type == 'lifespan.startup.failed':
                    try:
                        self.logger.event('application.startup.failed')
                    except Exception:
                        pass
                elif msg_type == 'lifespan.shutdown.complete':
                    try:
                        self.logger.event('application.shutdown')
                    except Exception:
                        pass
                await send(message)

            try:
                await self.app(scope, receive, lifespan_send)
            except Exception:
                try:
                    self.logger.event('application.startup.failed')
                except Exception:
                    pass
                raise
            return

        if scope_type != 'http':
            await self.app(scope, receive, send)
            return

        status = None
        started = False

        async def observed_send(message):
            nonlocal status, started
            if message.get('type') == 'http.response.start':
                status = message.get('status')
                started = True
            await send(message)

        method = scope.get('method')
        exc = None
        cancelled = False

        try:
            await self.app(scope, receive, observed_send)
        except asyncio.CancelledError as e:
            cancelled = True
            exc = e
            raise
        except Exception as e:
            exc = e
            raise
        finally:
            try:
                req_id = scope.get('state', {}).get('request_id', '')
                route = getattr(scope.get('route'), 'path', '')
                if exc is not None:
                    fields = {
                        'method': method,
                        'route': route,
                        'failure_reason': 'cancelled' if cancelled else 'unhandled_exception',
                    }
                    if started and status is not None:
                        fields['status_code'] = status
                    if req_id:
                        fields['request_id'] = req_id
                        fields['core_request_id'] = req_id
                    self.logger.event('http.request.failed', **fields)
                elif status is not None:
                    if status >= 400 or method in {'POST', 'PUT', 'PATCH', 'DELETE'}:
                        fields = {
                            'method': method,
                            'status_code': status,
                            'route': route,
                        }
                        if req_id:
                            fields['request_id'] = req_id
                            fields['core_request_id'] = req_id
                        self.logger.event(
                            'http.request.failed' if status >= 400 else 'http.request.completed',
                            **fields
                        )
            except Exception:
                pass

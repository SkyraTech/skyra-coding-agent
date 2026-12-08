"""Unit tests for standalone LogHub adapter and product identity isolation in skyra-coding-agent.

Verifies:
1. Product identity isolation: skyra.project_id == 'skyra-coding-agent', service.name == 'coding-service' | 'coding-cli'.
2. Elimination of dependency on jarvis_core.observability.
3. Partitioning: ${root}/logs/skyra-coding-agent/${environment}/${service}/${instance}/${date}.part-${index}.jsonl.
4. ECS and Skyra schema compliance via validate_log_event.
5. Strict privacy redaction: credentials, tokens, payloads, query strings never logged.
6. ASGI observer (LoggedApplication) lifecycle, HTTP monitoring, and unhandled exception propagation.
7. Unhandled HTTP exception scenarios: before response start, after response start, cancellation, logger failure.
8. Complete lifecycle verification: startup, drain on flush, drain on close, repeated close, flush after close,
   queue saturation, close on full queue, SDK failure resilience, worker stall timeout, and thread startup failure.
"""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import queue
import secrets
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
for path in [
    ROOT / 'services/coding/src',
    ROOT / 'packages/file-skills/src',
]:
    sys.path.insert(0, str(path))

from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient
from skyra_logger import validate_log_event

from skyra_coding_service.observability import (
    CodingLogHub,
    LogHub,
    LoggedApplication,
    PROJECT_ID,
    DEFAULT_SERVICE,
    VALID_SERVICES,
    VALID_ENVIRONMENTS,
    EVENTS,
)


class ObservabilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def records(self):
        result = []
        for path in self.root.rglob('*.jsonl'):
            text = path.read_text(encoding='utf-8')
            if not text.strip():
                continue
            self.assertTrue(text.endswith('\n'))
            for line in text.splitlines():
                event = json.loads(line)
                self.assertEqual(validate_log_event(event), (True, []))
                # Product Identity Isolation assertions
                self.assertEqual(event['skyra']['project_id'], 'skyra-coding-agent')
                self.assertNotEqual(event['skyra']['project_id'], 'skyra-jarvis')
                self.assertEqual(event['service']['environment'], 'test')
                self.assertIn(event['service']['name'], {'coding-service', 'coding-cli'})
                self.assertNotEqual(event['service']['name'], 'jarvis-core')
                self.assertIn(event['service']['node']['name'], str(path))
                # Ensure directory hierarchy correctly partitions by skyra-coding-agent
                rel_parts = path.relative_to(self.root).parts
                self.assertEqual(rel_parts[0], 'skyra-coding-agent')
                self.assertEqual(rel_parts[1], 'test')
                self.assertEqual(rel_parts[2], event['service']['name'])
                result.append(event)
        return result

    # -------------------------------------------------------------------------
    # 1. Product Identity and Contract Isolation Tests
    # -------------------------------------------------------------------------

    def test_aliases_and_constants(self):
        self.assertIs(LogHub, CodingLogHub)
        self.assertEqual(PROJECT_ID, 'skyra-coding-agent')
        self.assertEqual(DEFAULT_SERVICE, 'coding-service')
        self.assertIn('coding-service', VALID_SERVICES)
        self.assertIn('coding-cli', VALID_SERVICES)
        self.assertNotIn('jarvis-core', VALID_SERVICES)
        self.assertNotIn('jarvis-runner', VALID_SERVICES)

    def test_service_coding_cli_partitioning(self):
        logger = CodingLogHub(self.root, service='coding-cli', environment='test')
        try:
            logger.event('application.started')
            logger.flush()
        finally:
            logger.close()
        events = self.records()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['service']['name'], 'coding-cli')
        self.assertEqual(events[0]['skyra']['project_id'], 'skyra-coding-agent')

    def test_local_workbench_dependency_eliminated(self):
        workbench_file = ROOT / 'tools/local_workbench.py'
        content = workbench_file.read_text(encoding='utf-8')
        self.assertIn('from skyra_coding_service.observability import LogHub, LoggedApplication', content)
        self.assertNotIn('from jarvis_core.observability', content)

    def test_module_independence_from_jarvis_observability(self):
        import subprocess
        code = (
            "import sys\n"
            f"sys.path.insert(0, r'{ROOT / 'services/coding/src'}')\n"
            "import skyra_coding_service.observability\n"
            "assert 'jarvis_core.observability' not in sys.modules\n"
            "print('ISOLATED')\n"
        )
        res = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, check=True)
        self.assertIn('ISOLATED', res.stdout)

    def test_service_and_environment_validation(self):
        with self.assertRaises(ValueError):
            CodingLogHub(self.root / 'logs', service='jarvis-core')
        with self.assertRaises(ValueError):
            CodingLogHub(self.root / 'logs', service='invalid-service')
        with self.assertRaises(ValueError):
            CodingLogHub(self.root / 'logs', environment='unsupported-env')

    # -------------------------------------------------------------------------
    # 2. Event Sanitization and Privacy Redaction Tests
    # -------------------------------------------------------------------------

    def test_event_isolation_and_privacy_redaction(self):
        logger = CodingLogHub(self.root, environment='test')
        try:
            logger.event(
                'http.request.failed',
                project_id='a' * 32,
                password='NEVER-LOG-PASSWORD',
                token='NEVER-LOG-TOKEN',
                body='NEVER-LOG-BODY',
                secret_param='NEVER-LOG-PARAM',
                route='/v1/projects',
                status_code=400,
                method='POST',
            )
            # Ignored action outside whitelist
            logger.event('arbitrary.unauthorized.action', body='NEVER-LOG')
            logger.flush()
        finally:
            logger.close()

        events = self.records()
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event['skyra']['project_id'], 'skyra-coding-agent')
        self.assertEqual(event['service']['name'], 'coding-service')
        self.assertEqual(event['event']['action'], 'http.request.failed')
        self.assertEqual(event['event']['outcome'], 'failure')

        business = event['skyra']['business']
        self.assertEqual(business['project_id'], 'a' * 32)
        self.assertEqual(business['route'], '/v1/projects')
        self.assertEqual(business['status_code'], 400)
        self.assertEqual(business['method'], 'POST')

        # Strict security verification: no sensitive strings exist anywhere in output
        dumped = json.dumps(events)
        for secret in ['NEVER-LOG-PASSWORD', 'NEVER-LOG-TOKEN', 'NEVER-LOG-BODY', 'NEVER-LOG-PARAM', 'arbitrary']:
            self.assertNotIn(secret, dumped)
        self.assertEqual(logger.diagnostics()['errors'], 0)

        # After close, further events are dropped / no-ops
        logger.event('application.started')
        self.assertEqual(len(self.records()), 1)

    # -------------------------------------------------------------------------
    # 3. HTTP Exceptions & ASGI Lifecycle Observation Tests (Section 5)
    # -------------------------------------------------------------------------

    def test_asgi_observer_lifecycle_and_privacy(self):
        logger = CodingLogHub(self.root, environment='test')
        token = secrets.token_urlsafe(32)

        app = FastAPI()

        @app.get('/v1/projects')
        async def list_projects(request: Request):
            auth = request.headers.get('Authorization')
            if not auth or auth != f'Bearer {token}':
                return Response(status_code=401)
            request.state.request_id = 'b' * 32
            return Response(content='{"status":"ok"}', media_type='application/json', status_code=200)

        @app.post('/v1/projects')
        async def create_project(request: Request):
            auth = request.headers.get('Authorization')
            if not auth or auth != f'Bearer {token}':
                return Response(status_code=401)
            request.state.request_id = 'c' * 32
            return Response(
                content='{"id":"proj-1","client":"SECRET-CLIENT-NAME"}',
                media_type='application/json',
                status_code=201,
            )

        try:
            with TestClient(LoggedApplication(app, logger), base_url='http://127.0.0.1', client=('127.0.0.1', 50000)) as client:
                # 1. Denied GET request (401)
                denied = client.get('/v1/projects?password=SECRET-QUERY-PARAM')
                self.assertEqual(denied.status_code, 401)

                # 2. Successful POST request (201)
                created = client.post(
                    '/v1/projects',
                    headers={'Authorization': f'Bearer {token}'},
                    json={'name': 'SECRET-PAYLOAD-NAME'},
                )
                self.assertEqual(created.status_code, 201)
            logger.flush()
        finally:
            logger.close()

        events = self.records()
        actions = [e['event']['action'] for e in events]
        self.assertIn('application.started', actions)
        self.assertIn('application.shutdown', actions)
        self.assertIn('http.request.failed', actions)
        self.assertIn('http.request.completed', actions)

        # Ensure complete privacy redaction
        dumped = json.dumps(events)
        for secret in [token, 'SECRET-QUERY-PARAM', 'SECRET-PAYLOAD-NAME', 'SECRET-CLIENT-NAME']:
            self.assertNotIn(secret, dumped)

        successful = next(e for e in events if e['event']['action'] == 'http.request.completed')
        self.assertEqual(successful['skyra']['project_id'], 'skyra-coding-agent')
        self.assertEqual(successful['service']['name'], 'coding-service')
        self.assertEqual(successful['skyra']['business']['route'], '/v1/projects')
        self.assertEqual(successful['skyra']['business']['status_code'], 201)
        self.assertEqual(successful['skyra']['business']['method'], 'POST')
        self.assertEqual(successful['skyra']['business']['core_request_id'], 'c' * 32)

        failed = next(e for e in events if e['event']['action'] == 'http.request.failed')
        self.assertEqual(failed['skyra']['project_id'], 'skyra-coding-agent')
        self.assertEqual(failed['skyra']['business']['status_code'], 401)

    def test_asgi_exception_before_response_start_propagates_and_logs_cleanly(self):
        """Downstream ASGI app raises an exception before sending http.response.start."""
        logger = CodingLogHub(self.root, environment='test')

        async def downstream_crash_app(scope, receive, send):
            if scope['type'] == 'http':
                scope.setdefault('state', {})['request_id'] = 'e' * 32
                scope['route'] = type('Route', (), {'path': '/v1/crash'})()
                raise RuntimeError('critical downstream engine crash before headers')

        wrapped = LoggedApplication(downstream_crash_app, logger)
        client = TestClient(wrapped, raise_server_exceptions=True)

        try:
            # 1. Verify original exception propagates unchanged
            with self.assertRaises(RuntimeError) as ctx:
                client.post('/v1/crash?secret=NEVER-LOG-QUERY', json={'secret': 'NEVER-LOG-BODY'})
            self.assertEqual(str(ctx.exception), 'critical downstream engine crash before headers')
            logger.flush()
        finally:
            logger.close()

        events = self.records()
        http_events = [e for e in events if e['event']['action'].startswith('http.')]
        # 2. Only ONE failure event emitted (no duplicate)
        self.assertEqual(len(http_events), 1)
        event = http_events[0]
        self.assertEqual(event['event']['action'], 'http.request.failed')
        self.assertEqual(event['event']['outcome'], 'failure')

        # 3. Status code is NOT manufactured (headers were never sent)
        self.assertNotIn('status_code', event['skyra']['business'])
        self.assertEqual(event['skyra']['business']['failure_reason'], 'unhandled_exception')
        self.assertEqual(event['skyra']['business']['method'], 'POST')
        self.assertEqual(event['skyra']['business']['route'], '/v1/crash')
        self.assertEqual(event['skyra']['business']['core_request_id'], 'e' * 32)

        # 4. No bodies, query parameters or stack traces in log
        dumped = json.dumps(events)
        self.assertNotIn('NEVER-LOG-QUERY', dumped)
        self.assertNotIn('NEVER-LOG-BODY', dumped)
        self.assertNotIn('Traceback', dumped)

    def test_asgi_exception_after_response_start_propagates_and_marks_failure(self):
        """Downstream ASGI app sends headers (status 200) then raises during body streaming."""
        logger = CodingLogHub(self.root, environment='test')

        app = FastAPI()

        @app.post('/v1/stream')
        async def stream_endpoint(request: Request):
            request.state.request_id = 'f' * 32
            from starlette.responses import StreamingResponse

            async def failing_gen():
                yield b"initial chunk"
                raise RuntimeError('streaming network disconnect')

            return StreamingResponse(failing_gen(), status_code=200)

        wrapped = LoggedApplication(app, logger)
        client = TestClient(wrapped, raise_server_exceptions=True)

        try:
            # 1. Exception propagates unchanged
            with self.assertRaises(RuntimeError) as ctx:
                client.post('/v1/stream')
            self.assertEqual(str(ctx.exception), 'streaming network disconnect')
            logger.flush()
        finally:
            logger.close()

        events = self.records()
        http_events = [e for e in events if e['event']['action'].startswith('http.')]
        self.assertEqual(len(http_events), 1)
        event = http_events[0]
        # 2. Must be classified as failed despite status 200 starting
        self.assertEqual(event['event']['action'], 'http.request.failed')
        self.assertEqual(event['skyra']['business']['status_code'], 200)
        self.assertEqual(event['skyra']['business']['route'], '/v1/stream')
        self.assertEqual(event['skyra']['business']['failure_reason'], 'unhandled_exception')
        self.assertEqual(event['skyra']['business']['core_request_id'], 'f' * 32)

    def test_asgi_cancelled_request_propagates_and_records_cancellation(self):
        """Request cancelled by client (asyncio.CancelledError)."""
        logger = CodingLogHub(self.root, environment='test')

        async def downstream_cancelled_app(scope, receive, send):
            if scope['type'] == 'http':
                scope.setdefault('state', {})['request_id'] = 'd' * 32
                raise asyncio.CancelledError('client cancelled connection')

        wrapped = LoggedApplication(downstream_cancelled_app, logger)
        scope = {'type': 'http', 'method': 'DELETE', 'state': {'request_id': 'd' * 32}}

        async def run_call():
            await wrapped(scope, None, None)

        try:
            # CancelledError must propagate
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(run_call())
            logger.flush()
        finally:
            logger.close()

        events = self.records()
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event['event']['action'], 'http.request.failed')
        self.assertEqual(event['skyra']['business']['failure_reason'], 'cancelled')
        self.assertEqual(event['skyra']['business']['method'], 'DELETE')
        self.assertEqual(event['skyra']['business']['core_request_id'], 'd' * 32)

    def test_logger_failure_during_exception_never_masks_original_error(self):
        """If logger raises an internal exception, application error is still propagated."""
        class ExplodingLogger:
            def event(self, action, **fields):
                raise RuntimeError('logger disk error')

        async def downstream_app(scope, receive, send):
            raise ValueError('authentic business exception')

        wrapped = LoggedApplication(downstream_app, ExplodingLogger())
        scope = {'type': 'http', 'method': 'POST'}

        async def run_call():
            await wrapped(scope, None, None)

        # Original ValueError must propagate without being swallowed or replaced by RuntimeError
        with self.assertRaises(ValueError) as ctx:
            asyncio.run(run_call())
        self.assertEqual(str(ctx.exception), 'authentic business exception')

    def test_non_http_scopes_pass_through(self):
        """Non-HTTP scopes (websocket, lifespan) are handled correctly without false HTTP logs."""
        logger = CodingLogHub(self.root, environment='test')
        ws_received = False

        async def ws_app(scope, receive, send):
            nonlocal ws_received
            if scope['type'] == 'websocket':
                ws_received = True

        wrapped = LoggedApplication(ws_app, logger)
        asyncio.run(wrapped({'type': 'websocket'}, None, None))
        self.assertTrue(ws_received)
        logger.flush()
        logger.close()
        self.assertEqual(len(self.records()), 0)

    # -------------------------------------------------------------------------
    # 4. Logger Lifecycle & Resilience Tests (Section 6)
    # -------------------------------------------------------------------------

    def test_lifecycle_flush_and_close_with_pending_events(self):
        """Flush and close drain all pending records before returning."""
        logger = CodingLogHub(self.root, environment='test')
        for i in range(5):
            logger.event('application.started')
        logger.flush()
        self.assertEqual(len(self.records()), 5)

        for i in range(5):
            logger.event('application.started')
        logger.close()
        # All 10 events must be durably written to disk
        self.assertEqual(len(self.records()), 10)
        self.assertFalse(logger._thread.is_alive())

    def test_lifecycle_repeated_close_and_flush_after_close(self):
        """Repeated close calls are idempotent; flush after close is a safe no-op."""
        logger = CodingLogHub(self.root, environment='test')
        logger.event('application.started')
        logger.close()
        self.assertEqual(len(self.records()), 1)

        # Repeated close
        logger.close()
        logger.close()
        self.assertEqual(logger.diagnostics()['errors'], 0)

        # Flush after close
        logger.flush()
        self.assertEqual(logger.diagnostics()['errors'], 0)

    def test_disabled_and_failed_storage_are_nonfatal(self):
        """Disabled logger and blocked paths degrade safely without crashing."""
        disabled = CodingLogHub(self.root / 'disabled', environment='test', enabled=False)
        disabled.event('application.started')
        disabled.flush()
        disabled.close()
        self.assertFalse((self.root / 'disabled').exists())

        # Blocked directory creates error diagnostics but does not crash
        blocked = self.root / 'blocked'
        blocked.write_text('not-a-directory', encoding='utf-8')
        logger = CodingLogHub(blocked, environment='test')
        try:
            logger.event('application.started')
            logger.flush()
        finally:
            logger.close()
        self.assertGreater(logger.diagnostics()['errors'], 0)

    def test_queue_overflow_is_bounded_and_reported(self):
        """Queue capacity of 512 is strictly respected under load."""
        entered, release = threading.Event(), threading.Event()

        class SlowSDK:
            def log(self, *_args, **_kwargs):
                entered.set()
                release.wait(3)

            def flush(self, **_kwargs):
                pass

            def close(self, **_kwargs):
                pass

        with patch('skyra_logger.create_skyra_logger', return_value=SlowSDK()):
            logger = CodingLogHub(self.root, environment='test')
            try:
                logger.event('application.started')
                self.assertTrue(entered.wait(2))
                for _ in range(600):
                    logger.event('application.started')
                self.assertGreater(logger.diagnostics()['dropped'], 0)
                self.assertLessEqual(logger._queue.qsize(), 512)
            finally:
                release.set()
                logger.close()

    def test_close_while_queue_is_full_succeeds(self):
        """When queue is full, close evicts an item to ensure shutdown command is enqueued."""
        entered, release = threading.Event(), threading.Event()

        class SlowSDK:
            def log(self, *_args, **_kwargs):
                entered.set()
                release.wait(3)

            def flush(self, **_kwargs):
                pass

            def close(self, **_kwargs):
                pass

        with patch('skyra_logger.create_skyra_logger', return_value=SlowSDK()):
            logger = CodingLogHub(self.root, environment='test')
            try:
                logger.event('application.started')
                self.assertTrue(entered.wait(2))
                # Fill queue completely to 512
                while not logger._queue.full():
                    logger.event('application.started')
                self.assertTrue(logger._queue.full())

                # Release slow worker so close can finish
                release.set()
                logger.close()
                self.assertTrue(logger._closed)
            finally:
                release.set()
                if logger._thread and logger._thread.is_alive():
                    logger._thread.join(timeout=1.0)

    def test_stalled_flush_has_bounded_wait(self):
        """Stalled flush times out after bounded wait without hanging forever."""
        release = threading.Event()

        class StalledSDK:
            def flush(self, **_kwargs):
                release.wait(4)

            def close(self, **_kwargs):
                pass

        with patch('skyra_logger.create_skyra_logger', return_value=StalledSDK()):
            logger = CodingLogHub(self.root, environment='test')
            try:
                logger.flush()
                self.assertEqual(logger.diagnostics()['shutdown_timeouts'], 1)
            finally:
                release.set()
                logger.close()

    def test_sdk_write_and_close_failures_are_nonfatal(self):
        """SDK internal write or close exceptions increment errors but do not crash."""
        class FailingSDK:
            def log(self, *_args, **_kwargs):
                raise RuntimeError('simulated disk write failure')

            def flush(self, **_kwargs):
                pass

            def close(self, **_kwargs):
                raise RuntimeError('simulated close failure')

        with patch('skyra_logger.create_skyra_logger', return_value=FailingSDK()):
            logger = CodingLogHub(self.root, environment='test')
            logger.event('application.started')
            logger.flush()
            logger.close()
            # Errors must be counted
            self.assertGreater(logger.diagnostics()['errors'], 0)

    def test_thread_startup_failure_degrades_safely(self):
        """If worker thread fails to start, logger counts error and degrades safely."""
        with patch('threading.Thread.start', side_effect=RuntimeError('thread spawn limit')):
            logger = CodingLogHub(self.root, environment='test')
            self.assertIsNone(logger._thread)
            self.assertEqual(logger.diagnostics()['errors'], 1)
            # Calls are safe no-ops
            logger.event('application.started')
            logger.flush()
            logger.close()


if __name__ == '__main__':
    unittest.main()

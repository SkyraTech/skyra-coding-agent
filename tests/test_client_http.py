"""Actual loopback HTTP tests for the headless reusable client; no paid providers."""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import socket
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_delegation
from skyra_coding_client.client import CodingClient, JarvisCodingTool, CodingServiceError


class ClientHTTPTests(unittest.TestCase):
    def fixture(self):
        fixture = test_delegation.DelegationTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        return fixture

    @unittest.skipUnless(os.name == 'nt', 'Native engine integration fixture requires Windows')
    def test_actual_http_client_submits_monitors_reconciles_and_cancels_without_ui(self):
        import uvicorn
        fixture = self.fixture()
        connection = fixture.approve()
        listener = socket.socket(); listener.bind(('127.0.0.1', 0)); listener.listen()
        server = uvicorn.Server(uvicorn.Config(fixture.app(), log_level='error', access_log=False, lifespan='off'))
        thread = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
        thread.start()
        def stop():
            server.should_exit = True; thread.join(10); listener.close()
            self.assertFalse(thread.is_alive(), 'Local fixture did not stop')
        self.addCleanup(stop)
        deadline = time.monotonic() + 10
        while not server.started and time.monotonic() < deadline: time.sleep(.01)
        self.assertTrue(server.started)
        client = CodingClient(listener.getsockname()[1], test_delegation.secret('jarvis-token'))
        self.assertTrue(client.capabilities()['submission_enabled'])
        self.assertFalse(client.capabilities()['submission_starts_runner'])
        self.assertEqual(connection['id'], client.connections(fixture.project)['connections'][0]['id'])
        tool = JarvisCodingTool(client, connection['id'], fixture.session)
        task = tool.submit('Make answer return 42', 'http-request-token-in-body')
        self.assertEqual('jarvis', task['origin'])
        # Validate the actual wire receipt with the independent desktop decoder too.
        decoder = (test_delegation.PRODUCT / 'packages/client/src/tasks.ts').as_uri()
        source = ('import {codingTask} from ' + json.dumps(decoder) + ';'
                  'let input="";for await(const part of process.stdin)input+=part;'
                  'process.stdout.write(codingTask(JSON.parse(input)).task_id);')
        checked = subprocess.run([shutil.which('node'), '--input-type=module', '-e', source],
            input=json.dumps(task), capture_output=True, text=True, timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        self.assertEqual(0, checked.returncode, checked.stderr)
        self.assertEqual(task['task_id'], checked.stdout)
        self.assertEqual(task['task_id'], tool.submit('Make answer return 42', 'http-request-token-in-body')['task_id'])
        self.assertEqual(task['task_id'], client.lookup(connection['id'], 'http-request-token-in-body')['task']['task_id'])
        self.assertEqual('queued', tool.status(task['task_id'])['state'])
        self.assertEqual('cancelled', tool.cancel(task['task_id'])['state'])
        another_session = fixture.core.create_conversation('owner', fixture.project)
        other_task = client.submit(connection['id'], 'Another session task', another_session, 'other-session')
        with self.assertRaises(CodingServiceError) as caught: tool.cancel(other_task['task_id'])
        self.assertEqual('task_outside_tool_binding', caught.exception.code)
        self.assertEqual('queued', client.task(other_task['task_id'])['state'])
        client.cancel(other_task['task_id'])
        self.assertEqual(0, fixture.provider.calls)
        # The independent desktop role uses the identical service endpoint and client.
        owner = CodingClient(listener.getsockname()[1], test_delegation.secret('owner-token'))
        direct = owner.approve_connection(fixture.project, delegate_token_sha256=fixture.credentials[0].token_sha256,
            template=fixture.template, total_calls=2, expires=int(time.time())+3600,
            expected_policy_version=fixture.core._owned('owner', fixture.project)['version'], request_id='approve-direct')
        result = owner.submit(direct['id'], 'Review internal project', fixture.session, 'direct-request')
        self.assertEqual('desktop', result['origin'])
        self.assertEqual('revoked', owner.revoke_connection(direct['id'])['state'])
        self.assertEqual('cancelled', owner.task(result['task_id'])['state'])
        from skyra_coding_client import ConversationCodingTool
        bound = owner.approve_connection(fixture.project, delegate_token_sha256=fixture.credentials[1].token_sha256,
            template=fixture.template, total_calls=2, expires=int(time.time())+3600,
            expected_policy_version=fixture.core._owned('owner', fixture.project)['version'], request_id='conversation-binding')
        command = ConversationCodingTool(client, bound['id'], fixture.session)
        self.assertIsNone(command.lookup('new-command'))
        submitted = command.submit('Make answer return 42', 'new-command')
        self.assertEqual(submitted, command.lookup('new-command'))
        identity = submitted['task']['task_id']
        self.assertEqual('queued', command.status(identity)['task']['state'])
        cancelled = command.cancel(identity)
        self.assertEqual('cancelled', cancelled['task']['state'])
        self.assertEqual(cancelled, command.cancel(identity))
        self.assertFalse(command.withdraw('new-command')['withdrawn'])
        self.assertTrue(command.withdraw('never-admitted')['withdrawn'])
        with self.assertRaises(CodingServiceError) as withdrawn:
            command.submit('A delayed request must stay sealed', 'never-admitted')
        self.assertEqual('http_409', withdrawn.exception.code)

    def local_server(self, handler):
        server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        def stop(): server.shutdown(); server.server_close(); thread.join(5)
        self.addCleanup(stop)
        return server.server_port

    def test_redirect_cannot_forward_bearer_to_another_origin(self):
        received = []
        class Destination(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                received.append(self.headers.get('Authorization'))
                self.send_response(200); self.end_headers(); self.wfile.write(b'{}')
        destination = self.local_server(Destination)
        class Redirect(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                self.send_response(302)
                self.send_header('Location', f'http://127.0.0.1:{destination}/capture')
                self.end_headers()
            do_POST = do_GET
        port = self.local_server(Redirect)
        client = CodingClient(port, 'x' * 40)
        with self.assertRaises(CodingServiceError) as caught: client.capabilities()
        self.assertEqual('http_302', caught.exception.code)
        with self.assertRaises(CodingServiceError) as caught:
            client.submit('connection', 'goal', 'session', 'redirect-request')
        self.assertTrue(caught.exception.uncertain)
        self.assertEqual([], received)

    def test_bounded_response_and_safe_http_errors(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                self.send_response(403); self.end_headers()
                self.wfile.write(b'PRIVATE_RESPONSE_MUST_NOT_APPEAR')
            def do_POST(self):
                self.send_response(200); self.end_headers()
                self.wfile.write(b'x' * 1048577)
        client = CodingClient(self.local_server(Handler), 'x' * 40)
        with self.assertRaises(CodingServiceError) as caught: client.capabilities()
        self.assertEqual('http_403', str(caught.exception))
        self.assertNotIn('PRIVATE', repr(caught.exception))
        with self.assertRaises(CodingServiceError) as caught: client.cancel('task')
        self.assertEqual('response_too_large', caught.exception.code)
        self.assertTrue(caught.exception.uncertain)

    def test_transport_failure_is_uncertain_for_submission_and_is_not_retried(self):
        listener = socket.socket(); listener.bind(('127.0.0.1', 0))
        self.addCleanup(listener.close)
        client = CodingClient(listener.getsockname()[1], 'x' * 40, timeout=1)
        with self.assertRaises(CodingServiceError) as caught:
            client.submit('connection', 'goal', 'session', 'stable-request')
        self.assertEqual('connection_failed', caught.exception.code)
        self.assertTrue(caught.exception.uncertain)

    def test_invalid_host_credentials_and_paths_reject_locally(self):
        for args in ((True, 'x'*40), (80, 'x'*40), (8010, 'short'), (8010, 'x'*40+'\n')):
            with self.assertRaises(ValueError): CodingClient(*args)
        client = CodingClient(8010, 'x'*40)
        for identity in ('../other', 'http://outside', 'a?token=value', 'x/y'):
            with self.assertRaises(ValueError): client.task(identity)


if __name__ == '__main__': unittest.main()

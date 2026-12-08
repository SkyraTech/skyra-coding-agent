"""Route-level compatibility tests for Coding Agent exception contracts.

Verifies that dual-exception handling across all 5 API modules preserves
HTTP status codes (403, 409, 400, 500), authentication/authorization barriers,
request ID preservation, and error payload privacy for both local Coding Agent
exceptions and legacy Jarvis exceptions.
"""

from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
for path in [
    ROOT / 'services/coding/src',
    ROOT / 'packages/file-skills/src',
    ROOT.parent / 'skyra-jarvis/services/core/src',
    ROOT.parent / 'skyra-jarvis/packages/agent-runtime/src',
    ROOT.parent / 'skyra-jarvis/workers/coding/src',
]:
    sys.path.insert(0, str(path))

from fastapi.testclient import TestClient
from jarvis_core.api import create_app, Credential
from jarvis_core.store import Core, Conflict as JarvisConflict, Denied as JarvisDenied
from skyra_coding_service.errors import CodingError, Conflict as LocalConflict, Denied as LocalDenied
from skyra_coding_service.goal_api import install_goal_routes
from skyra_coding_service.proposal_api import install_proposal_routes
from skyra_coding_service.attachments_api import install_attachments
from skyra_coding_service.chat_dispatch import install_chat_dispatch
from skyra_coding_service.document_api import install_document_routes
from skyra_coding_service.document_chats import ConversationDocuments


class ExceptionCompatibilityRouteTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_path = Path(self.temp_dir.name) / 'core.sqlite3'
        with closing(Core(str(self.db_path))) as core:
            self.project_id = core.create_project('owner', 'test_proj')
            self.conv_id = core.create_conversation('owner', self.project_id)

        self.owner_token = 'a' * 32
        self.worker_token = 'b' * 32
        self.cred_controller = Credential(
            token_sha256=hashlib.sha256(self.owner_token.encode()).hexdigest(),
            actor='owner',
            role='controller',
        )
        self.cred_worker = Credential(
            token_sha256=hashlib.sha256(self.worker_token.encode()).hexdigest(),
            actor='worker_user',
            role='worker',
            projects=frozenset([self.project_id]),
        )

        self.app = create_app(str(self.db_path), credentials=(self.cred_controller, self.cred_worker))
        self.runtime = MagicMock()
        self.dispatcher_mock = MagicMock()
        install_goal_routes(self.app, str(self.db_path), self.runtime, self.dispatcher_mock)
        self.worker_mock = MagicMock()
        install_proposal_routes(self.app, str(self.db_path), self.worker_mock, (self.cred_controller, self.cred_worker))
        install_attachments(self.app, str(self.db_path))
        self.dispatcher = install_chat_dispatch(self.app, str(self.db_path), self.runtime)
        self.doc_service = MagicMock(spec=ConversationDocuments)
        install_document_routes(self.app, str(self.db_path), self.doc_service)

        self.client = TestClient(
            self.app,
            raise_server_exceptions=False,
            base_url='http://127.0.0.1',
            client=('127.0.0.1', 50000),
        )
        self.headers_owner = {'Authorization': f'Bearer {self.owner_token}'}
        self.headers_worker = {'Authorization': f'Bearer {self.worker_token}'}

    def tearDown(self):
        self.client.close()
        self.temp_dir.cleanup()

    # -------------------------------------------------------------------------
    # 1. Goal API Dual-Exception Compatibility
    # -------------------------------------------------------------------------
    def test_goal_api_denied_compatibility(self):
        url = f'/v1/conversations/{self.conv_id}/goals'

        with patch('skyra_coding_service.goal_runs.GoalRuns.listing', side_effect=LocalDenied('local access denied')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 403)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertIn('request_id', r.json()['error'])
            self.assertNotIn('local access denied', r.text)

        with patch('skyra_coding_service.goal_runs.GoalRuns.listing', side_effect=JarvisDenied('jarvis access denied')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 403)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertNotIn('jarvis access denied', r.text)

    def test_goal_api_conflict_compatibility(self):
        url = f'/v1/conversations/{self.conv_id}/goals'

        with patch('skyra_coding_service.goal_runs.GoalRuns.listing', side_effect=LocalConflict('local collision')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 409)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertNotIn('local collision', r.text)

        with patch('skyra_coding_service.goal_runs.GoalRuns.listing', side_effect=JarvisConflict('jarvis collision')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 409)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertNotIn('jarvis collision', r.text)

    def test_goal_api_value_and_unexpected_errors(self):
        url = f'/v1/conversations/{self.conv_id}/goals'

        with patch('skyra_coding_service.goal_runs.GoalRuns.listing', side_effect=ValueError('malformed state')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 400)
            self.assertEqual(r.json()['error']['code'], 'http_error')

        with patch('skyra_coding_service.goal_runs.GoalRuns.listing', side_effect=RuntimeError('catastrophic failure')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 500)
            self.assertEqual(r.json()['error']['code'], 'internal_error')

    def test_goal_api_authorization_barriers(self):
        url = f'/v1/conversations/{self.conv_id}/goals'
        # Unauthenticated request fails closed
        r = self.client.get(url)
        self.assertEqual(r.status_code, 401)

        # Worker role lacks controller authorization
        r = self.client.get(url, headers=self.headers_worker)
        self.assertEqual(r.status_code, 403)

    # -------------------------------------------------------------------------
    # 2. Proposal API Dual-Exception Compatibility
    # -------------------------------------------------------------------------
    def test_proposal_api_denied_compatibility(self):
        url = f'/v1/conversations/{self.conv_id}/changes/{"p"*32}'

        with patch('skyra_coding_service.proposal_review.ProposalReview.review', side_effect=LocalDenied('denied proposal')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 403)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertNotIn('denied proposal', r.text)

        with patch('skyra_coding_service.proposal_review.ProposalReview.review', side_effect=JarvisDenied('jarvis denied proposal')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 403)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertNotIn('jarvis denied proposal', r.text)

    def test_proposal_api_conflict_compatibility(self):
        url = f'/v1/conversations/{self.conv_id}/changes/{"p"*32}'

        with patch('skyra_coding_service.proposal_review.ProposalReview.review', side_effect=LocalConflict('stale proposal hash')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 409)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertNotIn('stale proposal hash', r.text)

        with patch('skyra_coding_service.proposal_review.ProposalReview.review', side_effect=JarvisConflict('jarvis stale proposal')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 409)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertNotIn('jarvis stale proposal', r.text)

    def test_proposal_api_value_and_unexpected_errors(self):
        url = f'/v1/conversations/{self.conv_id}/changes/{"p"*32}'

        with patch('skyra_coding_service.proposal_review.ProposalReview.review', side_effect=ValueError('invalid proposal')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 400)
            self.assertEqual(r.json()['error']['code'], 'http_error')

        with patch('skyra_coding_service.proposal_review.ProposalReview.review', side_effect=RuntimeError('unexpected crash')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 500)
            self.assertEqual(r.json()['error']['code'], 'internal_error')

    def test_proposal_api_authorization_barriers(self):
        url = f'/v1/conversations/{self.conv_id}/changes/{"p"*32}'
        self.assertEqual(self.client.get(url).status_code, 401)
        self.assertEqual(self.client.get(url, headers=self.headers_worker).status_code, 403)

    # -------------------------------------------------------------------------
    # 3. Attachments API Dual-Exception Compatibility
    # -------------------------------------------------------------------------
    def test_attachments_api_denied_compatibility(self):
        url = f'/v1/conversations/{self.conv_id}/attachments'

        with patch('skyra_coding_service.attachments.AttachmentStore.catalog', side_effect=LocalDenied('denied attachment')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 403)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertNotIn('denied attachment', r.text)

        with patch('skyra_coding_service.attachments.AttachmentStore.catalog', side_effect=JarvisDenied('jarvis denied attachment')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 403)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertNotIn('jarvis denied attachment', r.text)

    def test_attachments_api_conflict_compatibility(self):
        url = f'/v1/conversations/{self.conv_id}/attachments'

        with patch('skyra_coding_service.attachments.AttachmentStore.catalog', side_effect=LocalConflict('attachment modified')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 409)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertNotIn('attachment modified', r.text)

        with patch('skyra_coding_service.attachments.AttachmentStore.catalog', side_effect=JarvisConflict('jarvis attachment modified')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 409)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertNotIn('jarvis attachment modified', r.text)

    def test_attachments_api_value_and_unexpected_errors(self):
        url = f'/v1/conversations/{self.conv_id}/attachments'

        with patch('skyra_coding_service.attachments.AttachmentStore.catalog', side_effect=ValueError('invalid attachment')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 400)
            self.assertEqual(r.json()['error']['code'], 'http_error')

        with patch('skyra_coding_service.attachments.AttachmentStore.catalog', side_effect=RuntimeError('disk corruption')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 500)
            self.assertEqual(r.json()['error']['code'], 'internal_error')

    def test_attachments_api_authorization_barriers(self):
        url = f'/v1/conversations/{self.conv_id}/attachments'
        self.assertEqual(self.client.get(url).status_code, 401)
        self.assertEqual(self.client.get(url, headers=self.headers_worker).status_code, 403)

    # -------------------------------------------------------------------------
    # 4. Chat Dispatch API Dual-Exception Compatibility
    # -------------------------------------------------------------------------
    def test_chat_dispatch_invoke_denied_compatibility(self):
        url = f'/v1/model-turns/turn_001/dispatch'

        with patch.object(self.dispatcher, 'status', side_effect=LocalDenied('denied chat')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 403)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertNotIn('denied chat', r.text)

        with patch.object(self.dispatcher, 'status', side_effect=JarvisDenied('jarvis denied chat')):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 403)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertNotIn('jarvis denied chat', r.text)

    def test_chat_dispatch_responses_dual_compatibility(self):
        url = f'/v1/conversations/{self.conv_id}/response-status'
        body = {'message_ids': [1, 2, 3]}

        # Local Denied
        with patch.object(self.dispatcher, 'responses', side_effect=LocalDenied('denied history')):
            r = self.client.post(url, json=body, headers=self.headers_owner)
            self.assertEqual(r.status_code, 403)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertNotIn('denied history', r.text)

        # Legacy Denied
        with patch.object(self.dispatcher, 'responses', side_effect=JarvisDenied('jarvis denied history')):
            r = self.client.post(url, json=body, headers=self.headers_owner)
            self.assertEqual(r.status_code, 403)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertNotIn('jarvis denied history', r.text)

        # Local Conflict
        with patch.object(self.dispatcher, 'responses', side_effect=LocalConflict('history race')):
            r = self.client.post(url, json=body, headers=self.headers_owner)
            self.assertEqual(r.status_code, 409)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertNotIn('history race', r.text)

        # Legacy Conflict
        with patch.object(self.dispatcher, 'responses', side_effect=JarvisConflict('jarvis history race')):
            r = self.client.post(url, json=body, headers=self.headers_owner)
            self.assertEqual(r.status_code, 409)
            self.assertEqual(r.json()['error']['code'], 'http_error')
            self.assertNotIn('jarvis history race', r.text)

        # ValueError
        with patch.object(self.dispatcher, 'responses', side_effect=ValueError('bad ids')):
            r = self.client.post(url, json=body, headers=self.headers_owner)
            self.assertEqual(r.status_code, 400)
            self.assertEqual(r.json()['error']['code'], 'http_error')

    def test_chat_dispatch_authorization_barriers(self):
        url = f'/v1/model-turns/turn_001/dispatch'
        self.assertEqual(self.client.get(url).status_code, 401)
        self.assertEqual(self.client.get(url, headers=self.headers_worker).status_code, 403)

    # -------------------------------------------------------------------------
    # 5. Document API Dual-Exception Compatibility
    # -------------------------------------------------------------------------
    def test_document_api_denied_compatibility(self):
        url = f'/v1/conversations/{self.conv_id}/documents/{"d"*32}'

        self.doc_service.status.side_effect = LocalDenied('document denied')
        r = self.client.get(url, headers=self.headers_owner)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()['error']['code'], 'http_error')
        self.assertNotIn('document denied', r.text)

        self.doc_service.status.side_effect = JarvisDenied('jarvis document denied')
        r = self.client.get(url, headers=self.headers_owner)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()['error']['code'], 'http_error')
        self.assertNotIn('jarvis document denied', r.text)

    def test_document_api_conflict_compatibility(self):
        url = f'/v1/conversations/{self.conv_id}/documents/{"d"*32}'

        self.doc_service.status.side_effect = LocalConflict('document state changed')
        r = self.client.get(url, headers=self.headers_owner)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()['error']['code'], 'http_error')
        self.assertNotIn('document state changed', r.text)

        self.doc_service.status.side_effect = JarvisConflict('jarvis document state changed')
        r = self.client.get(url, headers=self.headers_owner)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()['error']['code'], 'http_error')
        self.assertNotIn('jarvis document state changed', r.text)

    def test_document_api_value_and_invalid_reference_errors(self):
        url = f'/v1/conversations/{self.conv_id}/documents/{"d"*32}'

        self.doc_service.status.side_effect = ValueError('invalid document request')
        r = self.client.get(url, headers=self.headers_owner)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()['error']['code'], 'http_error')

        # Invalid reference pattern fails closed immediately
        r_invalid = self.client.get(f'/v1/conversations/{self.conv_id}/documents/invalid_ref', headers=self.headers_owner)
        self.assertEqual(r_invalid.status_code, 400)

    def test_document_api_authorization_barriers(self):
        url = f'/v1/conversations/{self.conv_id}/documents/{"d"*32}'
        self.assertEqual(self.client.get(url).status_code, 401)
        self.assertEqual(self.client.get(url, headers=self.headers_worker).status_code, 403)

    # -------------------------------------------------------------------------
    # 6. Error Detail Privacy & Telemetry Isolation
    # -------------------------------------------------------------------------
    def test_sensitive_error_payload_is_never_leaked(self):
        """Verifies that internal sensitive tokens or exception args never appear in response bodies."""
        sensitive_string = 'SECRET_TOKEN_DO_NOT_DISCLOSE_987654321'
        url = f'/v1/conversations/{self.conv_id}/goals'

        with patch('skyra_coding_service.goal_runs.GoalRuns.listing', side_effect=LocalDenied(sensitive_string)):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 403)
            self.assertNotIn(sensitive_string, r.text)
            self.assertNotIn(sensitive_string, str(r.headers))

        with patch('skyra_coding_service.goal_runs.GoalRuns.listing', side_effect=LocalConflict(sensitive_string)):
            r = self.client.get(url, headers=self.headers_owner)
            self.assertEqual(r.status_code, 409)
            self.assertNotIn(sensitive_string, r.text)
            self.assertNotIn(sensitive_string, str(r.headers))


if __name__ == '__main__':
    unittest.main()

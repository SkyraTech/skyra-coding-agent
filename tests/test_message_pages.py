"""Actual API/database paging, scope and immutable history regression checks."""
import unittest
import test_delegation as fixture
from skyra_coding_service.history import read_page


class MessagePageTests(unittest.TestCase):
    setUp = fixture.DelegationTests.setUp
    tearDown = fixture.DelegationTests.tearDown
    credential = fixture.DelegationTests.credential
    app = fixture.DelegationTests.app
    call = fixture.DelegationTests.call

    def page(self, session=None, query='', token='owner-token'):
        return self.call('GET', f'/v1/conversations/{session or self.session}/message-page{query}', token=token)

    def test_latest_pages_are_chronological_stable_under_insert_and_read_only(self):
        ids = [self.core.append_message('owner', self.session, 'user', f'Message {n}', str(n)) for n in range(65)]
        first = self.page().json()
        self.assertEqual(ids[-20:], [row['id'] for row in first['messages']])
        self.assertTrue(first['has_more'])
        new = self.core.append_message('owner', self.session, 'assistant', 'New arrival', 'new')
        second = self.page(query=f"?before={first['next_before']}&limit=20").json()
        self.assertEqual(ids[-40:-20], [row['id'] for row in second['messages']])
        self.assertNotIn(new, [row['id'] for row in second['messages']])
        third = self.page(query=f"?before={second['next_before']}&limit=50").json()
        self.assertEqual(ids[:25], [row['id'] for row in third['messages']])
        self.assertFalse(third['has_more'])
        self.assertEqual(0, third['next_before'])
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM build_jobs').fetchone()[0])
        # Legacy SDK order and pagination remain intact.
        self.assertEqual(ids[:3], [row['id'] for row in self.core.messages('owner', self.session, 0, 3)])

    def test_cursor_and_authentication_do_not_cross_conversation_boundaries(self):
        other = self.core.append_message('owner', self.other_session, 'user', 'Private text', 'other')
        self.assertEqual(422, self.page(query=f'?before={other}').status_code)
        self.assertNotIn('Private text', self.page(query=f'?before={other}').text)
        self.assertEqual(403, self.page(token='worker-token').status_code)
        self.assertEqual(403, self.page(self.other_session, token='legacy-agent-token').status_code)
        self.assertEqual(200, self.page(token='legacy-agent-token').status_code)
        self.assertEqual({'messages': [], 'has_more': False, 'next_before': 0}, self.page().json())

    def test_limits_reject_before_database_work_and_preserve_outer_transaction(self):
        for query in ['?limit=0', '?limit=51', '?before=-1', '?before=9223372036854775808']:
            self.assertEqual(422, self.page(query=query).status_code)
        for kwargs in [{'before': True}, {'limit': False}, {'before': 1.5}, {'limit': 51}]:
            with self.assertRaises(ValueError): read_page(self.core, 'owner', self.session, **kwargs)
        with self.core.transaction():
            identity = self.core.append_message('owner', self.session, 'user', 'Transaction retained', 'txn')
            self.assertEqual(identity, read_page(self.core, 'owner', self.session)['messages'][0]['id'])
        self.assertEqual(1, len(self.core.messages('owner', self.session)))


if __name__ == '__main__': unittest.main()


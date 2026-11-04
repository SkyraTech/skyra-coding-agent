"""Real metadata transactions, migration, privacy and retry behaviour."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import unittest
import test_delegation as fixture
from jarvis_core import Core


class ChatMetadataTests(unittest.TestCase):
    setUp = fixture.DelegationTests.setUp
    tearDown = fixture.DelegationTests.tearDown
    credential = fixture.DelegationTests.credential
    app = fixture.DelegationTests.app
    call = fixture.DelegationTests.call

    def listing(self, **changes):
        token = changes.pop('token', 'owner-token')
        body = dict(search='', archived=False, limit=50); body.update(changes)
        return self.call('POST', f'/v1/projects/{self.project}/chat-catalog', body, token)

    def change(self, **changes):
        token = changes.pop('token', 'owner-token')
        conversation = changes.pop('conversation', self.session)
        body = dict(request_id='edit-1', expected_revision=0); body.update(changes)
        return self.call('POST', f'/v1/conversations/{conversation}/chat-metadata', body, token)

    def test_title_pin_archive_restore_do_not_mutate_messages_tasks_or_permissions(self):
        self.core.append_message('owner', self.session, 'user', 'Build the reusable\narticle dashboard', 'initial')
        messages = self.core.messages('owner', self.session)
        policy = dict(self.core._owned('owner', self.project))
        self.assertEqual('Build the reusable article dashboard', self.listing().json()['chats'][0]['title'])
        changed = self.change(title='Article dashboard', pinned=True, archived=True)
        self.assertEqual(200, changed.status_code, changed.text)
        self.assertEqual(1, changed.json()['revision'])
        self.assertEqual([], self.listing().json()['chats'])
        self.assertEqual(self.session, self.listing(archived=True, search='ARTICLE').json()['chats'][0]['id'])
        restored = self.change(request_id='restore', expected_revision=1, title=None, archived=False)
        self.assertEqual('Build the reusable article dashboard', restored.json()['title'])
        self.assertEqual(messages, self.core.messages('owner', self.session))
        self.assertEqual(policy, dict(self.core._owned('owner', self.project)))
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM build_jobs').fetchone()[0])

    def test_same_intent_recovers_receipt_and_stale_revision_cannot_overwrite(self):
        first = self.change(title='First title')
        self.assertEqual(200, first.status_code)
        self.assertEqual(200, self.change(request_id='second', expected_revision=1, title='Second title').status_code)
        self.assertEqual(first.json(), self.change(title='First title').json())
        self.assertEqual(409, self.change(title='Different payload').status_code)
        self.assertEqual(409, self.change(request_id='stale', title='Stale title').status_code)
        self.assertEqual('Second title', self.listing().json()['chats'][0]['title'])
        self.assertEqual(2, self.core.db.execute('SELECT count(*) FROM coding_chat_requests').fetchone()[0])

    def test_authority_validation_and_unicode_search(self):
        self.assertEqual(403, self.change(title='No', token='legacy-agent-token').status_code)
        self.assertEqual(403, self.listing(token='worker-token').status_code)
        self.assertEqual(200, self.change(title='Straße Planner').status_code)
        self.assertEqual(1, len(self.listing(search='STRASSE').json()['chats']))
        for changes in [dict(title=' '), dict(title='bad\u202etitle'), dict(pinned=1), dict(archived=None), dict(unknown='value')]:
            self.assertEqual(422, self.change(request_id='invalid', expected_revision=1, **changes).status_code)
        self.assertEqual(422, self.listing(search='a'*121).status_code)
        self.assertEqual(422, self.listing(limit=101).status_code)

    def test_two_editors_cannot_both_overwrite_same_revision(self):
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda n:self.change(request_id=f'editor-{n}',title=f'Title {n}'),range(2)))
        self.assertEqual([200,409],sorted(item.status_code for item in results))

    def test_pin_recent_order_and_reopen_preserve_project_boundaries(self):
        from skyra_coding_service.chats import catalog
        self.core.append_message('owner',self.session,'user','Older project plan','old')
        newer=self.core.create_conversation('owner',self.project)
        self.core.append_message('owner',newer,'user','Newest project plan','new')
        self.core.append_message('owner',self.other_session,'user','Foreign project text','other')
        self.assertEqual([newer,self.session],[row['id'] for row in self.listing().json()['chats']])
        self.assertEqual(200,self.change(pinned=True).status_code)
        with closing(Core(self.database)) as core:
            rows=catalog(core,'owner',self.project)['chats']
            self.assertEqual([self.session,newer],[row['id'] for row in rows])
            self.assertEqual([],catalog(core,'owner',self.project,search='%')['chats'])
            self.assertEqual([],catalog(core,'owner',self.project,search='Foreign')['chats'])
        blank=self.core.create_conversation('owner',self.project)
        self.assertEqual([self.session,blank,newer],[row['id'] for row in self.listing().json()['chats']])

    def test_foreign_owner_cannot_read_or_edit_chat_metadata(self):
        import hashlib
        from jarvis_core.api import Credential
        self.credentials.append(Credential(hashlib.sha256(fixture.secret('foreign-owner').encode()).hexdigest(),'intruder','controller',frozenset()))
        self.client.close();self.client=fixture.local_client(self.app())
        self.assertEqual(403,self.listing(token='foreign-owner').status_code)
        self.assertEqual(403,self.change(title='Not allowed',token='foreign-owner').status_code)
        self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM coding_chat_requests').fetchone()[0])

    def test_schema_19_migration_preserves_history_and_is_repeatable(self):
        self.core.append_message('owner',self.session,'user','Persisted chat','migration')
        self.core.db.execute('DROP TABLE coding_chat_requests')
        self.core.db.execute('DROP TABLE coding_chat_metadata')
        self.core.db.execute('DROP INDEX messages_conversation_page')
        self.core.db.execute('PRAGMA user_version=19')
        for _ in range(2):
            with closing(Core(self.database)) as core:
                self.assertEqual(21,core.db.execute('PRAGMA user_version').fetchone()[0])
                self.assertEqual('Persisted chat',core.messages('owner',self.session)[0]['content'])


if __name__ == '__main__': unittest.main()

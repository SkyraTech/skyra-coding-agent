"""Real metadata transactions, migration, privacy and retry behaviour."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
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
        self.core.db.execute('DROP TABLE IF EXISTS chat_attachments')
        self.core.db.execute('DROP INDEX messages_conversation_page')
        self.core.db.execute('PRAGMA user_version=19')
        for _ in range(2):
            with closing(Core(self.database)) as core:
                self.assertEqual(21,core.db.execute('PRAGMA user_version').fetchone()[0])
                self.assertEqual('Persisted chat',core.messages('owner',self.session)[0]['content'])


class ChatMetadataCodingStoreIntegrationTests(unittest.TestCase):
    """Isolated integration tests verifying chats.py against CodingStore.

    Validates that the existing chat presentation metadata consumer operates
    safely and correctly against the independent CodingStore foundation without
    depending on Jarvis Core, while enforcing ownership, revision control,
    idempotency, and local exception contracts.
    """

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / 'coding.sqlite3'
        from skyra_coding_service.store import CodingStore
        self.store = CodingStore(self.db_path)
        from skyra_coding_service import chats
        self.chats = chats
        from skyra_coding_service.errors import Conflict as LocalConflict, Denied as LocalDenied
        self.LocalConflict = LocalConflict
        self.LocalDenied = LocalDenied

        # Set up test project and conversation in CodingStore
        self.owner = 'owner'
        self.other = 'other'
        self.project = self.store.create_project(self.owner, 'Chat Test Project')
        self.other_project = self.store.create_project(self.other, 'Other Project')
        self.session = self.store.create_conversation(self.owner, self.project)
        self.other_session = self.store.create_conversation(self.other, self.other_project)

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_title_pin_archive_restore_and_automatic_title(self):
        # 1. Automatic title from first user message
        self.store.append_message(self.owner, self.session, 'user', 'Build the reusable\narticle dashboard', 'msg-init')
        cat = self.chats.catalog(self.store, self.owner, self.project)
        self.assertEqual(len(cat['chats']), 1)
        self.assertEqual('Build the reusable article dashboard', cat['chats'][0]['title'])
        self.assertFalse(cat['chats'][0]['custom_title'])
        self.assertFalse(cat['chats'][0]['pinned'])
        self.assertFalse(cat['chats'][0]['archived'])
        self.assertEqual(0, cat['chats'][0]['revision'])

        # 2. Update custom title, pin, archive
        changed = self.chats.update(self.store, self.owner, self.session, 'edit-1', 0,
                                    title='Article dashboard', pinned=True, archived=True)
        self.assertEqual('Article dashboard', changed['title'])
        self.assertTrue(changed['custom_title'])
        self.assertTrue(changed['pinned'])
        self.assertTrue(changed['archived'])
        self.assertEqual(1, changed['revision'])

        # 3. Active catalog excludes archived chat
        self.assertEqual([], self.chats.catalog(self.store, self.owner, self.project)['chats'])

        # 4. Archived catalog contains chat with Unicode search
        archived_cat = self.chats.catalog(self.store, self.owner, self.project, archived=True, search='ARTICLE')
        self.assertEqual(1, len(archived_cat['chats']))
        self.assertEqual(self.session, archived_cat['chats'][0]['id'])

        # 5. Restore: title=None restores automatic title, archived=False unarchives
        restored = self.chats.update(self.store, self.owner, self.session, 'restore', 1,
                                     title=None, archived=False)
        self.assertEqual('Build the reusable article dashboard', restored['title'])
        self.assertFalse(restored['custom_title'])
        self.assertFalse(restored['archived'])
        self.assertEqual(2, restored['revision'])

    def test_idempotent_request_and_stale_revision_conflict(self):
        first = self.chats.update(self.store, self.owner, self.session, 'req-idemp', 0, title='First title')
        self.assertEqual(1, first['revision'])
        self.assertEqual('First title', first['title'])

        # Repeated request with same request_id returns identical result without revision increment
        second = self.chats.update(self.store, self.owner, self.session, 'req-idemp', 0, title='First title')
        self.assertEqual(first, second)

        # Same request_id with different payload raises LocalConflict
        with self.assertRaises(self.LocalConflict) as ctx:
            self.chats.update(self.store, self.owner, self.session, 'req-idemp', 0, title='Different payload')
        self.assertIn('Chat request identity reused', str(ctx.exception))

        # Stale revision raises LocalConflict
        with self.assertRaises(self.LocalConflict) as ctx:
            self.chats.update(self.store, self.owner, self.session, 'req-stale', 0, title='Stale title')
        self.assertIn('Chat changed; refresh before editing', str(ctx.exception))

    def test_unicode_casefold_search_and_pinning_order(self):
        self.store.append_message(self.owner, self.session, 'user', 'Straße Planner', 'msg-1')
        newer = self.store.create_conversation(self.owner, self.project)
        self.store.append_message(self.owner, newer, 'user', 'Newest project plan', 'msg-2')

        # Newer conversation ordered first by default
        chats = self.chats.catalog(self.store, self.owner, self.project)['chats']
        self.assertEqual([newer, self.session], [c['id'] for c in chats])

        # Pin older session: moves to top
        self.chats.update(self.store, self.owner, self.session, 'pin-1', 0, pinned=True)
        chats_pinned = self.chats.catalog(self.store, self.owner, self.project)['chats']
        self.assertEqual([self.session, newer], [c['id'] for c in chats_pinned])

        # Unicode casefold search: 'STRASSE' matches 'Straße Planner'
        search_res = self.chats.catalog(self.store, self.owner, self.project, search='STRASSE')
        self.assertEqual(1, len(search_res['chats']))
        self.assertEqual(self.session, search_res['chats'][0]['id'])

    def test_foreign_owner_cannot_read_or_edit_metadata(self):
        # Foreign owner attempting to read alice's chat catalog
        with self.assertRaises(self.LocalDenied):
            self.chats.catalog(self.store, self.other, self.project)

        # Foreign owner attempting to update alice's chat metadata
        with self.assertRaises(self.LocalDenied):
            self.chats.update(self.store, self.other, self.session, 'hack-1', 0, title='Unauthorized')

        # Foreign owner attempting to access info
        with self.assertRaises(self.LocalDenied):
            self.chats.info(self.store, self.other, self.project, self.session)

    def test_chat_outside_project_info_denied(self):
        # Conversation owned by same actor but belonging to a different project
        p2 = self.store.create_project(self.owner, 'Second Owner Project')
        c2 = self.store.create_conversation(self.owner, p2)
        with self.assertRaises(self.LocalDenied) as ctx:
            self.chats.info(self.store, self.owner, self.project, c2)
        self.assertIn('Chat outside project', str(ctx.exception))

    def test_invalid_input_validations(self):
        for bad_title in ['', '   ', 'bad\u202etitle', 'a' * 121]:
            with self.assertRaises(ValueError):
                self.chats.update(self.store, self.owner, self.session, 'req-inv', 0, title=bad_title)
        for bad_flag in [1, 'true', None]:
            with self.assertRaises(ValueError):
                self.chats.update(self.store, self.owner, self.session, 'req-inv', 0, pinned=bad_flag)
        with self.assertRaises(ValueError):
            self.chats.catalog(self.store, self.owner, self.project, search='a' * 121)
        with self.assertRaises(ValueError):
            self.chats.catalog(self.store, self.owner, self.project, limit=0)
        with self.assertRaises(ValueError):
            self.chats.catalog(self.store, self.owner, self.project, limit=101)

    def test_transaction_rollback_on_event_failure(self):
        original_event = self.store._event

        def failing_event(project, kind, subject):
            original_event(project, kind, subject)
            if kind == 'coding.chat_updated':
                raise RuntimeError('Simulated failure during chat update event')

        with patch.object(self.store, '_event', side_effect=failing_event):
            with self.assertRaises(RuntimeError):
                self.chats.update(self.store, self.owner, self.session, 'rollback-req', 0, title='Rollback Title')

        # Verify revision remains 0 and title not committed
        chat = self.chats._chat(self.store, self.session)
        self.assertEqual(0, chat['revision'])
        self.assertFalse(chat['custom_title'])
        # coding_chat_requests has 0 rows for this request
        reqs = self.store.db.execute("SELECT count(*) FROM coding_chat_requests WHERE conversation=?",
                                     (self.session,)).fetchone()[0]
        self.assertEqual(0, reqs)

    def test_chats_info_shape_types_and_legacy_parity(self):
        # 1. Newly initialized conversation with no messages
        info_empty = self.chats.info(self.store, self.owner, self.project, self.session)
        self.assertEqual(self.project, info_empty["project_id"])
        chat = info_empty["chat"]
        self.assertEqual(self.session, chat["id"])
        self.assertEqual("New chat", chat["title"])
        self.assertFalse(chat["custom_title"])
        self.assertFalse(chat["pinned"])
        self.assertFalse(chat["archived"])
        self.assertEqual(0, chat["revision"])
        self.assertEqual(0, chat["message_count"])

        # Field types verification
        self.assertIsInstance(chat["id"], str)
        self.assertIsInstance(chat["title"], str)
        self.assertIsInstance(chat["custom_title"], bool)
        self.assertIsInstance(chat["pinned"], bool)
        self.assertIsInstance(chat["archived"], bool)
        self.assertIsInstance(chat["revision"], int)
        self.assertIsInstance(chat["message_count"], int)

        # 2. Append message updates automatic title and message_count
        self.store.append_message(self.owner, self.session, "user", "Dashboard v3 Plan", "m-info-1")
        info_msg = self.chats.info(self.store, self.owner, self.project, self.session)
        self.assertEqual("Dashboard v3 Plan", info_msg["chat"]["title"])
        self.assertFalse(info_msg["chat"]["custom_title"])
        self.assertEqual(1, info_msg["chat"]["message_count"])

        # 3. Update title and pinned
        self.chats.update(self.store, self.owner, self.session, "edit-info", 0, title="Custom Title", pinned=True)
        info_updated = self.chats.info(self.store, self.owner, self.project, self.session)
        self.assertEqual("Custom Title", info_updated["chat"]["title"])
        self.assertTrue(info_updated["chat"]["custom_title"])
        self.assertTrue(info_updated["chat"]["pinned"])
        self.assertEqual(1, info_updated["chat"]["revision"])

        # 4. Compare directly against legacy Core fixture
        legacy_db = Path(self.temp_dir.name) / "legacy_parity.sqlite3"
        with closing(Core(str(legacy_db))) as legacy_core:
            leg_proj = legacy_core.create_project(self.owner, "Legacy Proj")
            leg_conv = legacy_core.create_conversation(self.owner, leg_proj)
            legacy_core.append_message(self.owner, leg_conv, "user", "Dashboard v3 Plan", "leg-m1")
            self.chats.update(legacy_core, self.owner, leg_conv, "edit-leg", 0, title="Custom Title", pinned=True)
            leg_info = self.chats.info(legacy_core, self.owner, leg_proj, leg_conv)

            # Assert exact key structure and value equivalence
            self.assertEqual(set(info_updated.keys()), set(leg_info.keys()))
            self.assertEqual(set(info_updated["chat"].keys()), set(leg_info["chat"].keys()))
            for key in ["title", "custom_title", "pinned", "archived", "revision", "message_count"]:
                self.assertEqual(info_updated["chat"][key], leg_info["chat"][key], f"Mismatch on {key}")

    def test_idempotency_extended_reused_id_payload_variants(self):
        # Initial successful update
        res = self.chats.update(self.store, self.owner, self.session, "idemp-ext", 0, title="Base Title", pinned=False, archived=False)
        self.assertEqual(1, res["revision"])

        # Replay with same request_id and identical payload succeeds
        replay = self.chats.update(self.store, self.owner, self.session, "idemp-ext", 0, title="Base Title", pinned=False, archived=False)
        self.assertEqual(res, replay)

        # Reusing same request_id with altered pinned state raises LocalConflict
        with self.assertRaises(self.LocalConflict) as ctx:
            self.chats.update(self.store, self.owner, self.session, "idemp-ext", 0, title="Base Title", pinned=True, archived=False)
        self.assertIn("Chat request identity reused", str(ctx.exception))

        # Reusing same request_id with altered archived state raises LocalConflict
        with self.assertRaises(self.LocalConflict) as ctx:
            self.chats.update(self.store, self.owner, self.session, "idemp-ext", 0, title="Base Title", pinned=False, archived=True)
        self.assertIn("Chat request identity reused", str(ctx.exception))

        # Reusing same request_id with altered expected_revision raises LocalConflict
        with self.assertRaises(self.LocalConflict) as ctx:
            self.chats.update(self.store, self.owner, self.session, "idemp-ext", 1, title="Base Title", pinned=False, archived=False)
        self.assertIn("Chat request identity reused", str(ctx.exception))

        # Invalid update input leaves zero receipts in coding_chat_requests
        with self.assertRaises(ValueError):
            self.chats.update(self.store, self.owner, self.session, "failed-input-req", 1, title="   ")
        count = self.store.db.execute("SELECT count(*) FROM coding_chat_requests WHERE request_id='failed-input-req'").fetchone()[0]
        self.assertEqual(0, count)

    def test_concurrent_editors_on_coding_store(self):
        from skyra_coding_service.store import CodingStore
        new_conv = self.store.create_conversation(self.owner, self.project)

        def attempt_edit(n):
            store = CodingStore(self.db_path)
            try:
                return ("OK", self.chats.update(store, self.owner, new_conv, f"concurrent-{n}", 0, title=f"Title {n}"))
            except self.LocalConflict as exc:
                return ("CONFLICT", str(exc))
            finally:
                store.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(attempt_edit, i) for i in range(2)]
            results = [f.result()[0] for f in futures]

        self.assertEqual(["CONFLICT", "OK"], sorted(results))
        # Verify final revision is exactly 1
        chat = self.chats.info(self.store, self.owner, self.project, new_conv)["chat"]
        self.assertEqual(1, chat["revision"])

    def test_auto_title_whitespace_and_long_unicode_parity(self):
        # 1. Whitespace collapsing: internal tabs, newlines, and multi-spaces
        c_space = self.store.create_conversation(self.owner, self.project)
        self.store.append_message(self.owner, c_space, "user", "  \n\t  Building   an  \t  article \n\n system   ", "msg-space")
        info_space = self.chats.info(self.store, self.owner, self.project, c_space)
        self.assertEqual("Building an article system", info_space["chat"]["title"])

        # 2. Long Unicode text with multi-byte characters truncated to 120 chars
        c_long = self.store.create_conversation(self.owner, self.project)
        unicode_text = "Γειά σου Κόσμε! " * 50  # Much longer than 512 chars
        self.store.append_message(self.owner, c_long, "user", unicode_text, "msg-long")
        info_long = self.chats.info(self.store, self.owner, self.project, c_long)
        self.assertLessEqual(len(info_long["chat"]["title"]), 120)
        self.assertTrue(info_long["chat"]["title"].startswith("Γειά σου Κόσμε!"))

        # 3. Nonexistent conversation raises LocalDenied
        with self.assertRaises(self.LocalDenied) as ctx:
            self.chats.info(self.store, self.owner, self.project, "nonexistent-conversation-id")
        self.assertIn("Conversation unavailable", str(ctx.exception))


if __name__ == '__main__': unittest.main()

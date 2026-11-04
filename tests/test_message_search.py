"""Real owned search/window API: stable pages, privacy and zero execution effects."""
import unittest
import test_delegation as fixture
from skyra_coding_service.history import read_window


class MessageSearchTests(unittest.TestCase):
    setUp = fixture.DelegationTests.setUp
    tearDown = fixture.DelegationTests.tearDown
    credential = fixture.DelegationTests.credential
    app = fixture.DelegationTests.app
    call = fixture.DelegationTests.call

    def search(self, **changes):
        token=changes.pop('token','owner-token')
        body=dict(query='needle',limit=10);body.update(changes)
        return self.call('POST',f'/v1/projects/{self.project}/message-search',body,token)

    def window(self, message, session=None, limit=20, token='owner-token'):
        return self.call('GET',f'/v1/conversations/{session or self.session}/message-window?message={message}&limit={limit}',token=token)

    def test_snapshot_pages_exclude_new_inserts_and_other_projects_without_mutating_history(self):
        ids=[self.core.append_message('owner',self.session,'user',f'needle {n}',str(n)) for n in range(35)]
        foreign=self.core.append_message('owner',self.other_session,'user','needle foreign private','foreign')
        events=self.core.db.execute('SELECT count(*) FROM events').fetchone()[0]
        first=self.search().json()
        self.assertEqual(self.project,first['project_id'])
        self.assertEqual(ids[-1:-11:-1],[row['message_id'] for row in first['results']])
        self.assertEqual(events,self.core.db.execute('SELECT count(*) FROM events').fetchone()[0])
        latest=self.core.append_message('owner',self.session,'user','needle newest','newest')
        all_ids=[row['message_id'] for row in first['results']];page=first
        while page['has_more']:
            page=self.search(before=page['next_before'],snapshot=first['snapshot']).json()
            self.assertEqual(first['snapshot'],page['snapshot'])
            all_ids.extend(row['message_id'] for row in page['results'])
        self.assertEqual(ids[::-1],all_ids)
        self.assertNotIn(latest,all_ids)
        self.assertEqual(422,self.search(before=foreign,snapshot=latest).status_code)
        self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM build_jobs').fetchone()[0])

    def test_archives_tools_unicode_and_literal_matching(self):
        self.core.append_message('owner',self.session,'user','ß'*200+' Straße marker','unicode')
        result=self.search(query='STRASSE').json()['results'][0]
        self.assertIn('Straße',result['snippet']);self.assertLessEqual(len(result['snippet']),260)
        tool=self.core.append_message('owner',self.session,'tool','{"value":"tool-only-term"}','tool')
        self.assertEqual([],self.search(query='tool-only-term').json()['results'])
        self.assertEqual(tool,self.search(query='tool-only-term',include_tools=True).json()['results'][0]['message_id'])
        self.call('POST',f'/v1/conversations/{self.session}/chat-metadata',dict(request_id='archive',expected_revision=0,archived=True),'owner-token')
        self.assertEqual([],self.search(query='marker').json()['results'])
        self.assertTrue(self.search(query='marker',include_archived=True).json()['results'][0]['archived'])
        self.assertEqual([],self.search(query="%' OR 1=1 --",include_archived=True).json()['results'])

    def test_windows_bind_exact_message_and_contiguous_context(self):
        ids=[self.core.append_message('owner',self.session,'user',f'Message {n}',str(n)) for n in range(70)]
        for message in (ids[0],ids[34],ids[-1]):
            response=self.window(message);self.assertEqual(200,response.status_code,response.text)
            page=response.json();found=[row['id'] for row in page['messages']]
            self.assertIn(message,found);self.assertEqual(sorted(set(found)),found);self.assertLessEqual(len(found),20)
            self.assertEqual(self.project,page['project_id']);self.assertEqual(self.session,page['conversation_id'])
            if page['has_more']:
                older=self.call('GET',f"/v1/conversations/{self.session}/message-page?before={page['next_before']}&limit=20",token='owner-token').json()
                self.assertTrue(all(row['id']<found[0] for row in older['messages']))
        self.assertTrue(self.window(ids[0]).json()['has_newer'])
        self.assertFalse(self.window(ids[-1]).json()['has_newer'])
        self.assertEqual([ids[34]],[row['id'] for row in self.window(ids[34],limit=1).json()['messages']])
        foreign=self.core.append_message('owner',self.other_session,'user','Private anchor','foreign')
        response=self.window(foreign);self.assertEqual(422,response.status_code);self.assertNotIn('Private anchor',response.text)
        with self.core.transaction():self.assertEqual(ids[1],read_window(self.core,'owner',self.session,ids[1])['anchor_id'])

    def test_search_bounds_roles_and_project_bound_chat_info(self):
        for changes in [dict(query=' '),dict(query='a'*121),dict(limit=51),dict(snapshot=-1),dict(include_tools='true'),dict(policy='full')]:
            self.assertEqual(422,self.search(**changes).status_code)
        self.assertEqual(403,self.search(token='jarvis-token').status_code)
        self.assertEqual(403,self.search(token='worker-token').status_code)
        self.assertEqual(403,self.call('GET',f'/v1/projects/{self.project}/chats/{self.other_session}',token='owner-token').status_code)
        self.assertEqual(self.session,self.call('GET',f'/v1/projects/{self.project}/chats/{self.session}',token='owner-token').json()['chat']['id'])
        import hashlib
        from jarvis_core.api import Credential
        self.credentials.append(Credential(hashlib.sha256(fixture.secret('foreign-owner').encode()).hexdigest(),'intruder','controller',frozenset()))
        self.client.close();self.client=fixture.local_client(self.app())
        private=self.core.append_message('owner',self.session,'user','private owned needle','private')
        self.assertEqual(403,self.search(token='foreign-owner').status_code)
        self.assertEqual(403,self.window(private,token='foreign-owner').status_code)

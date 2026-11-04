"""Delayed document dependencies and turn-scoped Stop through the real dispatcher."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import json
import threading
import time
import unittest

import test_document_host as host_fixture
import test_project_chat as fixture
from jarvis_core import Core, Denied, Conflict
from skyra_file_skills.document_agent import DocumentAgent, DocumentJobRequest
from skyra_coding_service.chat_dispatch import ChatDispatcher
from skyra_coding_service.project_chat import ProjectConversation


class GatedAgent(DocumentAgent):
    def __init__(self, python):
        super().__init__(python)
        self.entered = threading.Event()
        self.release = threading.Event()
        self.converted = threading.Event()
        self.calls = []
        self.fail = False

    def create(self, spec):
        self.calls.append('create')
        self.entered.set()
        if not self.release.wait(10):
            raise RuntimeError('Synthetic dependency deadline')
        if self.fail:
            raise RuntimeError('Synthetic failure; do not expose provider or source details')
        return super().create(spec)

    def convert(self, *args):
        self.calls.append('convert')
        self.converted.set()
        return super().convert(*args)


class DocumentDependencyTests(unittest.TestCase):
    def setUp(self):
        host_fixture.DocumentHostTests.setUp(self)
        self.agent = GatedAgent(str(fixture.ROOT / '.runtime/document-reader-env/Scripts/python.exe'))
        self.host.jobs.agent = self.agent
        self.core.set_policy('owner', self.project, 'full', [])
        self.wait_requested = threading.Event()
        self.dispatchers = []

    def tearDown(self):
        self.agent.release.set()
        for dispatcher in self.dispatchers:
            dispatcher.close()
            dispatcher.executor.shutdown(wait=True)
        host_fixture.DocumentHostTests.tearDown(self)

    def start(self, source=None):
        test = self
        class Provider(fixture.Provider):
            def complete(self, system, context, schema):
                payload = json.loads(context)
                self.calls.append(payload)
                if len(self.calls) == 1 and source is None:
                    operation = {'operation': 'create', 'spec': {'schema_version': 1, 'title': 'Synthetic dependency', 'blocks': []}}
                elif len(self.calls) <= (2 if source is None else 1):
                    job = source or payload['investigation']['tool_results'][-1]['result']['job_id']
                    test.wait_requested.set()
                    operation = {'operation': 'convert', 'source_job_id': job, 'target': 'md'}
                else:
                    return json.dumps({'reply': 'The document operation status is recorded in this chat.'}), {'input_tokens':11,'output_tokens':3,'total_tokens':14}
                return json.dumps({'action': 'document', 'path': '', 'query': '', 'start_line': 1,
                                   'max_lines': 16, 'reply': '', 'document': operation}), {'input_tokens':11,'output_tokens':3,'total_tokens':14}
        provider = Provider(self.project)
        runtime = ProjectConversation({'catalogue_test': provider})
        runtime.document_host = self.host
        turn = runtime.create(self.core, 'owner', self.session, provider='catalogue_test', mode='chat',
                              content='Create a brief and convert the resulting Word document to Markdown.', request_id='dependency')
        dispatcher = ChatDispatcher(self.root / 'core.sqlite3', runtime)
        self.dispatchers.append(dispatcher)
        dispatcher.start('owner', turn)
        return dispatcher, turn, provider

    def settled(self, dispatcher, turn, state):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            with closing(Core(self.root / 'core.sqlite3')) as core:
                value = core.model_turn('owner', turn)
            if value['state'] == state and turn not in dispatcher.jobs:
                return value
            time.sleep(.02)
        self.fail('Chat did not settle in expected state: ' + state)

    def documents_settled(self):
        deadline = time.monotonic() + 20
        while self.host.jobs.diagnostics()['outstanding']:
            if time.monotonic() > deadline:
                self.fail('Document workers did not drain')
            time.sleep(.02)

    def requests(self):
        return [json.loads(m['content']) for m in self.core.messages('owner', self.session)
                if m['role'] == 'tool' and m['content'].startswith('{')
                and json.loads(m['content']).get('kind') == 'coding.document_requested']

    def test_dependent_conversion_waits_for_source_without_extra_model_calls(self):
        dispatcher, turn, provider = self.start()
        self.assertTrue(self.wait_requested.wait(5))
        self.assertEqual(2, len(provider.calls))
        self.assertFalse(self.agent.converted.is_set())
        self.agent.release.set()
        self.settled(dispatcher, turn, 'completed')
        self.documents_settled()
        self.assertEqual(['create', 'convert'], self.agent.calls)
        self.assertEqual(3, len(provider.calls))
        rows = self.requests()
        self.assertEqual(['create', 'convert'], [r['operation'] for r in rows])
        self.assertTrue(all(r['turn_id'] == turn for r in rows))
        self.assertTrue(all(self.host.documents.status(self.core, 'owner', self.session, r['job_id'])['state'] == 'completed' for r in rows))

    def test_chat_stop_cancels_only_this_turn_and_prevents_dependent_submission(self):
        dispatcher, turn, provider = self.start()
        self.assertTrue(self.wait_requested.wait(5))
        self.core.append_message('owner',self.session,'tool','Legacy plain text tool output','legacy')
        response = dispatcher.stop('owner', turn)
        self.assertEqual('interrupted', response['state'])
        self.assertEqual(1, response['document_cancellation']['cancelled'])
        stopped=self.settled(dispatcher, turn, 'interrupted')
        self.assertEqual({'input_tokens':22,'output_tokens':6,'total_tokens':28},stopped['usage'])
        self.assertEqual(2, len(provider.calls))
        self.assertEqual(1, len(self.requests()))
        self.assertFalse(self.agent.converted.is_set())
        self.agent.release.set()
        self.documents_settled()
        record = self.host.documents.status(self.core, 'owner', self.session, self.requests()[0]['job_id'])
        self.assertEqual(('cancelled', False), (record['state'], record['has_artifacts']))

    def test_stopping_waiter_does_not_cancel_an_older_source_job(self):
        prior = self.host.documents.submit(self.core, 'owner', self.session, 'a' * 32,
            DocumentJobRequest('create', spec={'schema_version': 1, 'title': 'Earlier independent document', 'blocks': []}))['job_id']
        self.assertTrue(self.agent.entered.wait(5))
        dispatcher, turn, _ = self.start(source=prior)
        self.assertTrue(self.wait_requested.wait(5))
        response = dispatcher.stop('owner', turn)
        self.assertEqual(0, response['document_cancellation']['cancelled'])
        self.settled(dispatcher, turn, 'interrupted')
        self.assertEqual('running', self.host.documents.status(self.core, 'owner', self.session, prior)['state'])
        self.agent.release.set()
        self.documents_settled()
        self.assertEqual('completed', self.host.documents.status(self.core, 'owner', self.session, prior)['state'])
        self.assertFalse(self.agent.converted.is_set())

    def test_failed_source_never_starts_a_conversion(self):
        self.agent.fail = True
        dispatcher, turn, provider = self.start()
        self.assertTrue(self.wait_requested.wait(5))
        self.agent.release.set()
        self.settled(dispatcher, turn, 'completed')
        result = provider.calls[-1]['investigation']['tool_results'][-1]['result']
        self.assertEqual('document_source_terminal', result['error_code'])
        self.assertEqual('failed', result['source_state'])
        self.assertEqual(['create'], self.agent.calls)

    def test_foreign_actor_cannot_cancel_an_owned_turn(self):
        dispatcher, turn, _ = self.start()
        self.assertTrue(self.wait_requested.wait(5))
        with self.assertRaises(Denied):
            dispatcher.stop('other', turn)
        self.assertEqual('running', self.host.documents.status(self.core, 'owner', self.session, self.requests()[0]['job_id'])['state'])
        dispatcher.stop('owner', turn)

    def test_dependency_deadline_returns_pending_without_new_work_or_model_calls(self):
        job=self.host.documents.submit(self.core,'owner',self.session,'c'*32,
            DocumentJobRequest('create',spec={'schema_version':1,'title':'Synthetic pending source','blocks':[]}))['job_id']
        turn=self.runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Synthetic wait deadline.',request_id='deadline')
        self.core.db.execute("UPDATE model_turns SET state='generating' WHERE id=?",(turn,))
        data=self.core.model_turn('owner',turn)
        result=self.host.wait_source(self.core,'owner',data,job,seconds=0)
        self.assertIn(result['state'],{'queued','running'})
        self.assertEqual(1,len(self.requests()));self.assertEqual([],self.provider.calls)
        phases=[json.loads(m['content'])['phase'] for m in self.core.messages('owner',self.session)
                if m['role']=='tool' and m['content'].startswith('{') and json.loads(m['content']).get('kind')=='coding.document_dependency']
        self.assertEqual(['waiting','deadline'],phases)
        with self.assertRaises(ValueError):self.host.wait_source(self.core,'owner',data,job,seconds=301)
        before=self.core.messages('owner',self.session)
        with self.assertRaises(Conflict):
            with self.core.transaction():self.host.wait_source(self.core,'owner',data,job,seconds=0)
        self.assertEqual(before,self.core.messages('owner',self.session))

    def test_stop_and_admission_are_serialized_without_orphaning_a_late_job(self):
        from unittest.mock import patch
        entered,release=threading.Event(),threading.Event()
        original=self.host.documents.submit
        def gated(*args,**kwargs):
            entered.set()
            if not release.wait(5):raise RuntimeError('Synthetic admission deadline')
            return original(*args,**kwargs)
        with patch.object(self.host.documents,'submit',side_effect=gated),ThreadPoolExecutor(max_workers=1) as pool:
            dispatcher,turn,_=self.start()
            self.assertTrue(entered.wait(5))
            future=pool.submit(dispatcher.stop,'owner',turn)
            try:
                time.sleep(.03);self.assertFalse(future.done())
            finally:release.set()
            result=future.result(timeout=5)
        self.assertEqual('interrupted',result['state'])
        self.assertEqual(1,result['document_cancellation']['cancelled'])
        self.settled(dispatcher,turn,'interrupted')
        self.assertFalse(self.agent.converted.is_set())

    def test_two_chat_chains_share_workers_and_stop_is_isolated(self):
        test=self;second=self.core.create_conversation('owner',self.project)
        waiting={name:threading.Event() for name in ('first','second')}
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                payload=json.loads(context);self.calls.append(payload)
                results=payload['investigation']['tool_results'];name=payload['request']
                if not results:
                    operation={'operation':'create','spec':{'schema_version':1,'title':'Synthetic '+name,'blocks':[]}}
                elif len(results)==1:
                    waiting[name].set();operation={'operation':'convert','source_job_id':results[-1]['result']['job_id'],'target':'md'}
                elif len(results)==2:
                    operation={'operation':'artifacts','job_id':results[-1]['result']['job_id']}
                else:
                    test.assertIn('content.md',[row['name'] for row in results[-1]['result']['files']])
                    return json.dumps({'reply':'The verified output list is ready.'}),{}
                return json.dumps({'action':'document','path':'','query':'','start_line':1,'max_lines':16,'reply':'','document':operation}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider});runtime.document_host=self.host
        turns=[]
        for chat,name in [(self.session,'first'),(second,'second')]:
            turns.append(runtime.create(self.core,'owner',chat,provider='catalogue_test',mode='chat',content=name,request_id=name))
        dispatcher=ChatDispatcher(self.root/'core.sqlite3',runtime,workers=2)
        self.dispatchers.append(dispatcher)
        for turn in turns:dispatcher.start('owner',turn)
        self.assertTrue(waiting['first'].wait(5));self.assertTrue(waiting['second'].wait(5))
        dispatcher.stop('owner',turns[0]);self.agent.release.set()
        self.settled(dispatcher,turns[0],'interrupted');self.settled(dispatcher,turns[1],'completed')
        self.documents_settled()
        self.assertEqual(2,len([call for call in provider.calls if call['request']=='first']))
        self.assertEqual(4,len([call for call in provider.calls if call['request']=='second']))

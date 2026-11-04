"""Host-owned parallel chats, bounded queues, Stop and uncertain restart safety."""
from contextlib import closing
import json
import threading
import time
import unittest
import test_project_chat as fixture
from jarvis_core import Core,Denied
from skyra_coding_service.project_chat import ProjectConversation
from skyra_coding_service.chat_dispatch import ChatDispatcher,ChatCapacityError


class DispatchTests(unittest.TestCase):
    def setUp(self):
        fixture.ChatTests.setUp(self);self.dispatchers=[];self.releases=[];self.started={};self.calls=[];test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                request=json.loads(context)['request'];test.calls.append(request);test.started[request].set()
                if not test.release[request].wait(10):raise RuntimeError('Synthetic provider deadline')
                return json.dumps({'reply':'Completed '+request}),{}
        self.provider=Provider(self.project);self.runtime=ProjectConversation({'catalogue_test':self.provider});self.release={}
    def tearDown(self):
        for event in self.releases:event.set()
        for dispatcher in self.dispatchers:
            dispatcher.close();dispatcher.executor.shutdown(wait=True,cancel_futures=True)
        fixture.ChatTests.tearDown(self)
    def turn(self,name):
        session=self.core.create_conversation('owner',self.project);self.started[name]=threading.Event();self.release[name]=threading.Event();self.releases.append(self.release[name])
        turn=self.runtime.create(self.core,'owner',session,provider='catalogue_test',mode='chat',content=name,request_id=name)
        return session,turn
    def dispatcher(self,**options):
        value=ChatDispatcher(self.root/'core.sqlite3',self.runtime,**options);self.dispatchers.append(value);return value
    def wait_state(self,turn,state):
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            with closing(Core(self.root/'core.sqlite3')) as core:result=core.model_turn('owner',turn)
            if result['state']==state:return result
            time.sleep(.02)
        self.fail('Expected terminal state '+state)
    def test_two_chats_run_independently_and_stop_discards_only_one_late_reply(self):
        first,a=self.turn('first');second,b=self.turn('second');dispatcher=self.dispatcher()
        dispatcher.start('owner',a);dispatcher.start('owner',b)
        self.assertTrue(self.started['first'].wait(5));self.assertTrue(self.started['second'].wait(5))
        self.assertEqual('interrupted',dispatcher.stop('owner',a)['state'])
        self.release['first'].set();self.release['second'].set();self.wait_state(b,'completed')
        dispatcher.executor.shutdown(wait=True)
        with closing(Core(self.root/'core.sqlite3')) as core:
            self.assertEqual('interrupted',core.model_turn('owner',a)['state'])
            self.assertFalse(any(m['role']=='assistant' for m in core.messages('owner',first)))
            self.assertTrue(any(m['content']=='Completed second' for m in core.messages('owner',second)))

    def test_parallel_corrections_keep_observed_failure_usage_in_the_right_chat(self):
        barrier=threading.Barrier(2);rounds={};lock=threading.Lock()
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                request=json.loads(context)['request']
                with lock:
                    rounds[request]=rounds.get(request,0)+1;index=rounds[request]
                if index==1:
                    count=111 if request=='usage-first' else 222
                    return '{',{'input_tokens':count,'output_tokens':1,'total_tokens':count+1}
                barrier.wait(timeout=5)
                raise TimeoutError('PRIVATE_SYNTHETIC_PROVIDER_ERROR')
        self.runtime=ProjectConversation({'catalogue_test':Provider(self.project)})
        _,first=self.turn('usage-first');_,second=self.turn('usage-second');dispatcher=self.dispatcher()
        dispatcher.start('owner',first);dispatcher.start('owner',second)
        # The shared runtime publishes failure before the local usage repair.
        # Assert the final persisted result after both invocations have drained,
        # rather than racing the documented non-atomic finalization window.
        dispatcher.executor.shutdown(wait=True)
        a=self.wait_state(first,'failed');b=self.wait_state(second,'failed')
        self.assertEqual(112,a['usage']['total_tokens']);self.assertEqual(223,b['usage']['total_tokens'])
        self.assertEqual('provider_timeout',a['error']);self.assertEqual('provider_timeout',b['error'])
        self.assertEqual({'usage-first':2,'usage-second':2},rounds)
    def test_duplicate_start_never_dispatches_twice(self):
        _,turn=self.turn('only');dispatcher=self.dispatcher()
        dispatcher.start('owner',turn);self.assertTrue(self.started['only'].wait(5))
        for _ in range(4):dispatcher.start('owner',turn)
        self.release['only'].set();self.wait_state(turn,'completed');self.assertEqual(['only'],self.calls)
    def test_capacity_and_queued_stop_preserve_unstarted_requests(self):
        _,a=self.turn('first');_,b=self.turn('queued');_,c=self.turn('later');dispatcher=self.dispatcher(workers=1,capacity=2,per_actor=2)
        dispatcher.start('owner',a);self.assertTrue(self.started['first'].wait(5));dispatcher.start('owner',b)
        with self.assertRaises(ChatCapacityError):dispatcher.start('owner',c)
        self.assertEqual('planned',dispatcher.status('owner',c)['state'])
        dispatcher.stop('owner',b)
        for _ in range(5):
            with self.assertRaises(ChatCapacityError):dispatcher.start('owner',c)
        self.assertEqual(2,len(dispatcher.jobs));self.release['first'].set()
        deadline=time.monotonic()+5
        while dispatcher.jobs and time.monotonic()<deadline:time.sleep(.02)
        dispatcher.start('owner',c)
        self.assertTrue(self.started['later'].wait(5));self.release['later'].set();self.wait_state(c,'completed')
        self.assertNotIn('queued',self.calls)
    def test_unknown_generating_turn_is_not_replayed_after_restart(self):
        _,turn=self.turn('uncertain')
        with self.core.transaction():self.core.db.execute("UPDATE model_turns SET state='generating' WHERE id=?",(turn,))
        dispatcher=self.dispatcher();result=dispatcher.start('owner',turn)
        self.assertEqual('unobserved',result['scheduling']);self.assertEqual([],self.calls)
        saved=self.core.model_turn('owner',turn)
        history=dispatcher.responses('owner',saved['conversation'],[saved['user_message']])
        self.assertEqual('unobserved',history['items'][0]['scheduling']);self.assertEqual([],self.calls)
        self.assertEqual('interrupted',dispatcher.stop('owner',turn)['state'])
    def test_foreign_actor_cannot_observe_start_or_stop(self):
        _,turn=self.turn('owned');dispatcher=self.dispatcher()
        for operation in (dispatcher.start,dispatcher.status,dispatcher.stop):
            with self.assertRaises(Denied):operation('other',turn)
        self.assertEqual({},dispatcher.jobs);self.assertEqual([],self.calls)
    def test_shutdown_cancels_queued_work_without_claiming_remote_cancel(self):
        _,a=self.turn('running');_,b=self.turn('queued');dispatcher=self.dispatcher(workers=1,capacity=2,per_actor=2)
        dispatcher.start('owner',a);self.assertTrue(self.started['running'].wait(5));dispatcher.start('owner',b);dispatcher.close()
        self.assertEqual('interrupted',dispatcher.status('owner',b)['state']);self.assertNotIn('queued',self.calls)
        self.release['running'].set();self.wait_state(a,'completed')

    def test_http_start_returns_before_provider_finishes_and_stop_is_scoped(self):
        import hashlib
        from fastapi.testclient import TestClient
        from jarvis_core.api import create_app,Credential
        from skyra_coding_service.chat_dispatch import install_chat_dispatch
        _,turn=self.turn('http');token='dispatch-token'.ljust(40,'_')
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),'owner','controller',frozenset())
        app=create_app(self.root/'core.sqlite3',[credential],conversation_runtime=self.runtime)
        dispatcher=install_chat_dispatch(app,self.root/'core.sqlite3',self.runtime);self.dispatchers.append(dispatcher)
        url='/v1/model-turns/'+turn;headers={'Authorization':'Bearer '+token}
        with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
            self.assertEqual(401,client.post(url+'/start',json={}).status_code)
            response=client.post(url+'/start',headers=headers,json={})
            self.assertEqual(200,response.status_code,response.text);self.assertIn(response.json()['state'],{'planned','generating'})
            self.assertTrue(self.started['http'].wait(5));self.assertFalse(self.release['http'].is_set())
            status=client.get(url+'/dispatch',headers=headers)
            self.assertEqual(200,status.status_code);self.assertNotIn('context',status.json())
            stopped=client.post(url+'/stop',headers=headers,json={});self.assertEqual('interrupted',stopped.json()['state'])
            data=self.core.model_turn('owner',turn);history='/v1/conversations/'+data['conversation']+'/response-status'
            self.assertEqual(401,client.post(history,json={'message_ids':[data['user_message']]}).status_code)
            response=client.post(history,headers=headers,json={'message_ids':[data['user_message']]})
            self.assertEqual(200,response.status_code,response.text);self.assertEqual('interrupted',response.json()['items'][0]['state'])
            self.release['http'].set()

    def test_two_projects_keep_execution_and_stop_scopes_distinct(self):
        from types import SimpleNamespace
        from skyra_coding_service.workspaces import preview,register
        folder=self.root/'second-project';folder.mkdir();(folder/'README.md').write_text('Synthetic second project',encoding='utf-8')
        caller=SimpleNamespace(actor='owner',role='controller');review=preview(self.core,caller,str(folder),'Second')
        second_project=register(self.core,caller,str(folder),'Second',review['sha256'],'open-second',True)['project_id']
        _,first=self.turn('first-project')
        self.runtime.providers['catalogue_second']=type(self.provider)(second_project)
        second_chat=self.core.create_conversation('owner',second_project)
        self.started['second-project']=threading.Event();self.release['second-project']=threading.Event();self.releases.append(self.release['second-project'])
        second=self.runtime.create(self.core,'owner',second_chat,provider='catalogue_second',mode='chat',content='second-project',request_id='second-project')
        dispatcher=self.dispatcher();self.assertEqual(self.project,dispatcher.start('owner',first)['project'])
        self.assertEqual(second_project,dispatcher.start('owner',second)['project'])
        self.assertTrue(self.started['first-project'].wait(5));self.assertTrue(self.started['second-project'].wait(5))
        dispatcher.stop('owner',first);self.release['first-project'].set();self.release['second-project'].set()
        self.assertEqual(second_project,self.wait_state(second,'completed')['project'])

    def test_revoked_scope_fails_without_a_provider_call_or_false_stop(self):
        _,turn=self.turn('revoked');self.provider.project='different-project'
        dispatcher=self.dispatcher();dispatcher.start('owner',turn)
        result=self.wait_state(turn,'failed')
        self.assertEqual('dispatch_failed',result['error']);self.assertEqual([],self.calls)
        self.assertEqual('dispatch_failed',dispatcher.status('owner',turn)['failure'])

    def test_failure_projection_never_exposes_raw_provider_error(self):
        _,turn=self.turn('private-error');dispatcher=self.dispatcher()
        with self.core.transaction():self.core.db.execute("UPDATE model_turns SET state='failed',error=? WHERE id=?",('PRIVATE provider body',turn))
        result=dispatcher.status('owner',turn)
        self.assertEqual('generation_failed',result['failure'])
        self.assertNotIn('PRIVATE',json.dumps(result))

    def test_response_history_is_owned_bounded_and_never_mutates_messages(self):
        chat,turn=self.turn('saved-failure');dispatcher=self.dispatcher();message=self.core.model_turn('owner',turn)['user_message']
        with self.core.transaction():self.core.db.execute("UPDATE model_turns SET state='failed',error='provider_http_429' WHERE id=?",(turn,))
        before=[dict(row) for row in self.core.db.execute('SELECT * FROM messages')]
        result=dispatcher.responses('owner',chat,[message]);self.assertEqual(self.project,result['project']);self.assertEqual('provider_http_429',result['items'][0]['failure'])
        self.assertEqual(before,[dict(row) for row in self.core.db.execute('SELECT * FROM messages')]);self.assertEqual([],self.calls)
        with self.assertRaises(Denied):dispatcher.responses('other',chat,[message])
        other,_=self.turn('other-chat')
        with self.assertRaises(Denied):dispatcher.responses('owner',other,[message])
        for ids in ([],[message,message],[True],list(range(1,62))):
            with self.assertRaises(ValueError):dispatcher.responses('owner',chat,ids)


if __name__=='__main__':unittest.main()

"""Goal budgets and controls exercise real canonical chat turns, without network calls."""
from types import SimpleNamespace
from contextlib import closing
import hashlib
import threading
import unittest
import test_goal_plan as fixture
from jarvis_core import Core,Conflict,Denied
from skyra_coding_service.goal_runs import GoalRuns,round_records


class ManualDispatch:
    def __init__(self,core,runtime):
        self.core=core;self.runtime=runtime;self.jobs=set()
        self.database=core.db.execute('PRAGMA database_list').fetchone()['file']
    def status(self,actor,turn):
        with closing(Core(self.database)) as core:data=core.model_turn(actor,turn)
        return {'scheduling':self._scheduling(turn,data['state'])}
    def _scheduling(self,turn,state):return 'queued' if turn in self.jobs else 'unobserved' if state=='generating' else 'not_started'
    def start(self,actor,turn):self.jobs.add(turn)
    def stop(self,actor,turn):
        with closing(Core(self.database)) as core:self.runtime.interrupt(core,actor,turn)
    def finish(self,turn):
        result=self.runtime.generate(self.core,'owner',turn);self.jobs.discard(turn);return result


class GoalRunTests(unittest.TestCase):
    tearDown=fixture.GoalPlanChatTests.tearDown
    turn=fixture.GoalPlanChatTests.turn
    setup_steps=fixture.GoalPlanChatTests.setup_steps
    result_records=fixture.GoalPlanChatTests.result_records
    saved_plan=fixture.GoalPlanChatTests.saved_plan
    def setUp(self):
        fixture.GoalPlanChatTests.setUp(self)
        self.caller=SimpleNamespace(actor='owner',role='controller',token_sha256='a'*64)
        self.goal,_=self.saved_plan()
        self.provider.calls.clear()
        self.dispatch=ManualDispatch(self.core,self.runtime)
        self.manager=GoalRuns(self.root/'core.sqlite3',self.runtime,self.dispatch)

    def start(self):
        self.manager.runtime=self.runtime;self.dispatch.runtime=self.runtime
        review=self.manager.review(self.core,self.caller,self.session,self.goal,'catalogue_test')
        return self.manager.confirm(self.core,self.caller,self.session,self.goal,'catalogue_test',review['sha256'],'b'*32,True)

    def test_auto_goal_defaults_to_approved_route_and_resumes_completion_on_backup(self):
        from skyra_coding_service.provider_routing import ProjectAutoProvider,ProviderCandidate

        project=self.core.conversation_project('owner',self.session)
        primary_calls=[]
        def quota(system,context,schema):
            primary_calls.append(context)
            failure=RuntimeError('quota')
            failure.status_code=429
            raise failure
        def binding(provider,identity,complete):
            return SimpleNamespace(provider=provider,model='synthetic',binding_id=identity,
                binding_sha256=identity,timeout=30,max_output_tokens=4096,
                check_scope=lambda actor,project:None,complete=complete)
        self.setup_steps([fixture.fixture.action('answer',reply='Inspected.')])
        self.manager.runtime=self.dispatch.runtime=self.runtime
        alias='catalogue_auto_'+'a'*64
        self.runtime.providers[alias]=ProjectAutoProvider('owner',project,[
            ProviderCandidate(binding('primary','first',quota),'account-a'),
            ProviderCandidate(binding('backup','second',self.provider.complete),'account-b'),
        ])
        review=self.manager.review(self.core,self.caller,self.session,self.goal,None)
        self.assertEqual(review['plan']['provider'],alias)
        started=self.manager.confirm(self.core,self.caller,self.session,self.goal,None,review['sha256'],'b'*32,True)
        replay=self.manager.confirm(self.core,self.caller,self.session,self.goal,None,review['sha256'],'b'*32,True)
        self.assertEqual(started['turn_id'],replay['turn_id'])
        self.assertEqual(self.dispatch.finish(started['turn_id'])['state'],'completed')
        self.assertEqual(len(primary_calls),1)
        self.assertEqual(len(self.provider.calls),1)
        self.assertEqual(self.core.db.execute('SELECT count(*) FROM tasks').fetchone()[0],0)

    def test_three_rounds_are_bounded_and_acceptance_never_becomes_verified(self):
        self.setup_steps([fixture.fixture.action('list'),fixture.fixture.action('read',path='package.json'),fixture.fixture.action('read',path='app.ts'),fixture.fixture.action('answer',reply='Inspected.')]*3)
        self.runtime.providers['catalogue_test']=self.provider
        state=self.start()
        for index in range(3):
            self.assertEqual('running',state['state'])
            turn=state['turn_id'];self.assertEqual('completed',self.dispatch.finish(turn)['state'])
            self.manager.completed('owner',turn)
            state=self.manager.status(self.core,'owner',self.session,state['run_id'])
        self.assertEqual('budget_limited',state['state']);self.assertEqual(3,state['rounds_reserved'])
        self.assertEqual(12,state['model_calls_reserved']);self.assertEqual('unverified',state['acceptance_state'])
        self.assertFalse(state['source_writes']);self.assertEqual(12,len(self.provider.calls))
        self.manager.completed('owner',turn);self.assertEqual(12,len(self.provider.calls))
        for context in self.provider.calls:
            self.assertEqual('Build a synthetic feature and verify its behaviour.',context['goal_run']['original_request'])
            self.assertLessEqual(len(__import__('json').dumps(context,separators=(',',':')).encode()),24000)
        self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM tasks').fetchone()[0])

    def test_pause_resume_consumes_new_round_and_stop_cannot_restart(self):
        self.setup_steps([fixture.fixture.action('answer',reply='Read-only findings.')])
        state=self.start();run=state['run_id'];first=state['turn_id']
        paused=self.manager.control(self.core,self.caller,self.session,run,'pause','c'*32)
        self.assertEqual('paused',paused['state']);self.assertEqual('interrupted',self.core.model_turn('owner',first)['state'])
        resumed=self.manager.control(self.core,self.caller,self.session,run,'resume','d'*32)
        self.assertEqual(2,resumed['rounds_reserved']);self.assertNotEqual(first,resumed['turn_id'])
        stopped=self.manager.control(self.core,self.caller,self.session,run,'stop','e'*32)
        self.assertEqual('stopped',stopped['state'])
        replay=self.manager.control(self.core,self.caller,self.session,run,'resume','d'*32)
        self.assertEqual('stopped',replay['state']);self.assertEqual(2,replay['rounds_reserved'])
        with self.assertRaises(Conflict):self.manager.control(self.core,self.caller,self.session,run,'resume','f'*32)
        self.assertEqual([],self.provider.calls)

    def test_changed_provider_and_other_chat_are_rejected(self):
        state=self.start()
        other=self.core.create_conversation('owner',self.project)
        with self.assertRaises(Denied):self.manager.status(self.core,'owner',other,state['run_id'])
        self.provider.model='changed'
        self.assertEqual('approved_context_changed',self.manager.status(self.core,'owner',self.session,state['run_id'])['reason'])
        with self.assertRaises(Conflict):self.dispatch.finish(state['turn_id'])
        self.assertEqual([],self.provider.calls)

    def test_withdrawal_prevents_late_confirmation_and_idempotent_control_does_not_repeat(self):
        review=self.manager.review(self.core,self.caller,self.session,self.goal,'catalogue_test')
        self.assertEqual('withdrawn',self.manager.withdraw(self.core,self.caller,self.session,self.goal,'b'*32)['state'])
        with self.assertRaises(Conflict):self.manager.confirm(self.core,self.caller,self.session,self.goal,'catalogue_test',review['sha256'],'b'*32,True)
        state=self.manager.confirm(self.core,self.caller,self.session,self.goal,'catalogue_test',review['sha256'],'a'*32,True)
        self.assertEqual('accepted',self.manager.request(self.core,self.caller,self.session,self.goal,'a'*32)['state'])
        first=self.manager.control(self.core,self.caller,self.session,state['run_id'],'pause','c'*32)
        self.assertEqual(first,self.manager.control(self.core,self.caller,self.session,state['run_id'],'pause','c'*32))
        with self.assertRaises(Conflict):self.manager.control(self.core,self.caller,self.session,state['run_id'],'resume','c'*32)

    def test_deadline_blocks_dispatch_without_claiming_acceptance(self):
        state=self.start();run=state['run_id']
        self.core.clock=lambda:state['deadline']+1
        current=self.manager.status(self.core,'owner',self.session,run)
        self.assertEqual('budget_limited',current['state']);self.assertEqual('deadline',current['reason'])
        self.assertEqual('unverified',current['acceptance_state'])
        # The same persisted deadline is checked before every actual model call.
        self.assertEqual('failed',self.dispatch.finish(state['turn_id'])['state'])
        self.assertEqual([],self.provider.calls)
        stopped=self.manager.control(self.core,self.caller,self.session,run,'stop','c'*32)
        self.assertEqual('stopped',stopped['state'])

    def test_answer_only_stops_and_adds_honest_goal_notice(self):
        self.setup_steps([fixture.fixture.action('answer',reply='Done.')])
        state=self.start();turn=state['turn_id']
        result=self.dispatch.finish(turn)
        self.assertIn('acceptance criteria remain unverified',result['response']['reply'])
        self.manager.completed('owner',turn)
        self.assertEqual('findings_ready',self.manager.status(self.core,'owner',self.session,state['run_id'])['state'])
        self.assertEqual(1,len(self.provider.calls))

    def test_real_dispatcher_continues_after_chat_turn_without_browser_polling(self):
        from skyra_coding_service.chat_dispatch import ChatDispatcher
        self.setup_steps([fixture.fixture.action('read',path='package.json'),fixture.fixture.action('answer',reply='Observed evidence.')]*3)
        dispatcher=ChatDispatcher(self.root/'core.sqlite3',self.runtime)
        manager=GoalRuns(self.root/'core.sqlite3',self.runtime,dispatcher);done=threading.Event()
        def completed(actor,turn):
            try:
                manager.completed(actor,turn)
                from contextlib import closing
                from jarvis_core import Core
                with closing(Core(self.root/'core.sqlite3')) as core:
                    data=core.model_turn(actor,turn);run=data['context']['goal_run']['run_id']
                    if manager.status(core,actor,self.session,run)['state']=='budget_limited':done.set()
            except Exception:done.set();raise
        dispatcher.on_terminal=completed
        try:
            review=manager.review(self.core,self.caller,self.session,self.goal,'catalogue_test')
            state=manager.confirm(self.core,self.caller,self.session,self.goal,'catalogue_test',review['sha256'],'b'*32,True)
            self.assertTrue(done.wait(20),'Background goal did not reach its bounded terminal state')
            final=manager.status(self.core,'owner',self.session,state['run_id'])
            self.assertEqual('budget_limited',final['state']);self.assertEqual(6,final['model_calls_reserved'])
        finally:dispatcher.close();dispatcher.executor.shutdown(wait=True,cancel_futures=True)

    def test_change_proposal_stops_for_review_and_never_writes_source(self):
        original=b'export const count = 1;\n';(self.folder/'feature.ts').write_bytes(original)
        change={**fixture.fixture.action('change',path='feature.ts'),
                'change':{'expected_sha256':hashlib.sha256(original).hexdigest(),'before':'count = 1','after':'count = 2'}}
        self.setup_steps([fixture.fixture.action('read',path='feature.ts'),change,fixture.fixture.action('answer',reply='Proposed.')])
        state=self.start();turn=state['turn_id'];self.dispatch.finish(turn);self.manager.completed('owner',turn)
        final=self.manager.status(self.core,'owner',self.session,state['run_id'])
        self.assertEqual('waiting_change_review',final['state']);self.assertEqual(1,len(final['proposal_ids']))
        self.assertEqual(original,(self.folder/'feature.ts').read_bytes());self.assertEqual(3,len(self.provider.calls))
        with self.assertRaises(Conflict):self.manager.control(self.core,self.caller,self.session,state['run_id'],'resume','c'*32)

    def test_stop_is_available_after_provider_revocation(self):
        state=self.start();self.provider.project='other'
        stopped=self.manager.control(self.core,self.caller,self.session,state['run_id'],'stop','c'*32)
        self.assertEqual('stopped',stopped['state']);self.assertEqual([],self.provider.calls)

    def test_changed_system_instructions_block_continuation_but_not_stop(self):
        from unittest.mock import patch
        state=self.start()
        with patch.object(self.runtime,'_system',self.runtime.system+'\nChanged synthetic instructions.'):
            self.assertEqual('approved_context_changed',self.manager.status(self.core,'owner',self.session,state['run_id'])['reason'])
            self.assertEqual('stopped',self.manager.control(self.core,self.caller,self.session,state['run_id'],'stop','c'*32)['state'])
        self.assertEqual([],self.provider.calls)

    def test_pause_during_call_discards_late_action_and_prevents_next_round(self):
        def pause(context):
            self.manager.control(self.core,self.caller,self.session,context['goal_run']['run_id'],'pause','c'*32)
            return fixture.fixture.action('read',path='package.json')
        self.setup_steps([pause]);state=self.start();turn=state['turn_id']
        self.assertEqual('interrupted',self.dispatch.finish(turn)['state']);self.manager.completed('owner',turn)
        self.assertEqual('paused',self.manager.status(self.core,'owner',self.session,state['run_id'])['state'])
        self.assertEqual(1,len(self.provider.calls));self.assertEqual(1,len(round_records(self.core,self.session,state['run_id'])))

    def test_callback_failure_is_observable_without_raw_exception_or_terminal_rewrite(self):
        from skyra_coding_service.chat_dispatch import ChatDispatcher
        self.setup_steps([fixture.fixture.action('answer',reply='Observed.')])
        dispatcher=ChatDispatcher(self.root/'core.sqlite3',self.runtime);done=threading.Event()
        def unavailable(actor,turn):done.set();raise RuntimeError('PRIVATE_CALLBACK_DIAGNOSTIC')
        dispatcher.on_terminal=unavailable
        try:
            with self.assertLogs('skyra_coding_service.chat_dispatch',level='WARNING') as logs:
                turn=self.turn('callback-failure');dispatcher.start('owner',turn)
                self.assertTrue(done.wait(10));dispatcher.executor.shutdown(wait=True)
            self.assertNotIn('PRIVATE_CALLBACK_DIAGNOSTIC',' '.join(logs.output))
            self.assertEqual('completed',self.core.model_turn('owner',turn)['state'])
            self.assertEqual(1,len(self.provider.calls))
        finally:dispatcher.close();dispatcher.executor.shutdown(wait=True,cancel_futures=True)

    def test_generation_without_observed_job_cannot_be_resumed(self):
        state=self.start();run=state['run_id'];turn=state['turn_id']
        self.dispatch.jobs.clear()
        self.core.db.execute("UPDATE model_turns SET state='generating' WHERE id=?",(turn,));self.core.db.commit()
        self.assertEqual('blocked',self.manager.status(self.core,'owner',self.session,run)['state'])
        with self.assertRaises(Conflict):self.manager.control(self.core,self.caller,self.session,run,'resume','c'*32)
        self.assertEqual(1,len(round_records(self.core,self.session,run)))

    def test_explicit_model_call_consent_and_stale_review(self):
        review=self.manager.review(self.core,self.caller,self.session,self.goal,'catalogue_test')
        with self.assertRaises(Denied):self.manager.confirm(self.core,self.caller,self.session,self.goal,'catalogue_test',review['sha256'],'b'*32,False)
        with self.assertRaises(Conflict):self.manager.confirm(self.core,self.caller,self.session,self.goal,'catalogue_test','0'*64,'b'*32,True)
        self.assertEqual([],self.dispatch.jobs and list(self.dispatch.jobs) or [])


if __name__=='__main__':unittest.main()

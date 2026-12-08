"""Recovery uses canonical approved work, with no browser polling or new grant."""
import threading
import time
import unittest
from unittest.mock import patch
import test_goal_runs as fixture
from test_investigation import action
from skyra_coding_service.canonical import encode
from skyra_coding_service.goal_supervisor import GoalSupervisor,install_goal_supervisor


class SupervisorTests(unittest.TestCase):
    setUp=fixture.GoalRunTests.setUp
    tearDown=fixture.GoalRunTests.tearDown
    turn=fixture.GoalRunTests.turn
    setup_steps=fixture.GoalRunTests.setup_steps
    result_records=fixture.GoalRunTests.result_records
    saved_plan=fixture.GoalRunTests.saved_plan
    start=fixture.GoalRunTests.start

    def test_lost_completion_callback_recovers_only_remaining_approved_rounds(self):
        self.setup_steps([action('list'),action('read',path='package.json'),action('read',path='app.ts'),action('answer',reply='Inspected.')]*3)
        state=self.start();supervisor=GoalSupervisor(self.manager,['owner'])
        for index in range(3):
            self.dispatch.finish(state['turn_id'])
            supervisor.tick();supervisor.tick()
            state=self.manager.status(self.core,'owner',self.session,state['run_id'])
        self.assertEqual('budget_limited',state['state']);self.assertEqual(3,state['rounds_reserved'])
        self.assertEqual(12,len(self.provider.calls));self.assertEqual(2,supervisor.diagnostics()['recovered'])
        self.assertEqual('unverified',state['acceptance_state']);self.assertFalse(state['source_writes'])
        self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM tasks').fetchone()[0])

    def test_restart_queues_same_planned_turn_without_reserving_a_new_round(self):
        self.setup_steps([action('answer',reply='Findings.')]);state=self.start();self.dispatch.jobs.clear()
        supervisor=GoalSupervisor(self.manager,['owner']);supervisor.tick()
        current=self.manager.status(self.core,'owner',self.session,state['run_id'])
        self.assertEqual(state['turn_id'],current['turn_id']);self.assertEqual(1,current['rounds_reserved'])
        self.assertIn(state['turn_id'],self.dispatch.jobs);self.assertEqual([],self.provider.calls)

    def test_generating_with_unobserved_dispatch_is_not_replayed(self):
        self.setup_steps([action('answer',reply='Findings.')]);state=self.start();self.dispatch.jobs.clear()
        # Simulate a host crash after the canonical generation claim.
        self.core.db.execute("UPDATE model_turns SET state='generating' WHERE id=?",(state['turn_id'],))
        supervisor=GoalSupervisor(self.manager,['owner'])
        for _ in range(3):supervisor.tick()
        current=self.manager.status(self.core,'owner',self.session,state['run_id'])
        self.assertEqual('dispatch_unobserved',current['reason']);self.assertEqual([],self.provider.calls)
        self.assertEqual(set(),self.dispatch.jobs);self.assertEqual(1,current['rounds_reserved'])

    def test_pause_stop_deadline_and_changed_provider_never_recover(self):
        self.setup_steps([action('answer',reply='Findings.')]);state=self.start();run=state['run_id']
        supervisor=GoalSupervisor(self.manager,['owner'])
        self.manager.control(self.core,self.caller,self.session,run,'pause','c'*32);self.dispatch.jobs.clear()
        supervisor.tick();self.assertEqual(set(),self.dispatch.jobs)
        self.manager.control(self.core,self.caller,self.session,run,'stop','d'*32)
        supervisor.tick();self.assertEqual([],self.provider.calls)
        self.assertEqual('stopped',self.manager.status(self.core,'owner',self.session,run)['state'])

    def test_changed_configuration_and_foreign_owner_do_not_dispatch(self):
        self.setup_steps([action('answer',reply='Findings.')]);state=self.start();self.dispatch.jobs.clear()
        GoalSupervisor(self.manager,['other']).tick();self.assertEqual(set(),self.dispatch.jobs)
        self.provider.project='other';GoalSupervisor(self.manager,['owner']).tick()
        self.assertEqual(set(),self.dispatch.jobs);self.assertEqual([],self.provider.calls)

    def test_expired_goals_are_excluded_before_attempting_recovery(self):
        from jarvis_core import Core
        self.setup_steps([action('answer',reply='Findings.')]);state=self.start();self.dispatch.jobs.clear()
        supervisor=GoalSupervisor(self.manager,['owner'])
        with patch('skyra_coding_service.goal_supervisor.Core',side_effect=lambda path:Core(path,clock=lambda:state['deadline']+1)):
            supervisor.tick()
        self.assertEqual(0,supervisor.diagnostics()['examined']);self.assertEqual(set(),self.dispatch.jobs)

    def test_real_background_dispatcher_finishes_bounded_investigation_without_ui_or_callback(self):
        from skyra_coding_service.chat_dispatch import ChatDispatcher
        self.setup_steps([action('list'),action('read',path='package.json'),action('read',path='app.ts'),action('answer',reply='Inspected.')]*3)
        dispatcher=ChatDispatcher(self.root/'core.sqlite3',self.runtime)
        self.dispatch=dispatcher;self.manager.dispatcher=dispatcher
        supervisor=GoalSupervisor(self.manager,['owner'],interval=.1)
        try:
            state=self.start();supervisor.start();deadline=time.monotonic()+20
            while time.monotonic()<deadline:
                status=self.manager.status(self.core,'owner',self.session,state['run_id'])
                if status['state']=='budget_limited':break
                time.sleep(.05)
            self.assertEqual('budget_limited',status['state']);self.assertEqual(12,len(self.provider.calls))
            self.assertEqual(3,status['rounds_reserved']);self.assertEqual('unverified',status['acceptance_state'])
            self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM tasks').fetchone()[0])
        finally:
            supervisor.close();dispatcher.close();dispatcher.executor.shutdown(wait=True,cancel_futures=True)

    def test_bounded_cursor_rotates_past_bad_records_without_exposing_errors(self):
        for index in range(2):
            self.core.append_message('owner',self.session,'tool',encode({'kind':'coding.goal_started','run_id':str(index)*32,'deadline':self.core.clock()+600}),'poison:'+str(index))
        self.setup_steps([action('answer',reply='Findings.')]);state=self.start();self.dispatch.jobs.clear()
        supervisor=GoalSupervisor(self.manager,['owner'],batch=2)
        with self.assertLogs('skyra_coding_service.goal_supervisor',level='WARNING') as logs:supervisor.tick()
        self.assertEqual(2,supervisor.diagnostics()['examined']);self.assertEqual(set(),self.dispatch.jobs)
        self.assertNotIn('poison',str(logs.output));supervisor.tick();self.assertIn(state['turn_id'],self.dispatch.jobs)

    def test_closed_supervisor_and_late_dispatch_guard_cannot_enqueue(self):
        self.setup_steps([action('answer',reply='Findings.')]);state=self.start();self.dispatch.jobs.clear()
        supervisor=GoalSupervisor(self.manager,['owner']);supervisor.close();supervisor.tick()
        self.manager.advance('owner',self.session,state['run_id'],dispatch_allowed=lambda:False)
        self.assertEqual(set(),self.dispatch.jobs);self.assertTrue(supervisor.diagnostics()['closed'])

    def test_shutdown_during_context_capture_retains_planned_work_without_dispatch(self):
        self.setup_steps([action('list'),action('read',path='package.json'),action('read',path='app.ts'),action('answer',reply='Inspected.')])
        state=self.start();self.dispatch.finish(state['turn_id'])
        supervisor=GoalSupervisor(self.manager,['owner']);create=self.runtime.create
        def shutdown(*args,**kwargs):
            result=create(*args,**kwargs);supervisor.close();return result
        with patch.object(self.runtime,'create',side_effect=shutdown):supervisor.tick()
        current=self.manager.status(self.core,'owner',self.session,state['run_id'])
        self.assertEqual('ready_to_continue',current['state']);self.assertEqual(set(),self.dispatch.jobs)
        self.assertEqual('planned',self.core.model_turn('owner',current['turn_id'])['state'])
        self.assertEqual(4,len(self.provider.calls))

    def test_lifespan_starts_only_host_controllers_and_stops_before_dispatcher(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from types import SimpleNamespace
        app=FastAPI();credentials=[SimpleNamespace(actor='owner',role='coding_agent')]
        self.assertIsNone(install_goal_supervisor(app,self.manager,credentials))
        credentials.append(SimpleNamespace(actor='owner',role='controller'))
        supervisor=install_goal_supervisor(app,self.manager,credentials)
        entered=threading.Event()
        with patch.object(supervisor,'tick',side_effect=entered.set):
            with TestClient(app):self.assertTrue(entered.wait(2))
        self.assertTrue(supervisor.stop.is_set());self.assertFalse(supervisor.thread.is_alive())

    def test_goal_discovery_uses_partial_index_instead_of_full_chat_history(self):
        from skyra_coding_service.goal_supervisor import _CANDIDATES_SQL
        supervisor=GoalSupervisor(self.manager,['owner'])
        query='EXPLAIN QUERY PLAN '+_CANDIDATES_SQL
        plan=self.core.db.execute(query,(0,'["owner"]',self.core.clock(),16)).fetchall()
        detail=' '.join(str(row['detail']) for row in plan)
        self.assertTrue('INTEGER PRIMARY KEY' in detail or 'skyra_goal_supervision_candidates' in detail)
        self.assertFalse(supervisor.stop.is_set())

    def test_unexpected_adapter_failure_is_safe_and_does_not_kill_recovery(self):
        self.setup_steps([action('answer',reply='Findings.')]);state=self.start();self.dispatch.jobs.clear()
        supervisor=GoalSupervisor(self.manager,['owner'])
        with patch.object(self.manager,'advance',side_effect=RuntimeError('PRIVATE_ADAPTER_DETAIL')),self.assertLogs('skyra_coding_service.goal_supervisor',level='WARNING') as logs:supervisor.tick()
        self.assertNotIn('PRIVATE_ADAPTER_DETAIL',str(logs.output));self.assertEqual(1,supervisor.diagnostics()['unavailable'])
        supervisor.tick();supervisor.tick()
        self.assertIn(state['turn_id'],self.dispatch.jobs);self.assertEqual([],self.provider.calls)

if __name__=='__main__':unittest.main()

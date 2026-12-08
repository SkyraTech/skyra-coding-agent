"""Proposed plans share canonical chat history without granting execution authority."""
import json
import unittest
import test_investigation as fixture
from skyra_coding_service.goal_plan import validate,propose,proposed_reply
from skyra_coding_service.investigation import decision,repairable_format


def plan():return {'objective':'Add a synthetic feature','steps':['Inspect existing conventions','Implement and verify the change'],
    'acceptance':['Required independent checks pass'],'assumptions':[],'questions':['Which environments are required?']}


def action(value=None):return {**fixture.action('plan'),'plan':plan() if value is None else value}


class GoalPlanTests(unittest.TestCase):
    def test_encoded_plan_budget_and_final_notice_preserve_response_limits(self):
        with self.assertRaises(ValueError):validate({**plan(),'steps':['\U0001f30d'*499+str(n) for n in range(8)]})
        reply=proposed_reply('x'*16000)
        self.assertEqual(16000,len(reply));self.assertIn('acceptance criteria remain unverified',reply)

    def test_rejects_authority_status_identity_duplicates_and_invalid_limits(self):
        for change in [{'actor':'other'},{'state':'completed'},{'goal_id':'forged'},{'acceptance':[]},
                       {'steps':['Read',' read ']},{'questions':['x']*6},{'objective':' '},
                       {'steps':['x'*501]},{'assumptions':'none'}]:
            with self.subTest(change=list(change)):
                with self.assertRaises(ValueError):validate({**plan(),**change})
        self.assertFalse(repairable_format(json.dumps(action({**plan(),'actor':'other'}))))

    def test_host_links_original_message_and_only_proposes_unverified_work(self):
        p=propose({'id':'a'*32,'user_message':12},2,plan())
        self.assertEqual('a'*32,p['goal_id']);self.assertEqual(12,p['user_message_id'])
        self.assertFalse(p['starts_work']);self.assertEqual('unverified',p['acceptance_state'])
        self.assertEqual(['1','2'],[s['id'] for s in p['steps']])
        self.assertTrue(all(c['state']=='unverified' for c in p['acceptance']))

    def test_plan_is_only_valid_in_exact_plan_envelope(self):
        self.assertEqual('plan',decision(json.dumps(action()))['action'])
        for value in [{**action(),'path':'outside'}, {**fixture.action('read'),'plan':plan()},
                      {**action(),'document':{'operation':'create'}}]:
            with self.assertRaises(ValueError):decision(json.dumps(value))


class GoalPlanChatTests(unittest.TestCase):
    setUp=fixture.InvestigationTests.setUp
    tearDown=fixture.InvestigationTests.tearDown
    turn=fixture.InvestigationTests.turn
    setup_steps=fixture.InvestigationTests.setup_steps
    result_records=fixture.InvestigationTests.result_records

    def saved_plan(self,content='Build a synthetic feature and verify its behaviour.'):
        self.setup_steps([action(),fixture.action('answer',reply='A proposal, not implementation.')])
        turn=self.turn('initial-goal',content=content)
        self.runtime.generate(self.core,'owner',turn)
        return turn,next(row for row in self.result_records() if row['action']=='plan')['result']

    def test_discovery_is_bounded_and_reports_older_goals_outside_coverage(self):
        self.saved_plan()
        for index in range(121):self.core.append_message('owner',self.session,'tool','{"kind":"unrelated"}','noise-'+str(index))
        from skyra_coding_service.goal_plan import catalogue
        result=catalogue(self.core,'owner',self.session)
        self.assertEqual([],result['plans']);self.assertEqual(120,result['tool_records_examined'])
        self.assertTrue(result['discovery_limited'])

    def test_malformed_historical_tool_records_do_not_break_goal_discovery(self):
        original,_=self.saved_plan()
        for index,value in enumerate([None,[],{'kind':'coding.investigation_result','action':'plan','result':None},
                {'kind':'coding.investigation_result','action':'plan','result':{'goal_id':original}}]):
            self.core.append_message('owner',self.session,'tool',json.dumps(value),'malformed-plan-'+str(index))
        self.core.append_message('owner',self.session,'tool','['*1200+']'*1200,'deep-plan-record')
        self.core.append_message('owner',self.session,'tool','{"kind":"other","kind":"other"}','duplicate-plan-record')
        from skyra_coding_service.goal_plan import catalogue
        result=catalogue(self.core,'owner',self.session)
        self.assertEqual([original],[row['goal_id'] for row in result['plans']])

    def test_original_request_excerpt_is_explicitly_bounded_not_full_coverage(self):
        original,_=self.saved_plan(content='Synthetic requirements '*250)
        def answer(context):
            goal=context['agent_goal'];self.assertTrue(goal['original_request_truncated'])
            self.assertLessEqual(len(goal['original_request_excerpt']),1000)
            self.assertLessEqual(len(json.dumps(context,separators=(',',':')).encode()),24000)
            return fixture.action('answer',reply='Only the bounded original request excerpt was included.')
        self.setup_steps([fixture.action('goal',query=original),answer])
        result=self.runtime.generate(self.core,'owner',self.turn('long-source-goal',content='Review the earlier goal.'))
        self.assertEqual('completed',result['state']);self.assertEqual(2,len(self.provider.calls))

    def test_explicit_recall_and_revision_keep_original_proposal_and_provenance(self):
        original,first=self.saved_plan()
        revised={**plan(),'questions':[],'steps':['Inspect conventions','Implement the agreed behaviour','Verify independent acceptance']}
        def revised_plan(context):
            goal=context['agent_goal'];self.assertEqual(original,goal['goal_id'])
            self.assertIn('synthetic feature',goal['original_request_excerpt'])
            self.assertEqual('unverified',goal['acceptance_state'])
            return action(revised)
        self.setup_steps([fixture.action('goal',query=original),revised_plan,fixture.action('answer',reply='Proposed revision recorded.')])
        turn=self.turn('followup-goal',content='Continue the plan, using the agreed behaviour.')
        result=self.runtime.generate(self.core,'owner',turn)
        self.assertEqual('completed',result['state']);self.assertEqual(3,len(self.provider.calls))
        proposals=[row['result'] for row in self.result_records() if row['action']=='plan']
        self.assertEqual(first,proposals[0]);self.assertEqual(turn,proposals[-1]['goal_id'])
        self.assertEqual(original,proposals[-1]['continued_from']['goal_id'])
        self.assertEqual('unverified',proposals[-1]['acceptance_state'])
        from skyra_coding_service.goal_plan import catalogue
        self.assertEqual([turn,original],[p['goal_id'] for p in catalogue(self.core,'owner',self.session)['plans']])

    def test_recall_after_runtime_restart_and_omitted_history_preserves_plan(self):
        original,_=self.saved_plan()
        for index in range(40):self.core.append_message('owner',self.session,'user','Synthetic history '*200,'history-'+str(index))
        def answer(context):
            self.assertGreater(context['omitted_messages'],0)
            self.assertEqual(original,context['agent_goal']['goal_id'])
            self.assertEqual(plan()['acceptance'][0],context['agent_goal']['acceptance'][0]['description'])
            return fixture.action('answer',reply='The saved proposal is available.')
        self.setup_steps([fixture.action('goal',query=original),answer])
        turn=self.turn('restart-followup',content='Review the earlier proposal.')
        from jarvis_core import Core
        self.core.close();self.core=Core(self.root/'core.sqlite3')
        self.assertEqual('completed',self.runtime.generate(self.core,'owner',turn)['state'])
        self.assertEqual(2,len(self.provider.calls))

    def test_other_chat_cannot_recall_a_known_goal_id(self):
        original,_=self.saved_plan();self.session=self.core.create_conversation('owner',self.project)
        def answer(context):
            self.assertNotIn('agent_goal',context)
            self.assertIn('outside this chat scope',context['investigation']['tool_results'][-1]['result']['error'])
            return fixture.action('answer',reply='That proposal is not available in this chat.')
        self.setup_steps([fixture.action('goal',query=original),answer])
        result=self.runtime.generate(self.core,'owner',self.turn('other-chat',content='Review a proposal.'))
        self.assertEqual('completed',result['state'])
        from skyra_coding_service.goal_plan import catalogue
        from jarvis_core import Denied
        with self.assertRaises(Denied):catalogue(self.core,'foreign',self.session)

    def test_changed_saved_plan_is_rejected_after_followup_admission(self):
        original,_=self.saved_plan()
        def answer(context):
            self.assertNotIn('agent_goal',context)
            self.assertIn('changed',context['investigation']['tool_results'][-1]['result']['error'])
            return fixture.action('answer',reply='The earlier proposal changed and cannot be relied on.')
        self.setup_steps([fixture.action('goal',query=original),answer])
        turn=self.turn('changed-plan',content='Review the earlier proposal.')
        source=self.core.model_turn('owner',turn)['context']['project_context']['goal_plans']['plans'][0]
        self.core.db.execute('UPDATE messages SET content=? WHERE id=?',('{"PRIVATE":"changed"}',source['message_id']))
        result=self.runtime.generate(self.core,'owner',turn)
        self.assertEqual('completed',result['state']);self.assertNotIn('PRIVATE',json.dumps(self.provider.calls))

    def test_original_request_change_cannot_silently_redefine_the_recalled_goal(self):
        original,proposal=self.saved_plan()
        def answer(context):
            self.assertNotIn('agent_goal',context)
            self.assertIn('changed',context['investigation']['tool_results'][-1]['result']['error'])
            return fixture.action('answer',reply='The original request changed.')
        self.setup_steps([fixture.action('goal',query=original),answer])
        turn=self.turn('changed-original',content='Review the earlier proposal.')
        self.core.db.execute('UPDATE messages SET content=? WHERE id=?',('PRIVATE_NEW_REQUIREMENTS',proposal['user_message_id']))
        self.assertEqual('completed',self.runtime.generate(self.core,'owner',turn)['state'])
        self.assertNotIn('PRIVATE_NEW_REQUIREMENTS',json.dumps(self.provider.calls))

    def test_incomplete_turn_plan_is_not_listed_as_a_recall_source(self):
        def crash(context):raise TimeoutError('Synthetic timeout')
        self.setup_steps([action(),crash]);self.runtime.generate(self.core,'owner',self.turn('failed-plan'))
        from skyra_coding_service.goal_plan import catalogue
        self.assertEqual([],catalogue(self.core,'owner',self.session)['plans'])

    def test_second_plan_does_not_reset_budget_or_replace_the_original(self):
        revised={**plan(),'objective':'A different proposed objective'}
        self.setup_steps([action(),action(revised)])
        result=self.runtime.generate(self.core,'owner',self.turn())
        self.assertIn('already proposed',result['response']['reply'])
        self.assertEqual(2,len(self.provider.calls));self.assertEqual(1,len(self.result_records()))
        self.assertEqual(plan()['objective'],self.result_records()[0]['result']['objective'])

    def test_stop_during_planning_discards_the_unaccepted_plan(self):
        def stop(context):
            self.runtime.interrupt(self.core,'owner',self.active)
            return action()
        self.setup_steps([stop]);self.active=self.turn()
        result=self.runtime.generate(self.core,'owner',self.active)
        self.assertEqual('interrupted',result['state']);self.assertEqual([],self.result_records())
        self.assertEqual(1,len(self.provider.calls))

    def test_plan_survives_following_tools_and_is_not_execution(self):
        def answer(context):
            goal=context['agent_goal'];self.assertEqual('proposed',goal['state'])
            self.assertEqual(plan()['acceptance'][0],goal['acceptance'][0]['description'])
            self.assertEqual('unverified',goal['acceptance'][0]['state'])
            self.assertNotIn('steps',context['investigation']['tool_results'][0]['result'])
            self.assertLessEqual(len(json.dumps(context,separators=(',',':')).encode()),24000)
            return fixture.action('answer',reply='Here is the proposed approach.')
        self.setup_steps([action(),fixture.action('read',path='package.json'),answer])
        turn=self.turn();before=(self.folder/'package.json').read_bytes()
        result=self.runtime.generate(self.core,'owner',turn)
        self.assertEqual('completed',result['state']);self.assertIn('Plan status: proposed',result['response']['reply'])
        records=self.result_records();saved=next(row for row in records if row['action']=='plan')
        self.assertEqual(turn,saved['result']['goal_id']);self.assertEqual(1,sum(row['action']=='plan' for row in records))
        self.assertEqual(before,(self.folder/'package.json').read_bytes());self.assertEqual(3,len(self.provider.calls))
        self.assertEqual(result,self.runtime.generate(self.core,'owner',turn));self.assertEqual(3,len(self.provider.calls))

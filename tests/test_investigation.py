"""Actual multi-round source investigation with scripted model decisions, no API calls."""
import json
import unittest
import test_project_chat as fixture
from skyra_coding_service.project_chat import ProjectConversation

def action(name,path='',query='',start_line=1,max_lines=16,reply=''):
    return dict(action=name,path=path,query=query,start_line=start_line,max_lines=max_lines,reply=reply)

class Scripted(fixture.Provider):
    def __init__(self,project,steps):super().__init__(project);self.steps=iter(steps)
    def complete(self,system,context,schema):
        context=json.loads(context);self.calls.append(context);step=next(self.steps)
        if callable(step):step=step(context)
        return step if isinstance(step,str) else json.dumps(step),{'input_tokens':100,'output_tokens':30,'total_tokens':130}

class InvestigationTests(unittest.TestCase):
    def test_bounded_format_correction_does_not_execute_rejected_read_or_lose_usage(self):
        def repaired(context):
            correction=context['investigation']['tool_results'][-1]
            self.assertEqual('protocol',correction['action'])
            self.assertEqual('invalid_decision',correction['result']['error_code'])
            return action('read',path='package.json')
        self.setup_steps([action('read',path='package.json',max_lines=50),repaired,
                          action('answer',reply='The manifest was read after correcting the request.')])
        result=self.runtime.generate(self.core,'owner',self.turn())
        self.assertEqual('completed',result['state']);self.assertEqual(3,len(self.provider.calls))
        self.assertEqual(1,len(self.result_records()))
        self.assertEqual(390,result['usage']['total_tokens'])

    def test_concatenated_decisions_are_not_partially_executed_or_sent_back_as_context(self):
        raw=json.dumps(action('read',path='PRIVATE_REJECTED_SOURCE'))+json.dumps(action('list'))
        def answer(context):
            self.assertNotIn('PRIVATE_REJECTED_SOURCE',json.dumps(context))
            return action('answer',reply='No rejected tool request was executed.')
        self.setup_steps([raw,answer]);result=self.runtime.generate(self.core,'owner',self.turn())
        self.assertEqual('completed',result['state']);self.assertEqual([],self.result_records())
        self.assertEqual(2,len(self.provider.calls))
        self.assertNotIn('PRIVATE_REJECTED_SOURCE',json.dumps(self.core.messages('owner',self.session)))

    def test_second_malformed_reply_stops_without_spending_all_four_calls(self):
        self.setup_steps(['{"reply":"PRIVATE_RAW_RESPONSE"', '{"reply":"PRIVATE_SECOND_RESPONSE"'])
        result=self.runtime.generate(self.core,'owner',self.turn())
        self.assertEqual(2,len(self.provider.calls));self.assertEqual([],self.result_records())
        self.assertIn('not verified',result['response']['reply'])
        self.assertEqual(260,result['usage']['total_tokens'])
        history=json.dumps(self.core.messages('owner',self.session))
        self.assertNotIn('PRIVATE_RAW_RESPONSE',history);self.assertNotIn('PRIVATE_SECOND_RESPONSE',history)
        self.assertIn('correction_exhausted',history)

    def test_malformed_final_round_cannot_create_a_fifth_provider_call(self):
        self.setup_steps([action('list'),action('read',path='package.json'),action('read',path='app.ts'),'{'])
        result=self.runtime.generate(self.core,'owner',self.turn())
        self.assertEqual(4,len(self.provider.calls));self.assertEqual(3,len(self.result_records()))
        self.assertIn('not verified',result['response']['reply'])
        self.assertIn('call_limit',json.dumps(self.core.messages('owner',self.session)))

    def test_unsupported_authority_or_oversized_response_does_not_trigger_correction(self):
        from skyra_coding_service.investigation import repairable_format
        for value in [json.dumps({'action':'shell'}),json.dumps(dict(action('read'),actor='foreign')), 'x'*24001,
                      json.dumps(dict(action('document'),document={'operation':'shell'}))]:
            self.assertFalse(repairable_format(value))
        for value in ['{"reply":""}',json.dumps(action('read',max_lines=50)), '{"reply":"x","reply":"y"}']:
            self.assertTrue(repairable_format(value))

    def test_stop_after_rejected_output_prevents_the_correction_call(self):
        def stop(context):self.runtime.interrupt(self.core,'owner',self.active);return '{'
        self.setup_steps([stop]);self.active=self.turn()
        result=self.runtime.generate(self.core,'owner',self.active)
        self.assertEqual('interrupted',result['state']);self.assertEqual(1,len(self.provider.calls))
        self.assertEqual([],self.result_records())

    def test_correction_uses_last_available_round_without_expanding_context_budget(self):
        for index in range(20):self.core.append_message('owner',self.session,'user','Synthetic history '*250,str(index))
        def answer(context):
            self.assertLessEqual(len(json.dumps(context,separators=(',',':')).encode()),24000)
            self.assertEqual(0,context['investigation']['remaining_calls'])
            return action('answer',reply='Earlier file evidence is retained; the response format was corrected.')
        self.setup_steps([action('list'),action('read',path='package.json'),'{',answer])
        result=self.runtime.generate(self.core,'owner',self.turn())
        self.assertEqual('completed',result['state']);self.assertEqual(4,len(self.provider.calls))
        self.assertEqual(2,len(self.result_records()))

    def test_network_failure_after_correction_is_not_retried(self):
        def unavailable(context):raise TimeoutError('PRIVATE_TRANSPORT_ERROR')
        self.setup_steps(['{',unavailable]);result=self.runtime.generate(self.core,'owner',self.turn())
        self.assertEqual('failed',result['state']);self.assertEqual('provider_timeout',result['error'])
        self.assertEqual(2,len(self.provider.calls));self.assertEqual(130,result['usage']['total_tokens'])
        self.assertNotIn('PRIVATE_TRANSPORT_ERROR',json.dumps(result))

    def test_known_failure_usage_is_not_reused_for_a_different_failed_turn(self):
        def unavailable(context):raise TimeoutError('Synthetic unavailable provider')
        self.setup_steps(['{',unavailable]);first=self.runtime.generate(self.core,'owner',self.turn())
        self.assertEqual(130,first['usage']['total_tokens'])
        self.setup_steps([unavailable]);second=self.runtime.generate(self.core,'owner',self.turn('next'))
        self.assertEqual('failed',second['state']);self.assertIsNone(second['usage'])

    def test_advertised_read_bounds_match_enforced_protocol(self):
        from skyra_coding_service.investigation import DECISION_SCHEMA, decision
        properties=DECISION_SCHEMA['properties']
        self.assertEqual({'type':'integer','minimum':1,'maximum':16},properties['max_lines'])
        for count in (1,16):
            self.assertEqual(count,decision(json.dumps(action('read',path='README.md',max_lines=count)))['max_lines'])
        for count in (0,17,50):
            with self.assertRaises(ValueError):
                decision(json.dumps(action('read',path='README.md',max_lines=count)))

    setUp=fixture.ChatTests.setUp
    tearDown=fixture.ChatTests.tearDown
    turn=fixture.ChatTests.turn
    def setup_steps(self,steps):
        self.provider=Scripted(self.project,steps)
        self.runtime=ProjectConversation({'catalogue_test':self.provider})
    def result_records(self):
        return [json.loads(m['content']) for m in self.core.messages('owner',self.session) if m['role']=='tool' and json.loads(m['content']).get('kind')=='coding.investigation_result']
    def test_follows_search_and_two_source_references_then_answers_from_real_evidence(self):
        (self.folder/'domain').mkdir()
        (self.folder/'domain/renew.ts').write_text('// renewal uses duration from domain/rules.ts\n')
        (self.folder/'domain/rules.ts').write_text('export const retentionDays = 14;\n')
        def final(context):
            results=context['investigation']['tool_results']
            self.assertIn('domain/rules.ts',results[-2]['result']['content'])
            self.assertIn('14',results[-1]['result']['content'])
            return action('answer',reply='Retention is 14 days (domain/rules.ts:1), referenced by domain/renew.ts:1.')
        self.setup_steps([action('search',query='renewal'),action('read',path='domain/renew.ts'),action('read',path='domain/rules.ts'),final])
        turn=self.turn(content='Explain renewal retention')
        result=self.runtime.generate(self.core,'owner',turn)
        self.assertEqual('completed',result['state']);self.assertIn('14 days',result['response']['reply'])
        self.assertEqual(4,len(self.provider.calls));self.assertEqual(3,len(self.result_records()))
        self.assertEqual(520,result['usage']['total_tokens'])
        self.runtime.generate(self.core,'owner',turn);self.assertEqual(4,len(self.provider.calls))
        self.assertTrue(all(len(json.dumps(c,separators=(',',':')).encode())<=24000 for c in self.provider.calls))
    def test_denied_path_returns_safe_result_and_does_not_read_outside(self):
        def final(context):
            self.assertIn('error',context['investigation']['tool_results'][-1]['result'])
            return action('answer',reply='The requested path is unavailable within this project.')
        self.setup_steps([action('read',path='../outside.txt'),final]);turn=self.turn()
        self.assertEqual('completed',self.runtime.generate(self.core,'owner',turn)['state'])
        self.assertEqual(2,len(self.provider.calls))
    def test_secret_values_not_in_tool_results_or_subsequent_model_context(self):
        (self.folder/'sample.txt').write_text('password = "NEVER_DISCLOSE"\npublic information\n')
        self.setup_steps([action('read',path='sample.txt'),action('answer',reply='Sensitive lines were withheld.')])
        self.runtime.generate(self.core,'owner',self.turn())
        self.assertNotIn('NEVER_DISCLOSE',json.dumps(self.provider.calls))
        self.assertNotIn('NEVER_DISCLOSE',json.dumps(self.result_records()))
    def test_repeated_tool_request_stops_without_consuming_remaining_calls(self):
        self.setup_steps([action('list'),action('list')]);result=self.runtime.generate(self.core,'owner',self.turn())
        self.assertEqual(2,len(self.provider.calls));self.assertIn('without progress',result['response']['reply'])
    def test_irrelevant_decision_fields_cannot_bypass_no_progress_guard(self):
        self.setup_steps([action('list'),action('list',query='ignored variation')])
        result=self.runtime.generate(self.core,'owner',self.turn())
        self.assertEqual(2,len(self.provider.calls));self.assertEqual(1,len(self.result_records()))
        self.assertIn('without progress',result['response']['reply'])
    def test_call_limit_never_dispatches_fifth_call_or_claims_verified_conclusion(self):
        self.setup_steps([action('read',path='package.json',start_line=n) for n in range(1,5)])
        result=self.runtime.generate(self.core,'owner',self.turn())
        self.assertEqual(4,len(self.provider.calls));self.assertIn('not yet verified',result['response']['reply'])
        self.assertEqual(3,len(self.result_records()))
    def test_interruption_discards_late_decision_and_never_runs_tool(self):
        def interrupted(context):
            self.runtime.interrupt(self.core,'owner',self.active)
            return action('read',path='package.json')
        self.setup_steps([interrupted]);self.active=self.turn()
        result=self.runtime.generate(self.core,'owner',self.active)
        self.assertEqual('interrupted',result['state']);self.assertEqual([],self.result_records())
        self.runtime.generate(self.core,'owner',self.active);self.assertEqual(1,len(self.provider.calls))
    def test_malformed_action_fails_closed_without_execution(self):
        self.setup_steps([{'action':'shell','command':'anything'}]);result=self.runtime.generate(self.core,'owner',self.turn())
        self.assertEqual('failed',result['state']);self.assertEqual([],self.result_records())
    def test_network_failure_is_not_retried_and_preserves_completed_tool_history(self):
        def unavailable(context):raise TimeoutError('PRIVATE provider diagnostics')
        self.setup_steps([action('read',path='package.json'),unavailable]);turn=self.turn()
        result=self.runtime.generate(self.core,'owner',turn)
        self.assertEqual('failed',result['state']);self.assertEqual('provider_timeout',result['error'])
        self.assertEqual(1,len(self.result_records()));self.assertNotIn('PRIVATE',json.dumps(result))
        self.runtime.generate(self.core,'owner',turn);self.assertEqual(2,len(self.provider.calls))
    def test_local_git_history_is_model_selectable_without_mutations(self):
        import shutil
        if not shutil.which('git'):self.skipTest('Git unavailable')
        from test_project_inspection import history_fixture
        sha=history_fixture(self.folder)
        self.setup_steps([action('history',query='INT041'),action('answer',reply='Historical evidence found.')])
        self.runtime.generate(self.core,'owner',self.turn())
        self.assertEqual(sha,self.result_records()[0]['result']['commits'][0]['commit'])
    def test_followup_keeps_original_user_objective(self):
        self.setup_steps([action('answer',reply='Initial findings are incomplete.')]);self.runtime.generate(self.core,'owner',self.turn(content='Explain renewal retention for the billing job'))
        self.setup_steps([action('answer',reply='Continuing the renewal investigation.')]);self.runtime.generate(self.core,'owner',self.turn('next',content='Please try again'))
        self.assertTrue(any('billing job' in row['content'] for row in self.provider.calls[0]['history']))
    def test_changed_file_evidence_is_removed_before_next_model_round(self):
        target=self.folder/'facts.txt';target.write_text('original fact')
        def change(context):
            self.assertIn('original fact',context['investigation']['tool_results'][0]['result']['content'])
            target.write_text('updated fact');return action('list')
        def final(context):
            self.assertIn('changed',context['investigation']['tool_results'][0]['result']['error'])
            self.assertNotIn('original fact',json.dumps(context['investigation']['tool_results']))
            return action('answer',reply='The earlier file changed; its prior content cannot support a current conclusion.')
        self.setup_steps([action('read',path='facts.txt'),change,final]);self.runtime.generate(self.core,'owner',self.turn())
        self.assertEqual(3,len(self.provider.calls))
    def test_frozen_protocol_change_blocks_dispatch(self):
        self.setup_steps([action('answer',reply='Unused')]);turn=self.turn()
        context=self.core.model_turn('owner',turn)['context'];context['investigation_config']['maximum_calls']=100
        self.core.db.execute('UPDATE model_turns SET context=? WHERE id=?',(json.dumps(context),turn))
        result=self.runtime.generate(self.core,'owner',turn)
        self.assertEqual('failed',result['state']);self.assertEqual([],self.provider.calls)
    def test_change_during_final_generation_does_not_publish_stale_answer(self):
        target=self.folder/'facts.txt';target.write_text('old fact')
        def stale(context):target.write_text('new fact');return action('answer',reply='The old fact is current.')
        self.setup_steps([action('read',path='facts.txt'),stale])
        result=self.runtime.generate(self.core,'owner',self.turn())
        self.assertNotEqual('The old fact is current.',result['response']['reply'])
        self.assertIn('Files changed',result['response']['reply'])
    def test_revocation_between_rounds_prevents_further_tools_and_calls(self):
        def revoke(context):self.provider.project='foreign';return action('read',path='package.json')
        self.setup_steps([revoke]);result=self.runtime.generate(self.core,'owner',self.turn())
        self.assertEqual('failed',result['state']);self.assertEqual([],self.result_records())
        self.assertEqual(1,len(self.provider.calls))

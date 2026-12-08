"""Read-only chat change proposals preserve source bytes and require observed evidence."""
import hashlib
import json
import unittest
from unittest.mock import patch
import test_investigation as fixture
from skyra_file_skills import LocalFiles,FileReadError
from skyra_coding_service.code_proposal import prepare,validate
from skyra_coding_service.investigation import decision,repairable_format


class CodeProposalTests(unittest.TestCase):
    setUp=fixture.InvestigationTests.setUp
    tearDown=fixture.InvestigationTests.tearDown
    turn=fixture.InvestigationTests.turn
    setup_steps=fixture.InvestigationTests.setup_steps
    result_records=fixture.InvestigationTests.result_records

    def source(self,data=b'export const count = 1;\n',name='feature.ts'):
        (self.folder/name).write_bytes(data);source=LocalFiles(self.folder)
        observed=source.read_text(name,start_line=1,max_lines=16)
        return source,{'expected_sha256':observed['sha256'],'before':'count = 1','after':'count = 2'},[
            {'action':'read','path':name,'result':observed}]

    def test_exact_proposal_preserves_source_and_predicts_result_hash(self):
        source,value,rows=self.source()
        result=prepare(source,{'id':'a'*32},'feature.ts',value,rows)
        self.assertFalse(result['applied']);self.assertFalse(result['tests_run'])
        self.assertEqual(hashlib.sha256(b'export const count = 2;\n').hexdigest(),result['proposed_sha256'])
        self.assertEqual(b'export const count = 1;\n',(self.folder/'feature.ts').read_bytes())
        self.assertEqual(result,prepare(source,{'id':'a'*32},'feature.ts',value,rows))

    def test_crlf_and_bom_are_preserved_in_proposed_hash(self):
        original=b'\xef\xbb\xbfexport const count = 1;\r\nexport const ready = true;\r\n'
        source,value,rows=self.source(original)
        value.update(before='export const count = 1;\nexport const ready',after='export const count = 2;\nexport const ready')
        result=prepare(source,{'id':'a'*32},'feature.ts',value,rows)
        self.assertEqual('CRLF',result['line_ending'])
        self.assertEqual(hashlib.sha256(original.replace(b'count = 1',b'count = 2')).hexdigest(),result['proposed_sha256'])
        self.assertEqual(original,(self.folder/'feature.ts').read_bytes())

    def test_unread_or_unobserved_text_is_rejected_before_reading_more_source(self):
        source,value,rows=self.source()
        for evidence in [[],[{**rows[0],'path':'another.ts'}],[{**rows[0],'result':{**rows[0]['result'],'content':'A different observed range'}}]]:
            with patch.object(source,'read_bytes') as read:
                with self.assertRaises(FileReadError):prepare(source,{'id':'a'*32},'feature.ts',value,evidence)
                read.assert_not_called()

    def test_changed_and_ambiguous_sources_do_not_produce_a_proposal(self):
        source,value,rows=self.source();(self.folder/'feature.ts').write_text('export const count = 3;')
        with self.assertRaises(FileReadError):prepare(source,{'id':'a'*32},'feature.ts',value,rows)
        source,value,rows=self.source(b'count = 1; count = 1;\n')
        with self.assertRaises(FileReadError):prepare(source,{'id':'a'*32},'feature.ts',value,rows)

    def test_protected_traversal_and_unsupported_sources_stay_denied(self):
        source,value,rows=self.source()
        for name in ['../feature.ts','/feature.ts','config/api_keys.json','feature.docx']:
            with self.assertRaises(FileReadError):prepare(source,{'id':'a'*32},name,value,[{**rows[0],'path':name}])
        for data in ['count = 1;\n'.encode('utf-16'),b'count = 1;\r\nnext\n']:
            source,value,rows=self.source(data)
            with self.assertRaises(FileReadError):prepare(source,{'id':'a'*32},'feature.ts',value,rows)

    def test_model_cannot_supply_authority_sensitive_text_or_invalid_hashes(self):
        _,value,_=self.source()
        for change in [{'applied':True},{'actor':'other'},{'before':''},{'after':value['before']},
                       {'expected_sha256':'bad'},{'after':'password = private'},{'after':'x\0y'},{'after':'x'*4001}]:
            with self.assertRaises(ValueError):validate({**value,**change})
        raw={**fixture.action('change',path='feature.ts'),'change':{**value,'actor':'other'}}
        self.assertFalse(repairable_format(json.dumps(raw)))
        with self.assertRaises(ValueError):decision(json.dumps(raw))

    def test_normal_chat_reads_proposes_and_records_untested_change_without_writing(self):
        original=b'export const count = 1;\n';self.source(original)
        def propose(context):
            read=context['investigation']['tool_results'][-1]['result']
            return {**fixture.action('change',path='feature.ts'),'change':{'expected_sha256':read['sha256'],'before':'count = 1','after':'count = 2'}}
        self.setup_steps([fixture.action('read',path='feature.ts'),propose,fixture.action('answer',reply='Here is the proposed replacement.')])
        result=self.runtime.generate(self.core,'owner',self.turn('propose-change',content='Propose changing the count to two.'))
        self.assertEqual('completed',result['state']);self.assertIn('Project files were not modified',result['response']['reply'])
        change=next(r for r in self.result_records() if r['action']=='change')['result']
        self.assertEqual('proposed',change['state']);self.assertFalse(change['applied']);self.assertFalse(change['tests_run'])
        self.assertEqual(original,(self.folder/'feature.ts').read_bytes());self.assertEqual(3,len(self.provider.calls))

    def test_changed_source_during_final_inference_withholds_stale_conclusion(self):
        self.source()
        def propose(context):
            read=context['investigation']['tool_results'][-1]['result']
            return {**fixture.action('change',path='feature.ts'),'change':{'expected_sha256':read['sha256'],'before':'count = 1','after':'count = 2'}}
        def final(context):
            (self.folder/'feature.ts').write_text('export const count = 9;')
            return fixture.action('answer',reply='The original source is current.')
        self.setup_steps([fixture.action('read',path='feature.ts'),propose,final])
        result=self.runtime.generate(self.core,'owner',self.turn('stale-change'))
        self.assertIn('Files changed',result['response']['reply'])
        self.assertEqual('export const count = 9;',(self.folder/'feature.ts').read_text())

    def test_plan_read_propose_answer_share_one_budget_and_keep_both_status_notices(self):
        from test_goal_plan import action as plan_action
        original=b'export const count = 1;\n';self.source(original)
        def propose(context):
            self.assertEqual('unverified',context['agent_goal']['acceptance_state'])
            read=context['investigation']['tool_results'][-1]['result']
            return {**fixture.action('change',path='feature.ts'),'change':{'expected_sha256':read['sha256'],'before':'count = 1','after':'count = 2'}}
        self.setup_steps([plan_action(),fixture.action('read',path='feature.ts'),propose,fixture.action('answer',reply='x'*16000)])
        result=self.runtime.generate(self.core,'owner',self.turn('planned-change',content='Plan and propose the count change.'))
        self.assertEqual('completed',result['state']);self.assertEqual(4,len(self.provider.calls))
        reply=result['response']['reply'];self.assertEqual(16000,len(reply))
        self.assertIn('Plan status: proposed.',reply);self.assertIn('Change status: proposed only.',reply)
        self.assertIn('Project files were not modified and tests were not run.',reply)
        self.assertEqual(original,(self.folder/'feature.ts').read_bytes())

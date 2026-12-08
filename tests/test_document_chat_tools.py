"""Scripted model-selected document work inside ordinary canonical chat turns."""
import json
import time
import unittest
from unittest.mock import patch
import test_document_host as host_fixture
import test_project_chat as fixture
from skyra_coding_service.project_chat import ProjectConversation
from skyra_coding_service.investigation import decision
from skyra_coding_service.document_tools import validate


class DocumentChatToolTests(unittest.TestCase):
    def test_final_answer_rechecks_cancellation_that_happened_during_model_call(self):
        self.core.set_policy('owner',self.project,'full',[]);test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                payload=json.loads(context);self.calls.append(payload)
                if len(self.calls)>1:
                    test.assertTrue(test.agent.entered.wait(3))
                    receipt=payload['investigation']['tool_results'][0]['result']
                    test.assertIn(receipt['current_status']['state'],{'queued','running'})
                    test.host.documents.stop(test.core,'owner',test.session,receipt['job_id'])
                    return json.dumps({'reply':'Your document is ready.'}),{}
                return json.dumps({'action':'document','path':'','query':'','start_line':1,'max_lines':16,'reply':'',
                    'document':{'operation':'create','spec':{'schema_version':1,'title':'Synthetic cancelled output','blocks':[]}}}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider});runtime.document_host=self.host
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',
            content='Create a synthetic document.',request_id='cancel-during-final-answer')
        result=runtime.generate(self.core,'owner',turn)
        self.assertIn('1 stopped',result['response']['reply']);self.assertNotIn('is ready',result['response']['reply'])
        self.agent.release.set();self.settle_documents();self.assertEqual(1,len(self.agent.calls))

    def test_answer_cannot_claim_completion_while_document_worker_is_running(self):
        self.core.set_policy('owner',self.project,'full',[]);test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                self.calls.append(json.loads(context))
                if len(self.calls)>1:
                    test.assertTrue(test.agent.entered.wait(3))
                    return json.dumps({'reply':'Everything is complete and verified.'}),{}
                return json.dumps({'action':'document','path':'','query':'','start_line':1,'max_lines':16,'reply':'',
                    'document':{'operation':'create','spec':{'schema_version':1,'title':'Synthetic pending output','blocks':[]}}}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider});runtime.document_host=self.host
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',
            content='Create a synthetic document.',request_id='verify-final-document-state')
        result=runtime.generate(self.core,'owner',turn)
        self.assertIn('still processing',result['response']['reply'])
        self.assertNotIn('Everything is complete',result['response']['reply'])
        messages=self.core.messages('owner',self.session)
        self.assertTrue(any(row['role']=='assistant' and 'not fully verified' in row['content'] for row in messages))
        self.assertFalse(any(row['role']=='assistant' and 'Everything is complete' in row['content'] for row in messages))
        self.assertEqual(2,len(provider.calls));self.assertEqual(1,len(self.agent.calls))
        self.agent.release.set();self.settle_documents()

    def test_identical_invalid_creation_still_stops_without_progress_or_jobs(self):
        self.core.set_policy('owner',self.project,'full',[])
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                self.calls.append(json.loads(context))
                return json.dumps({'action':'document','path':'','query':'','start_line':1,'max_lines':16,'reply':'',
                    'document':{'operation':'create','spec':{'schema_version':1,'title':'Invalid synthetic table',
                        'blocks':[{'kind':'table','headers':['A','B'],'rows':[['Missing cell']]}]}}}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider});runtime.document_host=self.host
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',
            content='Create a synthetic document.',request_id='repeated-invalid-document')
        result=runtime.generate(self.core,'owner',turn)
        self.assertEqual(2,len(provider.calls));self.assertIn('without progress',result['response']['reply'])
        self.assertEqual([],self.host.jobs.journal.records());self.assertEqual([],self.agent.calls)

    def settle_documents(self,seconds=15):
        deadline=time.monotonic()+seconds
        while self.host.jobs.diagnostics()['outstanding']:
            if time.monotonic()>deadline:self.fail('Document jobs did not drain')
            time.sleep(.01)

    def test_same_creation_in_two_rounds_reuses_cancelled_job_without_restart(self):
        from skyra_coding_service.document_tools import execute
        self.core.set_policy('owner',self.project,'full',[]);data=self.running_data()
        value={'operation':'create','spec':{'schema_version':1,'title':'Stable synthetic output','blocks':[]}}
        first=execute(self.host,self.core,'owner',data,1,value)
        self.assertTrue(self.agent.entered.wait(3))
        second=execute(self.host,self.core,'owner',data,2,value)
        self.assertEqual(first['job_id'],second['job_id'])
        self.host.documents.stop(self.core,'owner',self.session,first['job_id'])
        third=execute(self.host,self.core,'owner',data,3,value)
        self.assertEqual(first['job_id'],third['job_id'])
        self.assertEqual('cancelled',third['state']);self.assertEqual([],third['next_actions'])
        self.agent.release.set();self.settle_documents()
        self.assertEqual(1,len(self.agent.calls));self.assertEqual(1,len(self.host.jobs.journal.records()))
        records=[json.loads(m['content']) for m in self.core.messages('owner',self.session) if m['role']=='tool']
        self.assertEqual(1,sum(r.get('kind')=='coding.document_requested' for r in records))

    def test_failed_identical_creation_is_not_retried(self):
        from skyra_coding_service.document_tools import execute
        self.core.set_policy('owner',self.project,'full',[]);data=self.running_data()
        value={'operation':'create','spec':{'schema_version':1,'title':'Synthetic failed job','blocks':[]}}
        with patch.object(self.agent,'create',side_effect=RuntimeError('PRIVATE_ENGINE_FAILURE')) as create:
            first=execute(self.host,self.core,'owner',data,1,value);self.settle_documents()
            repeated=execute(self.host,self.core,'owner',data,2,value);self.settle_documents()
            self.assertEqual(1,create.call_count)
        self.assertEqual(first['job_id'],repeated['job_id'])
        self.assertEqual('failed',repeated['state']);self.assertEqual([],repeated['next_actions'])
        self.assertNotIn('PRIVATE',json.dumps(repeated))

    def test_different_content_and_new_turn_are_not_merged(self):
        from skyra_coding_service.document_tools import execute
        self.core.set_policy('owner',self.project,'full',[]);self.agent.release.set();data=self.running_data()
        def value(title):return {'operation':'create','spec':{'schema_version':1,'title':title,'blocks':[]}}
        first=execute(self.host,self.core,'owner',data,1,value('First synthetic output'))
        other=execute(self.host,self.core,'owner',data,2,value('Other synthetic output'))
        self.runtime.interrupt(self.core,'owner',data['id'])
        turn=self.runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',
            content='Explicitly create another synthetic output.',request_id='new-explicit-turn')
        self.core.db.execute("UPDATE model_turns SET state='generating' WHERE id=?",(turn,))
        again=execute(self.host,self.core,'owner',self.core.model_turn('owner',turn),1,value('First synthetic output'))
        self.settle_documents()
        self.assertEqual(3,len({r['job_id'] for r in [first,other,again]}))
        self.assertEqual(3,len(self.agent.calls))

    def test_repeated_conversion_reuses_bytes_but_changed_source_gets_new_job(self):
        import base64
        from skyra_file_skills.document_agent import DocumentAgent
        from skyra_file_skills.formats.word.author import create_word
        from skyra_coding_service.document_tools import execute
        self.core.set_policy('owner',self.project,'full',[])
        self.host.jobs.agent=DocumentAgent(str(fixture.ROOT/'.runtime/document-reader-env/Scripts/python.exe'))
        path=self.folder/'brief.docx'
        path.write_bytes(create_word({'schema_version':1,'title':'Original synthetic content','blocks':[]}))
        data=self.running_data();value={'operation':'convert','input_path':'brief.docx','target':'md'}
        first=execute(self.host,self.core,'owner',data,1,value)
        repeated=execute(self.host,self.core,'owner',data,2,value)
        path.write_bytes(create_word({'schema_version':1,'title':'Changed synthetic content','blocks':[]}))
        changed=execute(self.host,self.core,'owner',data,3,value)
        self.settle_documents()
        self.assertEqual(first['job_id'],repeated['job_id']);self.assertNotEqual(first['job_id'],changed['job_id'])
        self.assertEqual(2,len(self.host.jobs.journal.records()))
        for receipt,expected in [(first,'Original synthetic content'),(changed,'Changed synthetic content')]:
            chunk=self.host.documents.content_chunk(self.core,'owner',self.session,receipt['job_id'],'content.md')
            self.assertIn(expected,base64.b64decode(chunk['data']).decode())

    def test_reuse_cannot_bypass_revoked_authoring_permission(self):
        from skyra_coding_service.document_tools import execute
        self.core.set_policy('owner',self.project,'full',[]);data=self.running_data()
        value={'operation':'create','spec':{'schema_version':1,'title':'Synthetic scoped output','blocks':[]}}
        execute(self.host,self.core,'owner',data,1,value);self.assertTrue(self.agent.entered.wait(3))
        self.core.set_policy('owner',self.project,'read_only',[])
        with self.assertRaises(ValueError):execute(self.host,self.core,'owner',data,2,value)
        self.agent.release.set();self.settle_documents()
        self.assertEqual(1,len(self.agent.calls));self.assertEqual(1,len(self.host.jobs.journal.records()))

    def test_model_can_repeat_creation_then_verify_one_real_output(self):
        from skyra_file_skills.document_agent import DocumentAgent
        self.core.set_policy('owner',self.project,'full',[])
        self.host.jobs.agent=DocumentAgent(str(fixture.ROOT/'.runtime/document-reader-env/Scripts/python.exe'))
        test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                payload=json.loads(context);self.calls.append(payload)
                if len(self.calls)<=2:
                    operation={'operation':'create','spec':{'schema_version':1,'title':'One synthetic draft','blocks':[]}}
                elif len(self.calls)==3:
                    receipt=payload['investigation']['tool_results'][-1]['result']
                    test.assertTrue(receipt['reused_existing_job'])
                    operation={'operation':'artifacts','job_id':receipt['job_id']}
                else:
                    test.assertIn('output.docx',[r['name'] for r in payload['investigation']['tool_results'][-1]['result']['files']])
                    return json.dumps({'reply':'The one existing Word output was checked.'}),{}
                return json.dumps({'action':'document','path':'','query':'','start_line':1,'max_lines':16,'reply':'','document':operation}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider});runtime.document_host=self.host
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',
            content='Create and verify one synthetic Word draft.',request_id='duplicate-create')
        result=runtime.generate(self.core,'owner',turn)
        self.assertEqual('completed',result['state']);self.assertEqual(4,len(provider.calls))
        self.assertEqual(1,len(self.host.jobs.journal.records()))

    def test_repeated_status_reads_observe_job_progress_instead_of_stopping_loop(self):
        self.core.set_policy('owner',self.project,'full',[]);test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                payload=json.loads(context);self.calls.append(payload)
                if len(self.calls)==1:
                    operation={'operation':'create','spec':{'schema_version':1,'title':'Synthetic status progress','blocks':[]}}
                elif len(self.calls)<=3:
                    job=payload['investigation']['tool_results'][0]['result']['job_id']
                    if len(self.calls)==3:test.agent.release.set();test.settle_documents()
                    operation={'operation':'status','job_id':job}
                else:
                    test.assertEqual('completed',payload['investigation']['tool_results'][-1]['result']['state'])
                    return json.dumps({'reply':'The recorded job is now complete.'}),{}
                return json.dumps({'action':'document','path':'','query':'','start_line':1,'max_lines':16,'reply':'','document':operation}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider});runtime.document_host=self.host
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',
            content='Create a synthetic brief and check progress.',request_id='changing-status')
        result=runtime.generate(self.core,'owner',turn)
        self.assertEqual('completed',result['state']);self.assertEqual(4,len(provider.calls))
        self.assertEqual(1,len(self.agent.calls))

    def test_format_correction_preserves_existing_document_job_without_replay(self):
        from skyra_file_skills.document_agent import DocumentAgent
        self.core.set_policy('owner',self.project,'full',[])
        self.host.jobs.agent=DocumentAgent(str(fixture.ROOT/'.runtime/document-reader-env/Scripts/python.exe'))
        test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                payload=json.loads(context);self.calls.append(payload)
                if len(self.calls)==1:
                    operation={'operation':'create','spec':{'schema_version':1,'title':'Synthetic preserved draft','blocks':[]}}
                elif len(self.calls)==2:return '{',{}
                elif len(self.calls)==3:
                    results=payload['investigation']['tool_results']
                    test.assertEqual('protocol',results[-1]['action'])
                    operation={'operation':'artifacts','job_id':results[0]['result']['job_id']}
                else:
                    result=payload['investigation']['tool_results'][-1]['result']
                    test.assertIn('output.docx',[item['name'] for item in result['files']])
                    return json.dumps({'reply':'The existing Word output was checked without recreating it.'}),{}
                return json.dumps({'action':'document','path':'','query':'','start_line':1,
                    'max_lines':16,'reply':'','document':operation}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider});runtime.document_host=self.host
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',
            content='Create and inspect one synthetic Word brief.',request_id='format-repair-no-replay')
        self.assertEqual('completed',runtime.generate(self.core,'owner',turn)['state'])
        self.assertEqual(4,len(provider.calls));records=self.host.jobs.journal.records()
        self.assertEqual(1,len(records));self.assertEqual('completed',records[0]['state'])

    def test_native_failure_code_reaches_scoped_status_and_canonical_history(self):
        from skyra_file_skills.document_agent import DocumentAgent,NativeRenderError
        from skyra_file_skills.formats.word.author import create_word
        from skyra_coding_service.document_tools import execute
        self.core.set_policy('owner',self.project,'full',[])
        class Renderer:
            def render(self,*args,**kwargs):raise NativeRenderError('renderer_conversion_timeout')
        self.host.jobs.agent=DocumentAgent(None,renderer=Renderer())
        (self.folder/'source.docx').write_bytes(create_word({'schema_version':1,'title':'Synthetic failure','blocks':[]}))
        job=execute(self.host,self.core,'owner',self.running_data(),1,
            {'operation':'convert','input_path':'source.docx','target':'pdf'})['job_id']
        deadline=time.monotonic()+5
        while self.host.jobs.diagnostics()['outstanding']:
            if time.monotonic()>deadline:self.fail('Worker failed to drain')
            time.sleep(.01)
        status=self.host.documents.status(self.core,'owner',self.session,job)
        self.assertEqual(('failed','renderer_conversion_timeout'),(status['state'],status['failure']))
        records=[json.loads(m['content']) for m in self.core.messages('owner',self.session) if m['role']=='tool']
        self.assertTrue(any(r.get('kind')=='coding.document_status' and r.get('failure')=='renderer_conversion_timeout' for r in records))
        self.assertFalse(status['has_artifacts'])

    def test_host_hints_chain_real_word_to_markdown_without_recreating_document(self):
        from skyra_file_skills.document_agent import DocumentAgent
        self.core.set_policy('owner',self.project,'full',[])
        self.host.jobs.agent=DocumentAgent(str(fixture.ROOT/'.runtime/document-reader-env/Scripts/python.exe'))
        test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                payload=json.loads(context);self.calls.append(payload)
                if len(self.calls)==1:
                    operation={'operation':'create','spec':{'schema_version':1,'title':'Synthetic linked output',
                        'blocks':[{'kind':'paragraph','runs':[{'text':'Exact synthetic workflow evidence.'}]}]}}
                elif len(self.calls) in {2,3}:
                    receipt=payload['investigation']['tool_results'][-1]['result']
                    expected='convert' if len(self.calls)==2 else 'reference'
                    operation=next(item for item in receipt['next_actions'] if item['operation']==expected)
                else:
                    reference=payload['investigation']['tool_results'][-1]['result']
                    test.assertEqual('content.md',reference['name'])
                    test.assertIn('Exact synthetic workflow evidence.',reference['text'])
                    return json.dumps({'reply':'Word and Markdown were generated. The Markdown reference contains the requested synthetic text.'}),{}
                return json.dumps({'action':'document','path':'','query':'','start_line':1,
                    'max_lines':16,'reply':'','document':operation}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider});runtime.document_host=self.host
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',
            content='Create Word, convert to Markdown and inspect the generated reference.',request_id='linked-outputs')
        self.assertEqual('completed',runtime.generate(self.core,'owner',turn)['state'])
        records=self.host.jobs.journal.records()
        self.assertEqual(['convert','create'],sorted(r['operation'] for r in records))
        self.assertTrue(all(r['state']=='completed' for r in records))
        self.assertEqual(4,len(provider.calls))

    def test_normal_chat_repairs_invalid_spec_and_verifies_real_output(self):
        from skyra_file_skills.document_agent import DocumentAgent
        self.core.set_policy('owner',self.project,'full',[])
        self.host.jobs.agent=DocumentAgent(str(fixture.ROOT/'.runtime/document-reader-env/Scripts/python.exe'))
        test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                payload=json.loads(context);self.calls.append(payload)
                if len(self.calls)==1:
                    spec={'schema_version':1,'title':'Synthetic repair','blocks':[
                        {'kind':'table','headers':['A','B'],'rows':[['Wrong column count']]}]}
                    operation={'operation':'create','spec':spec}
                elif len(self.calls)==2:
                    result=payload['investigation']['tool_results'][-1]['result']
                    test.assertEqual('invalid_document_specification',result['error_code'])
                    test.assertEqual([],test.host.jobs.journal.records())
                    test.assertIn('create_schema',payload['document_tools']['specifications'])
                    operation={'operation':'create','spec':{'schema_version':1,'title':'Synthetic repair',
                        'blocks':[{'kind':'paragraph','runs':[{'text':'Verified synthetic content'}]}]}}
                elif len(self.calls)==3:
                    receipt=payload['investigation']['tool_results'][-1]['result']
                    operation={'operation':'artifacts','job_id':receipt['job_id']}
                else:
                    result=payload['investigation']['tool_results'][-1]['result']
                    test.assertIn('output.docx',[item['name'] for item in result['files']])
                    return json.dumps({'reply':'The Word output is available; layout has not been visually verified.'}),{}
                return json.dumps({'action':'document','path':'','query':'','start_line':1,
                    'max_lines':16,'reply':'','document':operation}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider});runtime.document_host=self.host
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',
            content='Create and check a synthetic Word brief.',request_id='repair-and-verify')
        self.assertEqual('completed',runtime.generate(self.core,'owner',turn)['state'])
        records=self.host.jobs.journal.records()
        self.assertEqual(1,len(records));self.assertEqual('completed',records[0]['state'])
        self.assertEqual(4,len(provider.calls))

    def test_invalid_authoring_spec_is_actionable_without_job_or_admission(self):
        from skyra_coding_service.document_tools import execute
        self.core.set_policy('owner',self.project,'full',[])
        data=self.running_data()
        result=execute(self.host,self.core,'owner',data,1,{'operation':'create','spec':{
            'schema_version':1,'title':'Synthetic invalid table','blocks':[
                {'kind':'table','headers':['A','B'],'rows':[['Only one cell']]}]}})
        self.assertEqual('invalid_document_specification',result['error_code'])
        self.assertEqual([],self.agent.calls)
        self.assertEqual([],self.host.jobs.journal.records())
        records=[json.loads(m['content']) for m in self.core.messages('owner',self.session) if m['role']=='tool']
        self.assertFalse(any(r.get('kind')=='coding.document_requested' for r in records))

    def test_model_receipts_refresh_owned_status_without_recreating_jobs(self):
        from skyra_coding_service.investigation import refresh_document_results
        self.core.set_policy('owner',self.project,'full',[])
        self.agent.release.set()
        job=self.host.documents.submit(self.core,'owner',self.session,'a'*32,host_fixture.jobs_fixture.request())['job_id']
        deadline=time.monotonic()+5
        while self.host.jobs.diagnostics()['outstanding']:
            if time.monotonic()>deadline:self.fail('Worker failed to drain')
            time.sleep(.01)
        receipt={'action':'document','result':{'job_id':job,'state':'queued'}}
        refresh_document_results(self.host,self.core,'owner',self.session,[receipt])
        self.assertEqual('queued',receipt['result']['state'])
        self.assertEqual('completed',receipt['result']['current_status']['state'])
        self.assertEqual(1,len(self.agent.calls))
        foreign={'action':'document','result':{'job_id':'f'*32,'state':'queued'}}
        refresh_document_results(self.host,self.core,'owner',self.session,[foreign])
        self.assertIn('error',foreign['result']['current_status'])

    def setUp(self):
        host_fixture.DocumentHostTests.setUp(self)
        from skyra_file_skills.document_agent import DocumentAgent
        self.agent.capabilities = DocumentAgent().capabilities
    tearDown = host_fixture.DocumentHostTests.tearDown

    def running_data(self):
        turn=self.runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Synthetic document adapter execution.',request_id='adapter-test')
        self.core.db.execute("UPDATE model_turns SET state='generating' WHERE id=?",(turn,))
        return self.core.model_turn('owner',turn)

    def test_scripted_chat_creates_document_and_records_real_background_progress(self):
        self.core.set_policy('owner', self.project, 'full', [])
        self.agent.release.set(); test = self
        class Provider(fixture.Provider):
            def complete(self, system, context, schema):
                payload=json.loads(context); self.calls.append(payload)
                if len(self.calls)==1:
                    test.assertIn('create',payload['document_tools']['operations'])
                    spec=payload['document_tools']['specifications']['create_example']
                    return json.dumps({'action':'document','path':'','query':'','start_line':1,'max_lines':16,'reply':'',
                                       'document':{'operation':'create','spec':spec}}),{}
                receipt=payload['investigation']['tool_results'][-1]['result']
                test.assertIn(receipt['state'],{'queued','running','completed'})
                test.assertNotIn('artifact',receipt)
                return json.dumps({'reply':'The document job was submitted. Its recorded progress shows whether the output is ready.'}),{}
        provider=Provider(self.project); runtime=ProjectConversation({'catalogue_test':provider}); runtime.document_host=self.host
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Create a short project brief as a Word document.',request_id='doc-tool')
        result=runtime.generate(self.core,'owner',turn)
        self.assertEqual('completed',result['state'],result['error']); self.assertEqual(2,len(provider.calls))
        deadline=time.monotonic()+5
        while self.host.jobs.diagnostics()['outstanding']:
            if time.monotonic()>deadline:self.fail('Worker failed to drain')
            time.sleep(.01)
        records=[json.loads(m['content']) for m in self.core.messages('owner',self.session) if m['role']=='tool']
        self.assertEqual(1,sum(r['kind']=='coding.document_requested' for r in records))
        self.assertIn('completed',[r['state'] for r in records if r['kind']=='coding.document_status'])
        runtime.generate(self.core,'owner',turn)
        self.assertEqual(2,len(provider.calls)); self.assertEqual(1,len(self.agent.calls))

    def test_read_only_cannot_be_bypassed_by_model_document_request(self):
        test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                payload=json.loads(context); self.calls.append(payload)
                if len(self.calls)==1:
                    test.assertNotIn('create',payload['document_tools']['operations'])
                    return json.dumps({'action':'document','path':'','query':'','start_line':1,'max_lines':16,'reply':'',
                        'document':{'operation':'create','spec':{'schema_version':1,'title':'Denied','blocks':[]}}}),{}
                test.assertIn('error',payload['investigation']['tool_results'][-1]['result'])
                return json.dumps({'reply':'Document creation was not authorized.'}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider});runtime.document_host=self.host
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Create a brief.',request_id='deny-doc')
        result=runtime.generate(self.core,'owner',turn)
        self.assertEqual('completed',result['state'],result['error'])
        self.assertEqual([],self.agent.calls)

    def test_strict_document_envelope_rejects_identity_paths_and_mixed_actions(self):
        for payload in [{'operation':'create','spec':{},'actor':'owner'}, {'operation':'status','job_id':'../file'},
                        {'operation':'shell'}, {'operation':'create','spec':{'text':'x'*17000}}]:
            with self.subTest(payload=payload.get('operation')),self.assertRaises(ValueError):validate(payload)
        with self.assertRaises(ValueError):decision(json.dumps({'action':'read','path':'a.ts','query':'','start_line':1,'max_lines':16,'reply':'','document':{'operation':'status','job_id':'a'*32}}))

    def test_model_can_follow_submission_with_owned_status_without_starting_another_job(self):
        self.core.set_policy('owner',self.project,'full',[]);test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                payload=json.loads(context);self.calls.append(payload)
                if len(self.calls)==1:
                    action={'operation':'create','spec':{'schema_version':1,'title':'Synthetic status flow','blocks':[]}}
                elif len(self.calls)==2:
                    action={'operation':'status','job_id':payload['investigation']['tool_results'][-1]['result']['job_id']}
                else:
                    receipt=payload['investigation']['tool_results'][-1]['result']
                    test.assertIn(receipt['state'],{'queued','running'})
                    return json.dumps({'reply':'The document is still processing in the background.'}),{}
                return json.dumps({'action':'document','path':'','query':'','start_line':1,'max_lines':16,'reply':'','document':action}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider});runtime.document_host=self.host
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Create a document and check its status.',request_id='doc-status')
        self.assertEqual('completed',runtime.generate(self.core,'owner',turn)['state'])
        self.assertEqual(3,len(provider.calls));self.assertTrue(self.agent.entered.wait(2));self.assertEqual(1,len(self.agent.calls))

    def test_real_scoped_docx_read_reference_convert_and_hash_checked_edit(self):
        import hashlib
        from skyra_file_skills.document_agent import DocumentAgent
        from skyra_file_skills.formats.word.author import create_word
        from skyra_coding_service.document_tools import execute
        self.core.set_policy('owner',self.project,'full',[])
        python=fixture.ROOT/'.runtime/document-reader-env/Scripts/python.exe'
        self.assertTrue(python.is_file());self.host.jobs.agent=DocumentAgent(str(python))
        title='Editable document';source=create_word({'schema_version':1,'title':title,'blocks':[]})
        (self.folder/'brief.docx').write_bytes(source)
        data=self.running_data()
        def call(index,value):return execute(self.host,self.core,'owner',data,index,value)
        def finish(job):
            deadline=time.monotonic()+25
            while self.host.jobs.diagnostics()['outstanding']:
                if time.monotonic()>deadline:self.fail('Document tool worker deadline')
                time.sleep(.02)
            self.assertEqual('completed',self.host.documents.status(self.core,'owner',self.session,job)['state'])
        read=call(1,{'operation':'read','input_path':'brief.docx'});finish(read['job_id'])
        reference=call(2,{'operation':'reference','job_id':read['job_id'],'reference_name':'content.md'})
        self.assertIn(title,reference['text']);self.assertTrue(reference['untrusted_document_content'])
        converted=call(3,{'operation':'convert','source_job_id':read['job_id'],'source_file':'original.docx','target':'md'});finish(converted['job_id'])
        self.assertIn('content.md',[row['name'] for row in call(4,{'operation':'artifacts','job_id':converted['job_id']})['files']])
        spec={'expected_sha256':hashlib.sha256(source).hexdigest(),'changes':[{'locator':'body/block/1','expected_text_sha256':hashlib.sha256(title.encode()).hexdigest(),'runs':[{'text':'Updated document'}]}]}
        edited=call(5,{'operation':'edit','input_path':'brief.docx','spec':spec});finish(edited['job_id'])
        self.assertEqual(source,(self.folder/'brief.docx').read_bytes())
        with self.assertRaises(ValueError):call(6,{'operation':'read','input_path':'attachment:'+'f'*32})

    def test_actual_pdf_conversion_uses_configured_renderer_and_reports_no_visual_verification(self):
        import hashlib
        from skyra_file_skills.document_agent import DocumentAgent
        from skyra_file_skills.document_agent.rendering import LibreOfficeRenderer
        from skyra_file_skills.formats.word.author import create_word
        from skyra_coding_service.document_tools import execute, capabilities
        office=fixture.ROOT/'.runtime/libreoffice-26.8.1/extracted/program/soffice.com'
        if not office.is_file():self.skipTest('Private native renderer is not configured')
        self.assertEqual('df5ddd2d93b29160e2ef6eee089d996db4312541d835f9b1a85d022855fb166c',hashlib.sha256(office.read_bytes()).hexdigest())
        python=str(fixture.ROOT/'.runtime/document-reader-env/Scripts/python.exe')
        self.host.jobs.agent=DocumentAgent(python,renderer=LibreOfficeRenderer(str(office),python,version='26.8.1'))
        self.core.set_policy('owner',self.project,'full',[])
        self.assertIn('pdf',capabilities(self.host,self.core,'owner',self.session)['convert_to'])
        source=create_word({'schema_version':1,'title':'Synthetic PDF tool acceptance','blocks':[]})
        (self.folder/'brief.docx').write_bytes(source)
        data=self.running_data()
        job=execute(self.host,self.core,'owner',data,1,{'operation':'convert','input_path':'brief.docx','target':'pdf'})['job_id']
        deadline=time.monotonic()+75
        while self.host.jobs.diagnostics()['outstanding']:
            if time.monotonic()>deadline:self.fail('Native PDF job did not drain')
            time.sleep(.05)
        status=self.host.documents.status(self.core,'owner',self.session,job)
        self.assertEqual('completed',status['state'],status.get('failure'))
        result=self.host.documents.artifacts(self.core,'owner',self.session,job)
        self.assertFalse(result['render_verified']);self.assertIn('output.pdf',[file['name'] for file in result['files']])
        import base64
        chunk=self.host.documents.content_chunk(self.core,'owner',self.session,job,'output.pdf')
        self.assertTrue(base64.b64decode(chunk['data']).startswith(b'%PDF-'))
        self.assertEqual(source,(self.folder/'brief.docx').read_bytes())

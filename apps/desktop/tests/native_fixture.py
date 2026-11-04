"""Private deterministic native test host; never reads online keys or client projects."""
import argparse
import json
import os
from pathlib import Path
import sys
import threading
import time

PRODUCT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PRODUCT / 'tests'))
import test_delegation
from jarvis_core import Core
import uvicorn
import importlib.util
from importlib.machinery import SourceFileLoader
import urllib.request
sys.path.insert(0, str(PRODUCT.parent / 'skyra-jarvis/apps/desktop'))
from bootstrap import protect


def main():
    ocr=Path('C:/Program Files/Tesseract-OCR/tesseract.exe')
    if ocr.is_file():os.environ.setdefault('SKYRA_OCR_EXECUTABLE',str(ocr))
    document_python=Path(__file__).resolve().parents[3]/'.runtime/document-reader-env/Scripts/python.exe'
    if document_python.is_file():os.environ.setdefault('SKYRA_FILE_READER_PYTHON',str(document_python))

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--policy', choices=['ask', 'full'], default='full')
    args = parser.parse_args()
    root = args.directory.resolve()
    root.mkdir(parents=True, exist_ok=False)
    if os.environ.get('SKYRA_CODE_TEST_DOCUMENTS')=='1':
        import subprocess
        subprocess.run([str(document_python),'-I','-c',"from docx import Document;import sys;d=Document();d.add_paragraph('NATIVE_ATTACHMENT_EVIDENCE: synthetic contract retention is fourteen days');d.save(sys.argv[1])",str(root/'sample.docx')],check=True,timeout=15,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if os.environ.get('SKYRA_CODE_TEST_IMAGES')=='1':
        import subprocess
        source=Path(__file__).resolve().parents[3]/'tests'
        result=subprocess.run([str(document_python),'-I','-c',"import sys;sys.path.insert(0,sys.argv[1]);from test_image_ocr import image;sys.stdout.buffer.write(image())",str(source)],capture_output=True,check=True,timeout=15,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        (root/'sample.png').write_bytes(result.stdout)
    if os.environ.get('SKYRA_CODE_TEST_SCANNED_PDF')=='1':
        import subprocess
        source=PRODUCT/'tests'
        result=subprocess.run([str(document_python),'-I','-c',"import sys;sys.path.insert(0,sys.argv[1]);from test_document_search import scanned_pdf;from test_pdf_windows import page_pdf;import os;sys.stdout.buffer.write(page_pdf(True) if os.environ.get('SKYRA_CODE_TEST_PAGE_WINDOW')=='1' else scanned_pdf())",str(source)],capture_output=True,check=True,timeout=15,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        (root/'sample.pdf').write_bytes(result.stdout)
    if os.environ.get('SKYRA_CODE_TEST_SHEET_RANGE')=='1':
        import subprocess
        result=subprocess.run([str(document_python),'-I','-c',"import sys;sys.path.insert(0,sys.argv[1]);from test_spreadsheet_ranges import workbook_bytes;sys.stdout.buffer.write(workbook_bytes())",str(PRODUCT/'tests')],capture_output=True,check=True,timeout=15,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        (root/'sample.xlsx').write_bytes(result.stdout)
    if os.environ.get('SKYRA_CODE_TEST_JSON_POINTER')=='1':
        (root/'sample.json').write_text(json.dumps({'items':[{'name':'earlier'},{'name':'NATIVE_JSON_EVIDENCE','enabled':True}],'password':{'value':'NATIVE_PRIVATE_CANARY'}}),encoding='utf-8')
    if os.environ.get('SKYRA_CODE_TEST_CSV_RECORDS')=='1':
        (root/'sample.csv').write_bytes(b'name,note,password,total\r\nfirst,earlier,NATIVE_CSV_PRIVATE,1\r\nlater,"NATIVE_CSV_EVIDENCE\r\nsecond line",NATIVE_CSV_PRIVATE,=D1*2\r\n')
    if os.environ.get('SKYRA_CODE_TEST_XML_PATH')=='1':
        (root/'sample.xml').write_bytes(b'<root xmlns="urn:skyra:test"><item>earlier</item><item id="2">NATIVE_XML_EVIDENCE<part>inside</part>after</item><password><value>NATIVE_XML_PRIVATE</value></password></root>')
    if os.environ.get('SKYRA_CODE_TEST_YAML_PATH')=='1':
        (root/'sample.yaml').write_bytes(b'name: first\n---\nservices:\n  - name: earlier\n  - name: NATIVE_YAML_EVIDENCE\n    enabled: yes\npassword:\n  nested: NATIVE_YAML_PRIVATE\n')
    if os.environ.get('SKYRA_CODE_TEST_NAMED_TABLE')=='1':
        import subprocess
        result=subprocess.run([str(document_python),'-I','-c',"import sys;sys.path.insert(0,sys.argv[1]);from test_table_catalogue import workbook_bytes;sys.stdout.buffer.write(workbook_bytes())",str(PRODUCT/'tests')],capture_output=True,check=True,timeout=15,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        (root/'sample.xlsx').write_bytes(result.stdout)
    fixture = test_delegation.DelegationTests()
    fixture.setUp()
    if os.environ.get('SKYRA_CODE_TEST_TYPESCRIPT') == '1':
        from jarvis_runtime import node_calibration, RepairRuntime
        from jarvis_core.api import create_app
        tools = node_calibration.toolchain()
        class TypeScriptProvider(type(fixture.provider)):
            def complete(self, system, context, schema):
                data = json.loads(context)
                selected = next((f for f in data['files'] if f['path'] == 'src/math.ts'), None)
                if selected is None: return super().complete(system, context, schema)
                self.calls += 1; self.contexts.append(data)
                edit = {'path': 'src/math.ts', 'old': 'return 41', 'new': 'return 42'}
                if data.get('edit_protocol') != 'host-bound-v2': edit['expected_sha256'] = selected['sha256']
                return json.dumps({'summary': 'Fixture strict TypeScript repair', 'patches': [edit]}), {'input_tokens': 100, 'output_tokens': 40, 'total_tokens': 140}
        fixture.provider = TypeScriptProvider()
        fixture.runtime = RepairRuntime(fixture.worker, {'fixture': fixture.provider})
        fixture.app = lambda enabled=True: create_app(fixture.database, fixture.credentials, fixture.worker,
            fixture.runtime, unattended_enabled=enabled, typescript_toolchain=tools)

    if args.policy == 'ask':
        fixture.core.set_policy('owner', fixture.project, 'ask', ['workspace:fixture'])
    fixture.approve(token='owner-token')
    # The private test credential is generated fixture data, never a production key.
    (root / 'connection.json').write_text(json.dumps(dict(port=args.port,
        controller_token_dpapi=protect(test_delegation.secret('owner-token')))), encoding='utf-8')
    (root / 'fixture.json').write_text(json.dumps(dict(project=fixture.project, session=fixture.session,
        source=str(fixture.source), snapshot=str(fixture.workspace.root), database=str(fixture.database))), encoding='utf-8')
    stop = threading.Event()
    worker_errors = []
    loader = SourceFileLoader('acceptance_runner',str(PRODUCT.parent/'skyra-jarvis/services/runner/run.pyw'))
    spec = importlib.util.spec_from_loader(loader.name,loader)
    runner_module = importlib.util.module_from_spec(spec);loader.exec_module(runner_module)
    def runner():
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),runner_module.NoRedirect())
        try:
            while not stop.wait(.25):
                projects = runner_module.approved_projects(opener,args.port,test_delegation.secret('worker-token'))
                if projects is None: continue
                for project in projects:
                    if stop.is_set(): break
                    runner_module.tick(opener,args.port,test_delegation.secret('worker-token'),project)
        except Exception as exc:
            if not stop.is_set() and not server.should_exit: worker_errors.append(type(exc).__name__)
    worker = threading.Thread(target=runner, daemon=True)
    from skyra_coding_service.project_chat import ProjectConversation
    from jarvis_core.api import create_app
    chat_runtime=ProjectConversation(fixture.runtime.providers)
    chat_runtime.providers=fixture.runtime.providers
    app = create_app(fixture.database,fixture.credentials,fixture.worker,fixture.runtime,
        conversation_runtime=chat_runtime,unattended_enabled=True,
        typescript_toolchain=tools if os.environ.get('SKYRA_CODE_TEST_TYPESCRIPT')=='1' else None)
    from skyra_coding_service.attachments_api import install_attachments
    install_attachments(app, fixture.database)
    from skyra_coding_service.chat_dispatch import install_chat_dispatch
    chat_dispatcher=install_chat_dispatch(app,fixture.database,chat_runtime)
    postgres = None
    provider_code = os.environ.get('SKYRA_CODE_TEST_PROVIDER_CODE')
    catalogue_provider = None
    catalogue_calls = []
    normal_chat_calls = []
    if os.environ.get('SKYRA_CODE_TEST_POSTGRES') == '1':
        import re
        if not provider_code or not re.fullmatch(r'native_test_[0-9]+', provider_code):
            raise ValueError('Unique native PostgreSQL test identity required')
        from skyra_coding_service.postgres import Database, private_dsn
        from skyra_coding_service.provider_catalog import ProviderCatalogue,CreateProvider
        from skyra_coding_service.provider_catalog_api import install_provider_catalog
        from skyra_coding_service.credentials import CredentialVault
        from skyra_coding_service.model_catalog import ModelCatalogue
        postgres = Database(private_dsn(Path(os.environ['LOCALAPPDATA']) / 'SkyraTech/CodingAgent/Workbench'))
        vault = CredentialVault(postgres, protect)
        from uuid import uuid4
        catalogue_provider = ProviderCatalogue(postgres).mutate('owner',CreateProvider(provider_code='groq',display_name='Native test Groq',
            adapter_key='openai_chat_completions',base_url='https://api.groq.com/openai/v1',is_enabled=True,request_id=str(uuid4())))['provider']
        generated_key='native-fixture-'+uuid4().hex
        vault.store('owner',catalogue_provider['provider_id'],'GROQ_API_KEY_1',generated_key)
        models = ModelCatalogue(postgres,vault)
        models.refresh('owner',catalogue_provider,lambda u,h:{'data':[{'id':'openai/gpt-oss-20b','context_window':131072}]})
        metadata=json.loads((root/'fixture.json').read_text(encoding='utf-8'))
        metadata['catalogue_model_id']=models.list('owner')[0]['model_id']
        (root/'fixture.json').write_text(json.dumps(metadata),encoding='utf-8')
        from skyra_coding_service.model_bindings import BindingStore
        from skyra_coding_service.model_bindings_api import install_model_bindings
        def fixture_factory(provider,model,key,**settings):
            if key!=generated_key:raise ValueError('Wrong generated fixture credential')
            catalogue_calls.append({'provider':provider,'model':model})
            class Completion:
                def complete(self,system,context,schema):
                    if 'reply' in schema.get('properties',{}):
                        data=json.loads(context)
                        evidence=data.get('project_context',{})
                        results=data.get('investigation',{}).get('tool_results',[])
                        from skyra_file_skills import skill
                        if skill('file-understanding')['instructions'] not in system:raise ValueError('Missing shared skill')
                        normal_chat_calls.append({'provider':provider,'model':model,'shared_skill_verified':True,
                                                  'source_excerpt_count':len(evidence.get('source_excerpts',[])), 'tool_result_count':len(results),'history_records':len(data.get('history',[])),'context_bytes':len(context.encode())})
                        __import__('time').sleep(8 if os.environ.get('SKYRA_CODE_TEST_CONCURRENT')=='1' else 2)
                        if os.environ.get('SKYRA_CODE_TEST_NAMED_TABLE')=='1':
                            attachment='attachment:'+evidence['attachments'][0]['id']
                            if not results:return json.dumps(dict(action='read',path=attachment,query='',start_line=1,max_lines=16,reply='')),{}
                            result=results[-1]['result']
                            if len(results)==1:
                                table=result['workbook']['tables'][0]
                                if table['name']!='Orders1':raise ValueError('Missing named table discovery')
                                return json.dumps(dict(action='read',path=attachment,query='',start_line=1,max_lines=16,reply='',sheet_name=table['sheet_name'],cell_range=table['range'])),{}
                            if 'TABLE_SELECTED_EVIDENCE' not in result.get('content','') or result['workbook']['selection']['range']!='A1:B3':raise ValueError('Missing table cell evidence')
                            return json.dumps({'reply':'Native project chat works without a test profile. Orders1 is declared on Sales A1:B3. Reading that exact range verified TABLE_SELECTED_EVIDENCE; metadata alone was not treated as cell evidence.'}),{}
                        if os.environ.get('SKYRA_CODE_TEST_YAML_PATH')=='1':
                            if 'NATIVE_YAML_PRIVATE' in context:raise ValueError('Private YAML value leaked')
                            attachment='attachment:'+evidence['attachments'][0]['id'];scope={'document':2,'path':['services',1]}
                            if not results:return json.dumps(dict(action='search',path=attachment,query='NATIVE_YAML_EVIDENCE',start_line=1,max_lines=16,reply='',yaml_selection=scope)),{}
                            result=results[-1]['result']
                            if result.get('yaml_selection',{}).get('path')!=['services',1]:raise ValueError('Wrong YAML subtree')
                            if len(results)==1:return json.dumps(dict(action='read',path=attachment,query='',start_line=result['matches'][0]['extracted_line'],max_lines=16,reply='',yaml_selection=scope)),{}
                            content=result.get('content','')
                            if 'NATIVE_YAML_EVIDENCE' not in content or 'YAML document 2 /services/1/name' not in content or 'yes' not in content:raise ValueError('Missing exact YAML evidence')
                            return json.dumps({'reply':'Native project chat works without a test profile. The second YAML document contains NATIVE_YAML_EVIDENCE at services index 1; the enabled scalar remains yes without runtime construction.'}),{}
                        if os.environ.get('SKYRA_CODE_TEST_XML_PATH')=='1':
                            if 'NATIVE_XML_PRIVATE' in context:raise ValueError('Private XML value leaked')
                            attachment='attachment:'+evidence['attachments'][0]['id']
                            if not results:return json.dumps(dict(action='search',path=attachment,query='NATIVE_XML_EVIDENCE',start_line=1,max_lines=16,reply='',xml_path=[2])),{}
                            result=results[-1]['result']
                            if result.get('xml_selection',{}).get('path')!=[2]:raise ValueError('Wrong XML subtree')
                            if len(results)==1:return json.dumps(dict(action='read',path=attachment,query='',start_line=result['matches'][0]['extracted_line'],max_lines=16,reply='',xml_path=[2])),{}
                            content=result.get('content','')
                            if 'NATIVE_XML_EVIDENCE' not in content or '{urn:skyra:test}item' not in content or 'inside' not in content or 'after' not in content:raise ValueError('Missing exact XML evidence')
                            return json.dumps({'reply':'Native project chat works without a test profile. The second namespaced XML child contains NATIVE_XML_EVIDENCE, nested text and tail text. Only that subtree was examined.'}),{}
                        if os.environ.get('SKYRA_CODE_TEST_CSV_RECORDS')=='1':
                            if 'NATIVE_CSV_PRIVATE' in context:raise ValueError('Private CSV value leaked')
                            attachment='attachment:'+evidence['attachments'][0]['id']
                            scope={'start_record':2,'max_records':1,'columns':[1,2,3,4]}
                            if not results:return json.dumps(dict(action='search',path=attachment,query='NATIVE_CSV_EVIDENCE',start_line=1,max_lines=16,reply='',csv_selection=scope)),{}
                            result=results[-1]['result']
                            if result.get('csv_selection',{}).get('start_record')!=2:raise ValueError('Wrong CSV window')
                            if len(results)==1:return json.dumps(dict(action='read',path=attachment,query='',start_line=result['matches'][0]['extracted_line'],max_lines=16,reply='',csv_selection=scope)),{}
                            content=result.get('content','')
                            if 'NATIVE_CSV_EVIDENCE' not in content or 'source lines 3-4' not in content or '=D1*2' not in content:raise ValueError('Missing exact CSV evidence')
                            return json.dumps({'reply':'Native project chat works without a test profile. CSV record 2 spans source lines 3-4; the quoted multiline note and formula text were preserved. Sensitive column values remain redacted.'}),{}
                        if os.environ.get('SKYRA_CODE_TEST_JSON_POINTER')=='1':
                            if 'NATIVE_PRIVATE_CANARY' in context:raise ValueError('Private JSON value leaked')
                            attachment='attachment:'+evidence['attachments'][0]['id']
                            if not results:return json.dumps(dict(action='search',path=attachment,query='NATIVE_JSON_EVIDENCE',start_line=1,max_lines=16,reply='',json_pointer='/items')),{}
                            result=results[-1]['result']
                            if result.get('json_selection',{}).get('pointer')!='/items':raise ValueError('Wrong JSON scope')
                            if len(results)==1:return json.dumps(dict(action='read',path=attachment,query='',start_line=result['matches'][0]['extracted_line'],max_lines=16,reply='',json_pointer='/items')),{}
                            if '/items/1/name' not in result.get('content','') or 'NATIVE_JSON_EVIDENCE' not in result.get('content',''):raise ValueError('Missing exact JSON evidence')
                            return json.dumps({'reply':'Native project chat works without a test profile. /items/1/name contains NATIVE_JSON_EVIDENCE. Only the selected JSON subtree was examined.'}),{}
                        if os.environ.get('SKYRA_CODE_TEST_SHEET_RANGE')=='1':
                            attachment='attachment:'+evidence['attachments'][0]['id']
                            scope=dict(sheet_name='Sales',cell_range='A5000:C5001')
                            if not results:return json.dumps(dict(action='search',path=attachment,query='NATIVE_WORKSHEET_EVIDENCE',start_line=1,max_lines=16,reply='',**scope)),{}
                            result=results[-1]['result']
                            selected=result.get('workbook',{}).get('selection',{})
                            if selected.get('sheet_name')!='Sales' or selected.get('range')!='A5000:C5001':raise ValueError('Wrong worksheet range')
                            if len(results)==1:
                                return json.dumps(dict(action='read',path=attachment,query='',start_line=result['matches'][0]['extracted_line'],max_lines=16,reply='',**scope)),{}
                            content=result.get('content','')
                            if 'NATIVE_WORKSHEET_EVIDENCE' not in content or '=B5000*2' not in content or 'Overview only' in content:raise ValueError('Wrong spreadsheet evidence')
                            return json.dumps({'reply':'Native project chat works without a test profile. Sales A5000:C5001 contains two transactions and two formulas. Formula text was read without calculation; other cells are outside this evidence.'}),{}
                        if os.environ.get('SKYRA_CODE_TEST_PAGE_WINDOW')=='1':
                            attachment='attachment:'+evidence['attachments'][0]['id']
                            if not results:return json.dumps(dict(action='search',path=attachment,query='INVOICE 333',start_line=1,max_lines=16,reply='',start_page=3,max_pages=1)),{}
                            result=results[-1]['result']
                            if result.get('page_window',{}).get('pages_examined')!=[3]:raise ValueError('Wrong physical page was read')
                            if len(results)==1:
                                match=result['matches'][0]
                                if 'page 3' not in match.get('locator',''):raise ValueError('Wrong page search evidence')
                                return json.dumps(dict(action='read',path=attachment,query='',start_line=match['extracted_line'],max_lines=16,reply='',start_page=3,max_pages=1)),{}
                            if 'SKYRA PAGE 3 INVOICE 333' not in result.get('content','') or 'INVOICE 111' in result.get('content',''):raise ValueError('Wrong page OCR evidence')
                            return json.dumps({'reply':'Native project chat works without a test profile. On physical PDF page 3, local OCR recognized invoice 333. Other pages were outside this selected evidence.'}),{}
                        if os.environ.get('SKYRA_CODE_TEST_SCANNED_PDF')=='1':
                            attachment='attachment:'+evidence['attachments'][0]['id']
                            if not results:return json.dumps(dict(action='search',path=attachment,query='INVOICE 142',start_line=1,max_lines=16,reply='')),{}
                            if len(results)==1:
                                matches=results[-1]['result'].get('matches',[])
                                if not matches or 'page 1' not in matches[0].get('locator',''):raise ValueError('Missing actual scanned search evidence')
                                return json.dumps(dict(action='read',path=attachment,query='',start_line=matches[0]['extracted_line'],max_lines=16,reply='')),{}
                            if 'SKYRA SCANNED INVOICE 142' not in results[-1]['result'].get('content',''):raise ValueError('Missing scanned read evidence')
                            return json.dumps({'reply':'Native project chat works without a test profile. Local OCR recognized invoice 142 on page 1; OCR can make mistakes.'}),{}
                        if 'action' in schema.get('properties',{}) and not results:
                            return json.dumps({'action':'read','path':('attachment:'+evidence['attachments'][0]['id']) if evidence.get('attachments') else ('src/math.ts' if os.environ.get('SKYRA_CODE_TEST_TYPESCRIPT')=='1' else 'app.py'),'query':'','start_line':1,'max_lines':16,'reply':''}),{'input_tokens':80,'output_tokens':25,'total_tokens':105}
                        if 'action' in schema.get('properties',{}) and ('SKYRA TEST INVOICE 142' if os.environ.get('SKYRA_CODE_TEST_IMAGES')=='1' else 'NATIVE_ATTACHMENT_EVIDENCE' if evidence.get('attachments') else 'return 41') not in results[-1]['result'].get('content',''):
                            raise ValueError('Missing actual model-selected read evidence')
                        return json.dumps({'reply':'Native project chat works without a test profile. Local project inspection evidence was supplied.'}),{'input_tokens':80,'output_tokens':25,'total_tokens':105}
                    return fixture.provider.complete(system,context,schema)
            return Completion()
        install_provider_catalog(app, ProviderCatalogue(postgres), vault, models)
        install_model_bindings(app,BindingStore(postgres),vault,fixture.runtime,fixture.database,fixture_factory,chat_runtime=chat_runtime)
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=args.port,
        log_level='error', access_log=False))
    def shutdown():
        sys.stdin.readline()
        server.should_exit = True
    threading.Thread(target=shutdown, daemon=True).start()
    worker.start()
    try: server.run()
    finally:
        chat_dispatcher.close();chat_dispatcher.executor.shutdown(wait=True,cancel_futures=True)
        stop.set(); worker.join(15)
        if postgres is not None:
            with postgres.transaction() as db:
                if catalogue_provider:
                    db.execute('''DELETE FROM skyra_code.coding_model_bindings WHERE model_id IN
                        (SELECT model_id FROM skyra_code.provider_models WHERE provider_id=%s)''',(catalogue_provider['provider_id'],))
                    for table in ('provider_models','provider_credentials'):
                        db.execute('DELETE FROM skyra_code.'+table+' WHERE provider_id=%s',(catalogue_provider['provider_id'],))
                    db.execute('DELETE FROM skyra_code.model_providers WHERE provider_id=%s',(catalogue_provider['provider_id'],))
                db.execute('DELETE FROM skyra_code.model_providers WHERE owner_actor=%s AND provider_code=%s',
                           ('owner', provider_code))
        (root / 'fixture-result.json').write_text(json.dumps(dict(provider_calls=fixture.provider.calls,catalogue_calls=catalogue_calls,normal_chat_calls=normal_chat_calls,
            chat_assistant_messages=fixture.core.db.execute("SELECT count(*) FROM messages WHERE role='assistant' AND conversation IN (SELECT conversation FROM model_turns)").fetchone()[0],
            chat_turns=[dict(row) for row in fixture.core.db.execute("SELECT state,count(*) AS count FROM model_turns GROUP BY state")],
            activations=[dict(row) for row in fixture.core.db.execute('SELECT project,request_id,state FROM coding_source_activations')],
            source_preparations=[dict(row) for row in fixture.core.db.execute('SELECT project,state FROM coding_source_preparations')],
            connections=[dict(row) for row in fixture.core.db.execute('SELECT id,total_calls,reserved_calls,state,request_id FROM coding_connections')],
            onboarded_workspaces=[dict(row) for row in fixture.core.db.execute('SELECT p.name,p.mode,p.resources,w.directory FROM coding_workspaces w JOIN projects p ON p.id=w.project')],
            worker_errors=worker_errors, worker_stopped=not worker.is_alive(),
            jobs=[dict(row) for row in fixture.core.db.execute('SELECT project,state,phase,steps,summary FROM build_jobs')],
            approvals=[dict(row) for row in fixture.core.db.execute('SELECT state,count(*) AS count FROM approvals GROUP BY state')])), encoding='utf-8')
        fixture.tearDown()


if __name__ == '__main__': main()

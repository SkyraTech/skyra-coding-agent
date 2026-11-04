"""Canonical project/attachment XLSX selection using scripted providers only."""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
import test_project_chat as fixture
from skyra_coding_service.attachments import AttachmentStore
from skyra_coding_service.project_chat import ProjectConversation
from skyra_coding_service.investigation import decision

def action(kind,path,**extra):return dict(action=kind,path=path,query='',start_line=1,max_lines=16,reply='',**extra)

class SpreadsheetInvestigationTests(unittest.TestCase):
    setUp=fixture.ChatTests.setUp
    tearDown=fixture.ChatTests.tearDown
    def data(self):
        python=Path(__file__).resolve().parents[1]/'.runtime/document-reader-env/Scripts/python.exe'
        if not python.is_file():self.skipTest('Document runtime unavailable')
        raw=subprocess.check_output([str(python),'-I','-c','import sys;sys.path.insert(0,sys.argv[1]);from test_spreadsheet_ranges import workbook_bytes;sys.stdout.buffer.write(workbook_bytes())',str(Path(__file__).parent)],timeout=15)
        return python,raw
    def test_project_ranges_on_same_file_are_distinct_tool_requests(self):
        python,raw=self.data();(self.folder/'sales.xlsx').write_bytes(raw);test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                data=json.loads(context);self.calls.append(data);results=data['investigation']['tool_results']
                if not results:return json.dumps(action('read','sales.xlsx',sheet_name='Sales',cell_range='A5000:C5001')),{}
                if len(results)==1:
                    test.assertIn('=B5000*2',results[-1]['result']['content']);test.assertEqual(2,results[-1]['result']['workbook']['selection']['formula_cells'])
                    return json.dumps(action('read','sales.xlsx',sheet_name='Sales',cell_range='A6000')),{}
                test.assertIn('different later range',results[-1]['result']['content'])
                return json.dumps({'reply':'Verified both requested Sales ranges; formulas remain unevaluated.'}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider})
        with patch.dict(os.environ,{'SKYRA_FILE_READER_PYTHON':str(python)}):
            turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Inspect the later Sales rows',request_id='range-source')
            self.assertEqual('completed',runtime.generate(self.core,'owner',turn)['state'])
        self.assertEqual(3,len(provider.calls));self.assertEqual(raw,(self.folder/'sales.xlsx').read_bytes())
    def test_attached_range_search_then_read_keeps_scope(self):
        python,raw=self.data();store=AttachmentStore(self.core)
        row=store.begin('owner',self.session,'sales.xlsx',len(raw),hashlib.sha256(raw).hexdigest(),'2'*32)
        for offset in range(0,len(raw),32768):row=store.chunk('owner',self.session,row['attachment_id'],offset,base64.b64encode(raw[offset:offset+32768]).decode())
        path='attachment:'+row['attachment_id'];test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                data=json.loads(context);self.calls.append(data);results=data['investigation']['tool_results']
                if not results:
                    value=action('search',path,sheet_name='Sales',cell_range='A5000:C5001');value['query']='second transaction';return json.dumps(value),{}
                if len(results)==1:
                    match=results[-1]['result']['matches'][0];test.assertEqual(path,match['path'])
                    value=action('read',path,sheet_name='Sales',cell_range='A5000:C5001');value['start_line']=match['extracted_line'];return json.dumps(value),{}
                test.assertIn('cell A5001: second transaction',results[-1]['result']['content'])
                test.assertNotIn('Overview only',results[-1]['result']['content'])
                return json.dumps({'reply':'The attachment Sales!A5001 contains the second transaction.'}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider})
        with patch.dict(os.environ,{'SKYRA_FILE_READER_PYTHON':str(python)}):
            turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Find the second transaction',request_id='range-attachment',attachment_ids=[row['attachment_id']])
            self.assertEqual('completed',runtime.generate(self.core,'owner',turn)['state'])
        self.assertEqual(3,len(provider.calls))
    def test_default_range_is_canonical_and_malformed_scopes_fail(self):
        normalized=decision(json.dumps(action('read','sales.xlsx',sheet_name='Sales')))
        self.assertEqual('A1:T25',normalized['cell_range'])
        for extra in ({'cell_range':'A1'},{'sheet_name':None},{'sheet_name':'Sales','cell_range':None},{'sheet_name':'Sales','cell_range':'A:A'},{'sheet_name':'Sales','start_page':1,'max_pages':1}):
            with self.subTest(extra=extra),self.assertRaises(ValueError):decision(json.dumps(action('read','sales.xlsx',**extra)))
        with self.assertRaises(ValueError):decision(json.dumps(action('history','',sheet_name='Sales')))

if __name__=='__main__':unittest.main()

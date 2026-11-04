"""Normal chat selects PDF windows; no online provider or client files."""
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

def action(kind,path,**extra):
    return dict(action=kind,path=path,query='',start_line=1,max_lines=16,reply='',**extra)

class PdfInvestigationTests(unittest.TestCase):
    setUp=fixture.ChatTests.setUp
    tearDown=fixture.ChatTests.tearDown
    def data(self):
        python=Path(__file__).resolve().parents[1]/'.runtime/document-reader-env/Scripts/python.exe'
        if not python.is_file():self.skipTest('Isolated document runtime unavailable')
        raw=subprocess.check_output([str(python),'-I','-c','import sys;sys.path.insert(0,sys.argv[1]);from test_pdf_windows import page_pdf;sys.stdout.buffer.write(page_pdf())',str(Path(__file__).parent)],timeout=15)
        return python,raw
    def test_same_project_file_different_windows_are_not_repeated_requests(self):
        python,raw=self.data();(self.folder/'source.pdf').write_bytes(raw);test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                data=json.loads(context);self.calls.append(data);results=data['investigation']['tool_results']
                if not results:return json.dumps(action('read','source.pdf',start_page=3,max_pages=1)),{}
                if len(results)==1:
                    test.assertIn('Page 3 evidence',results[-1]['result']['content'])
                    return json.dumps(action('read','source.pdf',start_page=4,max_pages=1)),{}
                test.assertIn('Page 4 evidence',results[-1]['result']['content'])
                return json.dumps({'reply':'Verified page 3 and page 4 independently.'}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider})
        with patch.dict(os.environ,{'SKYRA_FILE_READER_PYTHON':str(python)}):
            turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Compare PDF pages 3 and 4',request_id='windows')
            self.assertEqual('completed',runtime.generate(self.core,'owner',turn)['state'])
        self.assertEqual(3,len(provider.calls))
        records=[json.loads(m['content']) for m in self.core.messages('owner',self.session) if m['role']=='tool']
        self.assertEqual([3,4],[r['start_page'] for r in records if r.get('kind')=='coding.investigation_result'])
    def test_attached_pdf_search_hit_is_read_using_the_same_window(self):
        python,raw=self.data();store=AttachmentStore(self.core)
        row=store.begin('owner',self.session,'source.pdf',len(raw),hashlib.sha256(raw).hexdigest(),'1'*32)
        for offset in range(0,len(raw),32768):row=store.chunk('owner',self.session,row['attachment_id'],offset,base64.b64encode(raw[offset:offset+32768]).decode())
        path='attachment:'+row['attachment_id'];test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                data=json.loads(context);self.calls.append(data);results=data['investigation']['tool_results']
                if not results:
                    value=action('search',path,start_page=3,max_pages=2);value['query']='Page 4';return json.dumps(value),{}
                if len(results)==1:
                    match=results[-1]['result']['matches'][0];test.assertEqual(path,match['path'])
                    value=action('read',path,start_page=3,max_pages=2);value['start_line']=match['extracted_line'];return json.dumps(value),{}
                test.assertIn('Page 4 evidence',results[-1]['result']['content'])
                return json.dumps({'reply':'The attached PDF page 4 contains the matching evidence.'}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider})
        with patch.dict(os.environ,{'SKYRA_FILE_READER_PYTHON':str(python)}):
            turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Find evidence on later PDF pages',request_id='attachment-window',attachment_ids=[row['attachment_id']])
            self.assertEqual('completed',runtime.generate(self.core,'owner',turn)['state'])
        self.assertEqual(3,len(provider.calls))
    def test_invalid_page_decisions_are_rejected(self):
        for extra in ({'start_page':3},{'max_pages':1},{'start_page':None,'max_pages':None},{'start_page':False,'max_pages':1},{'start_page':3,'max_pages':3}):
            with self.subTest(extra=extra),self.assertRaises(ValueError):decision(json.dumps(action('read','source.pdf',**extra)))
        with self.assertRaises(ValueError):decision(json.dumps(action('list','',start_page=1,max_pages=1)))
        self.assertNotIn('start_page',decision(json.dumps(action('read','source.pdf'))))

if __name__=='__main__':unittest.main()

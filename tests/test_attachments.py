"""One-table attachment slice: real bytes, recovery, scope, HTTP and investigation."""
import base64
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import test_project_chat as fixture
from skyra_coding_service.attachments import AttachmentStore
from skyra_coding_service.project_chat import ProjectConversation
from jarvis_core import Core,Denied,Conflict
from skyra_file_skills import FileReadError

class AttachmentTests(unittest.TestCase):
    setUp=fixture.ChatTests.setUp
    tearDown=fixture.ChatTests.tearDown
    def begin(self,data=b'hello',name='notes.txt',request='1'*32):
        return AttachmentStore(self.core).begin('owner',self.session,name,len(data),hashlib.sha256(data).hexdigest(),request)
    def upload(self,data=b'hello',name='notes.txt',request='1'*32):
        store=AttachmentStore(self.core);row=self.begin(data,name,request)
        for offset in range(0,len(data),32768):row=store.chunk('owner',self.session,row['attachment_id'],offset,base64.b64encode(data[offset:offset+32768]).decode())
        return row
    def test_large_unicode_text_preserved_exactly_and_not_in_database(self):
        data=('requirements \u4e16\u754c\r\n'*7000).encode();row=self.upload(data)
        self.assertEqual('ready',row['state']);self.assertEqual(data,AttachmentStore(self.core).read_bytes('owner',self.session,row['attachment_id']))
        self.assertNotIn('requirements',str(dict(self.core.db.execute('SELECT * FROM chat_attachments').fetchone())))
        self.assertFalse((self.folder/'attachments').exists())
    def test_begin_and_chunk_replay_are_idempotent(self):
        row=self.upload();again=self.begin();self.assertEqual(row,again)
        self.assertEqual(row,AttachmentStore(self.core).chunk('owner',self.session,row['attachment_id'],0,base64.b64encode(b'hello').decode()))
        with self.assertRaises(Conflict):self.begin(b'changed')
    def test_foreign_chat_and_owner_cannot_access_attachment(self):
        row=self.upload();other=self.core.create_conversation('owner',self.project);store=AttachmentStore(self.core)
        with self.assertRaises(Denied):store.read_bytes('owner',other,row['attachment_id'])
        with self.assertRaises(Denied):store.get('other',self.session,row['attachment_id'])
    def test_hash_mismatch_and_binary_fail_closed(self):
        store=AttachmentStore(self.core);row=self.begin(b'hello')
        result=store.chunk('owner',self.session,row['attachment_id'],0,base64.b64encode(b'wrong').decode())
        self.assertEqual('failed',result['state'])
        with self.assertRaises(FileReadError):store.read_bytes('owner',self.session,row['attachment_id'])
        self.assertEqual('failed',self.upload(b'a\x00b',request='2'*32)['state'])
        self.assertEqual('failed',self.upload(b'%PDF-1.7 printable document',request='3'*32)['state'])
    def test_tampered_ready_bytes_are_not_read(self):
        row=self.upload();store=AttachmentStore(self.core)
        (store._folder('owner',self.session)/(row['attachment_id']+'.txt')).write_bytes(b'other')
        with self.assertRaises(FileReadError):store.read_text('owner',self.session,row['attachment_id'])
    def test_invalid_names_types_and_chunks(self):
        for name in ['../file.txt','file.doc','.env','passwords.txt','file.txt:stream']:
            with self.subTest(name=name),self.assertRaises(ValueError):self.begin(name=name)
        row=self.begin();store=AttachmentStore(self.core)
        for offset,data in [(1,'aGVsbG8='),(False,'aGVsbG8='),(0,'!!!'),(0,'')]:
            with self.subTest(offset=offset,data=data),self.assertRaises((ValueError,Conflict)):store.chunk('owner',self.session,row['attachment_id'],offset,data)
        with self.assertRaises(ValueError):store.manifest('owner',self.session,[{}])
    def test_uncommitted_file_tail_is_reconciled_without_duplicate_bytes(self):
        data=b'x'*40000;row=self.begin(data);store=AttachmentStore(self.core)
        folder=store._folder('owner',self.session);(folder/(row['attachment_id']+'.txt')).write_bytes(b'uncommitted tail')
        first=store.chunk('owner',self.session,row['attachment_id'],0,base64.b64encode(data[:32768]).decode())
        self.assertEqual(32768,first['received_bytes'])
        final=store.chunk('owner',self.session,row['attachment_id'],32768,base64.b64encode(data[32768:]).decode())
        self.assertEqual('ready',final['state']);self.assertEqual(data,store.read_bytes('owner',self.session,row['attachment_id']))
    def test_model_selects_attached_text_and_request_identity_binds_ids(self):
        row=self.upload(b'renewal retention is fourteen days\n');attachment=row['attachment_id'];test=self
        class AttachedProvider(fixture.Provider):
            def complete(self,system,context,schema):
                data=json.loads(context);self.calls.append(data)
                if not data['investigation']['tool_results']:
                    return json.dumps(dict(action='read',path='attachment:'+attachment,query='',start_line=1,max_lines=16,reply='')),{}
                test.assertIn('fourteen',data['investigation']['tool_results'][0]['result']['content'])
                return json.dumps({'reply':'The attachment states fourteen days.'}),{}
        provider=AttachedProvider(self.project);runtime=ProjectConversation({'catalogue_test':provider})
        args=dict(provider='catalogue_test',mode='chat',content='Explain my attachment',request_id='attach',attachment_ids=[attachment])
        turn=runtime.create(self.core,'owner',self.session,**args)
        self.assertEqual(turn,runtime.create(self.core,'owner',self.session,**args))
        with self.assertRaises(Conflict):runtime.create(self.core,'owner',self.session,**{**args,'attachment_ids':[]})
        self.assertEqual('completed',runtime.generate(self.core,'owner',turn)['state']);self.assertEqual(2,len(provider.calls))
        self.assertTrue(any('coding.attachments' in m['content'] for m in self.core.messages('owner',self.session)))
    def test_document_upload_is_read_by_model_through_normal_chat(self):
        import io,zipfile,os
        from unittest.mock import patch
        python=Path(__file__).resolve().parents[1]/'.runtime/document-reader-env/Scripts/python.exe'
        if not python.is_file():self.skipTest('Isolated document runtime not installed')
        output=io.BytesIO()
        with zipfile.ZipFile(output,'w') as archive:
            archive.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
            archive.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
            archive.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Synthetic contract retention is fourteen days</w:t></w:r></w:p></w:body></w:document>')
        row=self.upload(output.getvalue(),'contract.docx');self.assertEqual('ready',row['state']);attachment=row['attachment_id'];test=self
        class DocumentProvider(fixture.Provider):
            def complete(self,system,context,schema):
                data=json.loads(context);self.calls.append(data)
                if not data['investigation']['tool_results']:
                    return json.dumps(dict(action='read',path='attachment:'+attachment,query='',start_line=1,max_lines=16,reply='')),{}
                result=data['investigation']['tool_results'][0]['result']
                test.assertIn('fourteen days',result['content']);test.assertIn('body block',result['units'][0]['locator'])
                return json.dumps({'reply':'The contract states fourteen days (body block 1).'}),{}
        provider=DocumentProvider(self.project);runtime=ProjectConversation({'catalogue_test':provider})
        with patch.dict(os.environ,{'SKYRA_FILE_READER_PYTHON':str(python)}):
            turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Explain the contract',request_id='document',attachment_ids=[attachment])
            self.assertEqual('completed',runtime.generate(self.core,'owner',turn)['state'])
        self.assertEqual(2,len(provider.calls))

    def test_image_attachment_is_read_with_real_local_ocr_in_chat(self):
        import os,subprocess
        from unittest.mock import patch
        python=Path(__file__).resolve().parents[1]/'.runtime/document-reader-env/Scripts/python.exe'
        ocr=Path('C:/Program Files/Tesseract-OCR/tesseract.exe')
        if not python.is_file() or not ocr.is_file():self.skipTest('Local OCR runtime unavailable')
        source=Path(__file__).resolve().parent
        data=subprocess.run([str(python),'-I','-c',"import sys;sys.path.insert(0,sys.argv[1]);from test_image_ocr import image;sys.stdout.buffer.write(image())",str(source)],capture_output=True,check=True,timeout=10).stdout
        row=self.upload(data,'screenshot.png');self.assertEqual('ready',row['state']);attachment=row['attachment_id'];test=self
        class ImageProvider(fixture.Provider):
            def complete(self,system,context,schema):
                data=json.loads(context);self.calls.append(data)
                if not data['investigation']['tool_results']:
                    return json.dumps(dict(action='read',path='attachment:'+attachment,query='',start_line=1,max_lines=16,reply='')),{}
                result=data['investigation']['tool_results'][0]['result']
                test.assertIn('SKYRA TEST INVOICE 142',result['content']);test.assertIn('pixels',result['units'][0]['locator'])
                test.assertTrue(any('may contain errors' in warning for warning in result['warnings']))
                return json.dumps({'reply':'OCR recognized invoice 142; verify the image before relying on the number.'}),{}
        provider=ImageProvider(self.project);runtime=ProjectConversation({'catalogue_test':provider})
        with patch.dict(os.environ,{'SKYRA_FILE_READER_PYTHON':str(python),'SKYRA_OCR_EXECUTABLE':str(ocr)}):
            turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Read screenshot text',request_id='image',attachment_ids=[attachment])
            self.assertEqual('completed',runtime.generate(self.core,'owner',turn)['state'])
        self.assertEqual(2,len(provider.calls))

    def test_upgrade_from_twenty_preserves_history_and_creates_only_one_table(self):
        self.core.append_message('owner',self.session,'user','retained','retained')
        before={row[0] for row in self.core.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.core.db.execute('DROP TABLE chat_attachments');self.core.db.execute('PRAGMA user_version=20');self.core.close()
        self.core=Core(self.root/'core.sqlite3')
        after={row[0] for row in self.core.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertEqual(before,after);self.assertEqual(21,self.core.db.execute('PRAGMA user_version').fetchone()[0])
        self.assertEqual('retained',self.core.messages('owner',self.session)[0]['content'])
    def test_remove_unused_attachment_is_idempotent_but_saved_history_is_protected(self):
        row=self.upload();store=AttachmentStore(self.core);folder=store._folder('owner',self.session)
        self.assertEqual('removed',store.remove('owner',self.session,row['attachment_id'])['state'])
        self.assertFalse((folder/(row['attachment_id']+'.txt')).exists())
        self.assertEqual('removed',store.remove('owner',self.session,row['attachment_id'])['state'])
        ready=self.upload(b'history',request='2'*32)
        self.runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Read attachment',request_id='used',attachment_ids=[ready['attachment_id']])
        with self.assertRaises(Conflict):store.remove('owner',self.session,ready['attachment_id'])
        self.assertEqual(b'history',store.read_bytes('owner',self.session,ready['attachment_id']))
    def test_followup_retains_prior_attached_files_but_not_unsent_uploads(self):
        first=self.upload(b'first');unused=self.upload(b'not sent',request='3'*32)
        one=self.runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Read file',request_id='one',attachment_ids=[first['attachment_id']])
        self.runtime.generate(self.core,'owner',one)
        follow=self.runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Explain it again',request_id='two')
        manifest=self.core.model_turn('owner',follow)['context']['project_context']['attachments']
        self.assertEqual([first['attachment_id']],[item['id'] for item in manifest])
        self.assertNotIn(unused['attachment_id'],json.dumps(manifest))
    def test_attachment_search_is_bounded_and_reports_truncation(self):
        row=self.upload(b'needle\n'*60000);attachment=row['attachment_id'];test=self
        class SearchProvider(fixture.Provider):
            def complete(self,system,context,schema):
                data=json.loads(context);self.calls.append(data);results=data['investigation']['tool_results']
                if not results:return json.dumps(dict(action='search',path='attachment:'+attachment,query='needle',start_line=1,max_lines=16,reply='')),{}
                test.assertEqual(12,len(results[0]['result']['matches']));test.assertTrue(results[0]['result']['truncated'])
                return json.dumps({'reply':'The search was bounded.'}),{}
        runtime=ProjectConversation({'catalogue_test':SearchProvider(self.project)})
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Search my file',request_id='search',attachment_ids=[attachment])
        self.assertEqual('completed',runtime.generate(self.core,'owner',turn)['state'])
    def test_storage_failure_keeps_upload_offset_recoverable(self):
        row=self.begin();store=AttachmentStore(self.core);original=Path.open
        def failing(path,*args,**kwargs):
            if args and args[0]=='x+b':raise OSError('PRIVATE disk diagnostics')
            return original(path,*args,**kwargs)
        with patch.object(Path,'open',failing),self.assertRaises(OSError):store.chunk('owner',self.session,row['attachment_id'],0,'aGVsbG8=')
        self.assertEqual(0,store.get('owner',self.session,row['attachment_id'])['received_bytes'])
        self.assertEqual('ready',store.chunk('owner',self.session,row['attachment_id'],0,'aGVsbG8=')['state'])
    def test_controller_http_upload(self):
        from fastapi.testclient import TestClient
        from jarvis_core.api import create_app,Credential
        from skyra_coding_service.attachments_api import install_attachments
        token='owner-token'.ljust(40,'_');credential=Credential(hashlib.sha256(token.encode()).hexdigest(),'owner','controller',frozenset())
        app=create_app(self.root/'core.sqlite3',[credential],conversation_runtime=self.runtime);install_attachments(app,self.root/'core.sqlite3')
        with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
            url='/v1/conversations/'+self.session+'/attachments';headers={'Authorization':'Bearer '+token};payload={'name':'notes.txt','size':5,'sha256':hashlib.sha256(b'hello').hexdigest(),'request_id':'f'*32}
            self.assertEqual(401,client.post(url,json=payload).status_code)
            response=client.post(url,headers=headers,json=payload);self.assertEqual(200,response.status_code,response.text)
            a=response.json()['attachment']['attachment_id'];chunk=client.post(url+'/'+a+'/chunks',headers=headers,json={'offset':0,'data':'aGVsbG8='})
            self.assertEqual('ready',chunk.json()['attachment']['state'])
            self.assertEqual(200,client.get(url+'/'+a,headers=headers).status_code)

if __name__=='__main__':unittest.main()

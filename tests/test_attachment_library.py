"""Owned attachment catalogue and bounded original-byte export."""
import base64
import hashlib
import unittest
import test_attachments as attachment_fixture
from skyra_coding_service.attachments import AttachmentStore
from jarvis_core import Denied
from skyra_file_skills import FileReadError


class LibraryTests(unittest.TestCase):
    setUp=attachment_fixture.AttachmentTests.setUp
    tearDown=attachment_fixture.AttachmentTests.tearDown
    upload=attachment_fixture.AttachmentTests.upload
    begin=attachment_fixture.AttachmentTests.begin
    def test_catalogue_pages_are_bounded_stable_and_owned(self):
        ids=[]
        for index in range(4):ids.append(self.upload(name=f'file{index}.txt',request=f'{index+1:032x}')['attachment_id'])
        store=AttachmentStore(self.core);first=store.catalog('owner',self.session,limit=2)
        second=store.catalog('owner',self.session,before=first['next_before'],limit=2)
        self.assertTrue(first['has_more']);self.assertFalse(second['has_more'])
        self.assertEqual(list(reversed(ids)),[row['attachment_id'] for row in first['items']+second['items']])
        self.assertFalse(first['items'][0]['referenced']);self.assertNotIn('path',first['items'][0])
        with self.assertRaises(Denied):store.catalog('other',self.session)
    def test_chunk_export_preserves_exact_bytes_and_stops_at_eof(self):
        data=('requirements \u4e16\u754c\r\n'*5000).encode();row=self.upload(data);store=AttachmentStore(self.core)
        received=bytearray();offset=0
        while offset<len(data):
            chunk=store.content_chunk('owner',self.session,row['attachment_id'],offset)
            self.assertEqual(hashlib.sha256(data).hexdigest(),chunk['sha256'])
            received.extend(base64.b64decode(chunk['data']));offset=chunk['next_offset']
        self.assertTrue(chunk['complete']);self.assertEqual(data,bytes(received))
        self.assertEqual('',store.content_chunk('owner',self.session,row['attachment_id'],len(data))['data'])
    def test_foreign_chat_tampering_and_removed_content_fail_closed(self):
        row=self.upload();store=AttachmentStore(self.core);other=self.core.create_conversation('owner',self.project)
        with self.assertRaises(Denied):store.content_chunk('owner',other,row['attachment_id'])
        store.remove('owner',self.session,row['attachment_id'])
        self.assertEqual([],store.catalog('owner',self.session)['items'])
        with self.assertRaises(FileReadError):store.content_chunk('owner',self.session,row['attachment_id'])
    def test_export_does_not_admit_model_turns_or_mutate_history(self):
        row=self.upload();store=AttachmentStore(self.core)
        before=self.core.db.execute('SELECT count(*) FROM messages').fetchone()[0]
        store.catalog('owner',self.session);store.content_chunk('owner',self.session,row['attachment_id'])
        self.assertEqual(before,self.core.db.execute('SELECT count(*) FROM messages').fetchone()[0])
        self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM model_turns').fetchone()[0])
    def test_invalid_page_and_chunk_bounds_fail(self):
        row=self.upload();store=AttachmentStore(self.core)
        for before,limit in ((-1,20),(True,20),(0,51),(0,0)):
            with self.assertRaises(ValueError):store.catalog('owner',self.session,before,limit)
        for offset,limit in ((-1,32768),(True,1),(0,32769),(6,1)):
            with self.assertRaises(ValueError):store.content_chunk('owner',self.session,row['attachment_id'],offset,limit)

    def test_http_catalogue_and_download_require_controller_and_bounds(self):
        from fastapi.testclient import TestClient
        from jarvis_core.api import create_app,Credential
        from skyra_coding_service.attachments_api import install_attachments
        row=self.upload();token='library-token'.ljust(40,'_')
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),'owner','controller',frozenset())
        app=create_app(self.root/'core.sqlite3',[credential],conversation_runtime=self.runtime);install_attachments(app,self.root/'core.sqlite3')
        headers={'Authorization':'Bearer '+token};url='/v1/conversations/'+self.session+'/attachments'
        with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
            self.assertEqual(401,client.get(url).status_code)
            response=client.get(url+'?before=0&limit=20',headers=headers)
            self.assertEqual(200,response.status_code,response.text);self.assertEqual(row['attachment_id'],response.json()['items'][0]['attachment_id'])
            response=client.get(url+'/'+row['attachment_id']+'/content?offset=0&limit=32768',headers=headers)
            self.assertEqual(200,response.status_code,response.text);self.assertEqual(b'hello',base64.b64decode(response.json()['data']))
            self.assertEqual(422,client.get(url+'?limit=51',headers=headers).status_code)
            self.assertEqual(422,client.get(url+'/'+row['attachment_id']+'/content?offset=-1',headers=headers).status_code)


if __name__=='__main__':unittest.main()

"""Reviewed stale-upload cleanup: no automatic purge or history deletion."""
import base64
import hashlib
import json
import os
import time
import unittest
from unittest.mock import patch
import test_attachments as fixture
from jarvis_core import Conflict,Denied
from skyra_coding_service.attachments import AttachmentStore
from skyra_coding_service.attachment_cleanup import AttachmentCleanup,MIN_AGE


class CleanupTests(unittest.TestCase):
    setUp=fixture.AttachmentTests.setUp
    tearDown=fixture.AttachmentTests.tearDown
    begin=fixture.AttachmentTests.begin
    upload=fixture.AttachmentTests.upload

    def stale(self,row):
        old=time.time()-MIN_AGE-3600
        with self.core.transaction():self.core.db.execute('UPDATE chat_attachments SET created_at=? WHERE attachment_id=?',(old,row['attachment_id']))
        path=AttachmentStore(self.core)._folder('owner',self.session)/(row['attachment_id']+'.txt')
        if path.exists():os.utime(path,(old,old))
        return path

    def apply(self,review):
        return AttachmentCleanup(self.core).apply('owner',self.session,review['before'],[r['attachment_id'] for r in review['items']],review['sha256'])

    def test_preview_is_read_only_and_apply_removes_only_reviewed_stale_partial(self):
        row=self.begin(b'hello');store=AttachmentStore(self.core)
        store.chunk('owner',self.session,row['attachment_id'],0,base64.b64encode(b'he').decode())
        path=self.stale(row);ready=self.upload(request='2'*32);ready_path=self.stale(ready)
        recent=self.begin(request='3'*32);review=AttachmentCleanup(self.core).preview('owner',self.session)
        self.assertEqual([row['attachment_id']],[r['attachment_id'] for r in review['items']]);self.assertTrue(path.exists())
        result=self.apply(review);self.assertEqual([row['attachment_id']],result['removed']);self.assertFalse(path.exists());self.assertTrue(ready_path.exists())
        self.assertEqual('uploading',store.get('owner',self.session,recent['attachment_id'])['state'])
        self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM model_turns').fetchone()[0])

    def test_recent_file_write_and_changed_review_are_protected(self):
        row=self.begin(b'hello');store=AttachmentStore(self.core);store.chunk('owner',self.session,row['attachment_id'],0,base64.b64encode(b'he').decode());path=self.stale(row)
        review=AttachmentCleanup(self.core).preview('owner',self.session)
        store.chunk('owner',self.session,row['attachment_id'],2,base64.b64encode(b'l').decode())
        with self.assertRaises(Conflict):self.apply(review)
        self.assertTrue(path.exists());self.assertEqual([],AttachmentCleanup(self.core).preview('owner',self.session)['items'])

    def test_canonical_reference_protects_even_failed_attachment(self):
        row=self.upload();self.runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Read',request_id='read',attachment_ids=[row['attachment_id']])
        with self.core.transaction():self.core.db.execute("UPDATE chat_attachments SET state='failed' WHERE attachment_id=?",(row['attachment_id'],))
        path=self.stale(row);self.assertEqual([],AttachmentCleanup(self.core).preview('owner',self.session)['items']);self.assertTrue(path.exists())

    def test_foreign_scope_bad_cutoff_and_forged_digest_fail_without_deletion(self):
        row=self.begin();self.stale(row);cleanup=AttachmentCleanup(self.core);review=cleanup.preview('owner',self.session)
        with self.assertRaises(Denied):cleanup.preview('other',self.session)
        with self.assertRaises(ValueError):cleanup.apply('owner',self.session,time.time(),[row['attachment_id']],review['sha256'])
        with self.assertRaises(Conflict):cleanup.apply('owner',self.session,review['before'],[row['attachment_id']],'0'*64)
        self.assertEqual('uploading',AttachmentStore(self.core).get('owner',self.session,row['attachment_id'])['state'])

    def test_reference_added_after_preview_invalidates_cleanup(self):
        row=self.begin();self.stale(row);review=AttachmentCleanup(self.core).preview('owner',self.session)
        turn=self.runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Synthetic history',request_id='history')
        with self.core.transaction():self.core.db.execute("UPDATE model_turns SET context=json_set(context,'$.project_context.attachments',json(?)) WHERE id=?",(json.dumps([{'id':row['attachment_id']}]),turn))
        with self.assertRaises(Conflict):self.apply(review)
        self.assertEqual('uploading',AttachmentStore(self.core).get('owner',self.session,row['attachment_id'])['state'])

    def test_failed_unlink_retains_tombstone_and_can_be_reviewed_again(self):
        row=self.begin(b'hello');store=AttachmentStore(self.core);store.chunk('owner',self.session,row['attachment_id'],0,base64.b64encode(b'he').decode());path=self.stale(row)
        review=AttachmentCleanup(self.core).preview('owner',self.session)
        with patch('pathlib.Path.unlink',side_effect=PermissionError('Synthetic locked file')):result=self.apply(review)
        self.assertEqual([row['attachment_id']],result['pending']);self.assertTrue(path.exists());self.assertEqual('removed',store.get('owner',self.session,row['attachment_id'])['state'])
        self.assertEqual([row['attachment_id']],self.apply(AttachmentCleanup(self.core).preview('owner',self.session))['removed']);self.assertFalse(path.exists())

    def test_replaced_hardlink_cannot_delete_another_file(self):
        row=self.begin(b'hello');AttachmentStore(self.core).chunk('owner',self.session,row['attachment_id'],0,base64.b64encode(b'he').decode());path=self.stale(row)
        review=AttachmentCleanup(self.core).preview('owner',self.session);external=self.root/'preserve.txt';external.write_bytes(b'private')
        path.unlink();os.link(external,path)
        with self.assertRaises(ValueError):self.apply(review)
        self.assertEqual(b'private',external.read_bytes());self.assertTrue(path.exists())
        self.assertEqual('uploading',AttachmentStore(self.core).get('owner',self.session,row['attachment_id'])['state'])

    def test_review_pages_are_bounded_and_progress(self):
        for index in range(23):self.stale(self.begin(request=f'{index+1:032x}'))
        cleanup=AttachmentCleanup(self.core);first=cleanup.preview('owner',self.session);second=cleanup.preview('owner',self.session,first['next_after'])
        self.assertEqual(20,len(first['items']));self.assertTrue(first['has_more']);self.assertEqual(3,len(second['items']));self.assertFalse(second['has_more'])

    def test_http_cleanup_requires_auth_and_exact_review(self):
        from fastapi.testclient import TestClient
        from jarvis_core.api import create_app,Credential
        from skyra_coding_service.attachments_api import install_attachments
        row=self.begin();self.stale(row);token='cleanup-token'.ljust(40,'_')
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),'owner','controller',frozenset())
        app=create_app(self.root/'core.sqlite3',[credential],conversation_runtime=self.runtime);install_attachments(app,self.root/'core.sqlite3')
        headers={'Authorization':'Bearer '+token};url='/v1/conversations/'+self.session+'/attachments'
        with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
            self.assertEqual(401,client.post(url+'/cleanup-preview',json={}).status_code)
            review=client.post(url+'/cleanup-preview',headers=headers,json={});self.assertEqual(200,review.status_code,review.text);review=review.json()
            body={'before':review['before'],'ids':[row['attachment_id']],'sha256':review['sha256']}
            self.assertEqual(409,client.post(url+'/cleanup',headers=headers,json={**body,'sha256':'0'*64}).status_code)
            self.assertEqual(422,client.post(url+'/cleanup',headers=headers,json={**body,'path':'C:/'}).status_code)
            result=client.post(url+'/cleanup',headers=headers,json=body);self.assertEqual(200,result.status_code,result.text);self.assertEqual([row['attachment_id']],result.json()['removed'])


if __name__=='__main__':unittest.main()

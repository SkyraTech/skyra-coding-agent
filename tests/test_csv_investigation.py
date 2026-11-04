"""Shared CSV selections in ordinary project and attachment conversations."""
import base64
import hashlib
import json
import unittest
import test_project_chat as fixture
from test_csv_reader import sample
from skyra_coding_service.attachments import AttachmentStore
from skyra_coding_service.project_chat import ProjectConversation
from skyra_coding_service.investigation import decision


def action(kind,path,scope,query=''):
    return dict(action=kind,path=path,query=query,start_line=1,max_lines=16,reply='',csv_selection=scope)


class CsvInvestigationTests(unittest.TestCase):
    setUp=fixture.ChatTests.setUp
    tearDown=fixture.ChatTests.tearDown
    def journey(self,attached):
        raw=sample();ids=[]
        if attached:
            store=AttachmentStore(self.core)
            row=store.begin('owner',self.session,'sample.csv',len(raw),hashlib.sha256(raw).hexdigest(),'4'*32)
            row=store.chunk('owner',self.session,row['attachment_id'],0,base64.b64encode(raw).decode())
            path='attachment:'+row['attachment_id'];ids=[row['attachment_id']]
        else:(self.folder/'sample.csv').write_bytes(raw);path='sample.csv'
        scope={'start_record':2,'max_records':1,'columns':[1,2,3,4]};test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                data=json.loads(context);self.calls.append(data);results=data['investigation']['tool_results']
                test.assertNotIn('DO_NOT_DISCLOSE',context);test.assertNotIn('ALSO_PRIVATE',context)
                if not results:return json.dumps(action('search',path,scope,'two')),{}
                if len(results)==1:
                    match=results[-1]['result']['matches'][0]
                    test.assertEqual(2,match['record']);test.assertIn('source lines 3-4',match['locator'])
                    value=action('read',path,scope);value['start_line']=match['extracted_line'];return json.dumps(value),{}
                result=results[-1]['result'];test.assertIn('=D1*2',result['content'])
                test.assertEqual(2,result['csv_selection']['start_record'])
                return json.dumps({'reply':'Verified CSV record 2, columns 2 and 4; multiline text and formula text are preserved.'}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider})
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Inspect the later CSV record',request_id='csv-investigation',attachment_ids=ids)
        self.assertEqual('completed',runtime.generate(self.core,'owner',turn)['state']);self.assertEqual(3,len(provider.calls))
        if not attached:self.assertEqual(raw,(self.folder/'sample.csv').read_bytes())
    def test_project_search_and_read(self):self.journey(False)
    def test_attachment_search_and_read(self):self.journey(True)
    def test_defaults_and_column_order_are_canonical(self):
        first=decision(json.dumps(action('read','sample.csv',{})))['csv_selection']
        self.assertEqual(first,decision(json.dumps(action('read','sample.csv',first)))['csv_selection'])
        self.assertEqual([1,3],decision(json.dumps(action('read','sample.csv',{'columns':[3,1]})))['csv_selection']['columns'])
        for value in (action('list','',{}),action('read','sample.csv',None),
                      {**action('read','sample.csv',{}),'json_pointer':''},
                      {**action('read','sample.csv',{}),'sheet_name':'Sales'},
                      {**action('read','sample.csv',{}),'start_page':1,'max_pages':1}):
            with self.subTest(value=value),self.assertRaises(ValueError):decision(json.dumps(value))


if __name__=='__main__':unittest.main()

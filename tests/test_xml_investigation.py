"""Shared XML selections in ordinary project and attachment conversations."""
import base64
import hashlib
import json
import unittest
import test_project_chat as fixture
from test_xml_reader import sample
from skyra_coding_service.attachments import AttachmentStore
from skyra_coding_service.project_chat import ProjectConversation
from skyra_coding_service.investigation import decision


def action(kind,path,scope,query=''):
    return dict(action=kind,path=path,query=query,start_line=1,max_lines=16,reply='',xml_path=scope)


class XmlInvestigationTests(unittest.TestCase):
    setUp=fixture.ChatTests.setUp
    tearDown=fixture.ChatTests.tearDown
    def journey(self,attached):
        raw=sample();ids=[]
        if attached:
            store=AttachmentStore(self.core)
            row=store.begin('owner',self.session,'sample.xml',len(raw),hashlib.sha256(raw).hexdigest(),'5'*32)
            row=store.chunk('owner',self.session,row['attachment_id'],0,base64.b64encode(raw).decode())
            path='attachment:'+row['attachment_id'];ids=[row['attachment_id']]
        else:(self.folder/'sample.xml').write_bytes(raw);path='sample.xml'
        scope=[2];test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                data=json.loads(context);self.calls.append(data);results=data['investigation']['tool_results']
                test.assertNotIn('DO_NOT_DISCLOSE',context);test.assertNotIn('HIDDEN_VALUE',context)
                if not results:return json.dumps(action('search',path,scope,'inside')),{}
                if len(results)==1:
                    match=results[-1]['result']['matches'][0]
                    test.assertIn('XML /2/1',match['locator'])
                    value=action('read',path,scope);value['start_line']=match['extracted_line'];return json.dumps(value),{}
                result=results[-1]['result'];test.assertIn('inside',result['content'])
                test.assertEqual([2],result['xml_selection']['path'])
                return json.dumps({'reply':'Verified the namespaced second XML child and its nested text.'}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider})
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Inspect the second XML child',request_id='xml-investigation',attachment_ids=ids)
        self.assertEqual('completed',runtime.generate(self.core,'owner',turn)['state']);self.assertEqual(3,len(provider.calls))
        if not attached:self.assertEqual(raw,(self.folder/'sample.xml').read_bytes())
    def test_project_search_and_read(self):self.journey(False)
    def test_attachment_search_and_read(self):self.journey(True)
    def test_invalid_and_mixed_selectors_fail(self):
        self.assertEqual([],decision(json.dumps(action('read','sample.xml',[])))['xml_path'])
        for value in (action('list','',[]),action('read','sample.xml',None),
                      {**action('read','sample.xml',[]),'json_pointer':''},
                      {**action('read','sample.xml',[]),'csv_selection':{}},
                      {**action('read','sample.xml',[]),'sheet_name':'Sales'},
                      {**action('read','sample.xml',[]),'start_page':1,'max_pages':1}):
            with self.subTest(value=value),self.assertRaises(ValueError):decision(json.dumps(value))


if __name__=='__main__':unittest.main()

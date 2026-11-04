"""Normal-chat JSON selection with scripted providers, not paid model calls."""
import base64
import hashlib
import json
import unittest
import test_project_chat as fixture
from skyra_coding_service.attachments import AttachmentStore
from skyra_coding_service.project_chat import ProjectConversation
from skyra_coding_service.investigation import decision


def action(kind,path,scope,query=''):
    return dict(action=kind,path=path,query=query,start_line=1,max_lines=16,reply='',json_pointer=scope)


class JsonInvestigationTests(unittest.TestCase):
    setUp=fixture.ChatTests.setUp
    tearDown=fixture.ChatTests.tearDown

    def journey(self,attached):
        raw=json.dumps({'items':[{'name':'first'},{'name':'JSON_SELECTED_EVIDENCE','enabled':True}],
                        'password':{'value':'NEVER_SEND_THIS'}}).encode()
        if attached:
            store=AttachmentStore(self.core)
            row=store.begin('owner',self.session,'sample.json',len(raw),hashlib.sha256(raw).hexdigest(),'3'*32)
            row=store.chunk('owner',self.session,row['attachment_id'],0,base64.b64encode(raw).decode())
            path='attachment:'+row['attachment_id'];ids=[row['attachment_id']]
        else:
            (self.folder/'sample.json').write_bytes(raw);path='sample.json';ids=[]
        test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                data=json.loads(context);self.calls.append(data);results=data['investigation']['tool_results']
                test.assertNotIn('NEVER_SEND_THIS',context)
                if not results:return json.dumps(action('search',path,'/items','JSON_SELECTED_EVIDENCE')),{}
                if len(results)==1:
                    match=results[-1]['result']['matches'][0]
                    test.assertEqual('/items/1/name',match['locator'])
                    value=action('read',path,'/items');value['start_line']=match['extracted_line']
                    return json.dumps(value),{}
                result=results[-1]['result']
                test.assertEqual('/items',result['json_selection']['pointer'])
                test.assertIn('JSON_SELECTED_EVIDENCE',result['content'])
                return json.dumps({'reply':'Verified /items/1/name in the selected JSON subtree.'}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider})
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Find the later item',request_id='json-investigation',attachment_ids=ids)
        self.assertEqual('completed',runtime.generate(self.core,'owner',turn)['state']);self.assertEqual(3,len(provider.calls))
        if not attached:self.assertEqual(raw,(self.folder/'sample.json').read_bytes())

    def test_project_search_then_read(self):self.journey(False)
    def test_attachment_search_then_read(self):self.journey(True)
    def test_selector_is_only_available_for_matching_actions(self):
        self.assertEqual('',decision(json.dumps(action('read','sample.json','')))['json_pointer'])
        for value in (action('list','','/items'),action('history','',''),action('read','sample.json',None),
                      {**action('read','sample.json',''),'sheet_name':'Sales'},
                      {**action('read','sample.json',''),'start_page':1,'max_pages':1}):
            with self.subTest(value=value),self.assertRaises(ValueError):decision(json.dumps(value))


if __name__=='__main__':unittest.main()

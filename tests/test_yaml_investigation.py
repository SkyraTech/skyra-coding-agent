"""Shared YAML selections in ordinary project and attachment conversations."""
import base64
import hashlib
import json
import unittest
import test_project_chat as fixture
from test_yaml_reader import sample
from skyra_coding_service.attachments import AttachmentStore
from skyra_coding_service.project_chat import ProjectConversation
from skyra_coding_service.investigation import decision


def action(kind,path,scope,query=''):
    return dict(action=kind,path=path,query=query,start_line=1,max_lines=16,reply='',yaml_selection=scope)


class YamlInvestigationTests(unittest.TestCase):
    setUp=fixture.ChatTests.setUp
    tearDown=fixture.ChatTests.tearDown
    def journey(self,attached):
        raw=sample();ids=[]
        if attached:
            store=AttachmentStore(self.core)
            row=store.begin('owner',self.session,'sample.yaml',len(raw),hashlib.sha256(raw).hexdigest(),'6'*32)
            row=store.chunk('owner',self.session,row['attachment_id'],0,base64.b64encode(raw).decode())
            path='attachment:'+row['attachment_id'];ids=[row['attachment_id']]
        else:(self.folder/'sample.yaml').write_bytes(raw);path='sample.yaml'
        scope={'document':2,'path':['services']};test=self
        class Provider(fixture.Provider):
            def complete(self,system,context,schema):
                data=json.loads(context);self.calls.append(data);results=data['investigation']['tool_results']
                test.assertNotIn('DO_NOT_DISCLOSE',context);test.assertNotIn('DO_NOT_DISCLOSE',context)
                if not results:return json.dumps(action('search',path,scope,'YAML_SELECTED_EVIDENCE')),{}
                if len(results)==1:
                    match=results[-1]['result']['matches'][0]
                    test.assertIn('YAML document 2 /services/1/name',match['locator'])
                    value=action('read',path,scope);value['start_line']=match['extracted_line'];return json.dumps(value),{}
                result=results[-1]['result'];test.assertIn('YAML_SELECTED_EVIDENCE',result['content'])
                test.assertEqual(['services'],result['yaml_selection']['path'])
                return json.dumps({'reply':'Verified the second YAML document service name.'}),{}
        provider=Provider(self.project);runtime=ProjectConversation({'catalogue_test':provider})
        turn=runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content='Inspect the later YAML service',request_id='yaml-investigation',attachment_ids=ids)
        self.assertEqual('completed',runtime.generate(self.core,'owner',turn)['state']);self.assertEqual(3,len(provider.calls))
        if not attached:self.assertEqual(raw,(self.folder/'sample.yaml').read_bytes())
    def test_project_search_and_read(self):self.journey(False)
    def test_attachment_search_and_read(self):self.journey(True)
    def test_defaults_and_mixed_selectors(self):
        normalized=decision(json.dumps(action('read','sample.yaml',{})))['yaml_selection']
        self.assertEqual({'document':1,'path':[]},normalized)
        for value in (action('list','',{}),action('read','sample.yaml',None),
                      {**action('read','sample.yaml',{}),'json_pointer':''},
                      {**action('read','sample.yaml',{}),'csv_selection':{}},
                      {**action('read','sample.yaml',{}),'xml_path':[]},
                      {**action('read','sample.yaml',{}),'sheet_name':'Sales'}):
            with self.subTest(value=value),self.assertRaises(ValueError):decision(json.dumps(value))


if __name__=='__main__':unittest.main()

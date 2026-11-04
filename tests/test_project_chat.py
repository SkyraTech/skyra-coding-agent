"""Normal chat requires neither build profiles nor source activation; no external calls."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]
for path in [ROOT/'services/coding/src',ROOT.parent/'skyra-jarvis/services/core/src',ROOT.parent/'skyra-jarvis/workers/coding/src',ROOT.parent/'skyra-jarvis/packages/agent-runtime/src']:
    sys.path.insert(0,str(path))
from jarvis_core import Core,Denied,Conflict
from skyra_coding_service.workspaces import preview,register
from skyra_coding_service.project_chat import ProjectConversation,project_context

class Provider:
    model='fixture-chat'
    def __init__(self,project): self.project=project;self.calls=[]
    def check_scope(self,actor,project):
        if (actor,project)!=('owner',self.project):raise Denied('Foreign model scope')
    def complete(self,system,context,schema):
        self.calls.append(json.loads(context))
        return json.dumps({'reply':'The manifest lists TypeScript and Vite. This is a bounded metadata inspection, not a source audit.'}),{'input_tokens':100,'output_tokens':30,'total_tokens':130}

class ChatTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.folder=self.root/'project';self.folder.mkdir()
        (self.folder/'package.json').write_text(json.dumps({'devDependencies':{'typescript':'5','vite':'7'},'scripts':{'test':'echo SECRET_API_TOKEN'},'private_secret':'SECRET'}),encoding='utf-8')
        (self.folder/'.env').write_text('SECRET_TOKEN=PRIVATE',encoding='utf-8')
        (self.folder/'app.ts').write_text('const password="PRIVATE";',encoding='utf-8')
        self.core=Core(self.root/'core.sqlite3');caller=SimpleNamespace(actor='owner',role='controller')
        review=preview(self.core,caller,str(self.folder),'Project')
        self.project=register(self.core,caller,str(self.folder),'Project',review['sha256'],'open',True)['project_id']
        self.session=self.core.create_conversation('owner',self.project)
        self.provider=Provider(self.project);self.runtime=ProjectConversation({'catalogue_test':self.provider})
    def tearDown(self):self.core.close();self.temp.cleanup()
    def turn(self,request='r',content='What stack does this use?'):
        return self.runtime.create(self.core,'owner',self.session,provider='catalogue_test',mode='chat',content=content,request_id=request)
    def test_normal_chat_persists_history_without_runner_setup_and_replays_once(self):
        turn=self.turn();result=self.runtime.generate(self.core,'owner',turn)
        self.assertEqual('completed',result['state'])
        self.assertEqual(turn,self.turn())
        self.runtime.generate(self.core,'owner',turn)
        self.assertEqual(1,len(self.provider.calls))
        self.assertEqual(['user','tool','tool','assistant'],[m['role'] for m in self.core.messages('owner',self.session)])
        for table in ['tasks','build_jobs','coding_connections','coding_source_preparations','coding_source_activations']:
            self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM '+table).fetchone()[0])
        self.assertEqual(21,self.core.db.execute('PRAGMA user_version').fetchone()[0])
    def test_context_is_allowlisted_and_history_is_bounded(self):
        context=project_context(self.core,'owner',self.project)
        serialized=json.dumps(context)
        for private in ['SECRET','PRIVATE','.env','echo ']:self.assertNotIn(private,serialized)
        self.assertIn('typescript',serialized);self.assertTrue(context['source_contents_read'])
        for n in range(35):self.core.append_message('owner',self.session,'user','x'*4000,str(n))
        result=self.runtime.get(self.core,'owner',self.turn())
        self.assertLess(len(json.dumps(result['context'],separators=(',',':')).encode()),24000)
        self.assertGreater(result['context']['omitted_messages'],0)
    def test_owner_model_and_request_boundaries(self):
        with self.assertRaises(Denied):project_context(self.core,'other',self.project)
        with self.assertRaises(Denied):self.runtime.create(self.core,'other',self.session,provider='catalogue_test',mode='chat',content='x',request_id='x')
        with self.assertRaises(Denied):self.runtime.create(self.core,'owner',self.session,provider='fixture',mode='chat',content='x',request_id='x')
        self.turn()
        with self.assertRaises(Conflict):self.turn(content='Different content')
    def test_revoked_model_does_not_generate_and_interrupted_turn_is_not_replayed(self):
        turn=self.turn();self.runtime.interrupt(self.core,'owner',turn)
        self.assertEqual('interrupted',self.runtime.generate(self.core,'owner',turn)['state'])
        self.assertEqual([],self.provider.calls)
        revoked=self.turn('revoked')
        self.provider.project='foreign'
        with self.assertRaises(Denied):self.runtime.generate(self.core,'owner',revoked)
        self.assertEqual([],self.provider.calls)
    def test_context_captured_once_and_folder_replacement_rejected_for_new_turn(self):
        turn=self.turn();self.folder.rename(self.root/'old');self.folder.mkdir()
        self.assertEqual(turn,self.turn())
        self.assertEqual('failed',self.runtime.generate(self.core,'owner',turn)['state'])
        self.assertEqual([],self.provider.calls)
        with self.assertRaises(ValueError):self.turn('next')

    def test_existing_http_model_turn_routes_need_no_coding_connection(self):
        from fastapi.testclient import TestClient
        from jarvis_core.api import create_app,Credential
        token='owner-token'.ljust(40,'_')
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),'owner','controller',frozenset())
        app=create_app(self.root/'core.sqlite3',[credential],conversation_runtime=self.runtime)
        with TestClient(app,base_url='http://127.0.0.1',client=('127.0.0.1',50000)) as client:
            headers={'Authorization':'Bearer '+token}
            reply=client.post('/v1/conversations/'+self.session+'/model-turns',headers=headers,json={'provider':'catalogue_test','mode':'chat','content':'What stack?','request_id':'http'})
            self.assertEqual(201,reply.status_code,reply.text)
            turn=reply.json()['turn_id']
            done=client.post('/v1/model-turns/'+turn+'/generate',headers=headers)
            self.assertEqual(200,done.status_code,done.text)
            self.assertEqual('completed',done.json()['state'])
            self.assertEqual(1,len(self.provider.calls))

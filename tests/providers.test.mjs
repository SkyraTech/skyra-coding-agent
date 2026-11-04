import test from 'node:test';
import assert from 'node:assert/strict';
import {ProviderClient,decodeIntent} from '../packages/client/src/providers.ts';
const id='11111111-1111-4111-8111-111111111111',request='22222222-2222-4222-8222-222222222222';
const fields={provider_code:'groq',display_name:'Groq',adapter_key:'openai_chat_completions',base_url:'https://api.groq.com/openai/v1',is_enabled:false};
const row={...fields,provider_id:id,revision:0,created_at:'2026-10-26T10:00:00Z',updated_at:'2026-10-26T10:00:00Z'};

test('provider client preserves original intent and validates acknowledgment without retries',async()=>{
  let calls=0;
  const client=new ProviderClient({get:async()=>({schema_version:1,scope_id:'a'.repeat(64),adapters:[],providers:[{...row,private_field:'hidden'}]}),
    post:async(path,body)=>{calls++;assert.equal(path,'/v1/model-providers/create');assert.equal(body.request_id,request);return {provider:row,replayed:true,request_id:request};}});
  assert.equal((await client.list()).providers[0].private_field,undefined);
  const intent={path:'/v1/model-providers/create',body:{...fields,request_id:request}};
  assert.equal((await client.save(intent)).replayed,true);assert.equal(calls,1);
  const bad=new ProviderClient({post:async()=>({provider:row,replayed:false,request_id:id})});
  await assert.rejects(()=>bad.save(intent),/acknowledgment/);
});

test('saved provider intents cannot inject routes, unsafe endpoints or invalid revisions',()=>{
  for(const changes of [{path:'/v1/model-providers/'+id+'/keys'},
    {body:{...fields,request_id:request,base_url:'https://user:pass@example.com'}},
    {path:'/v1/model-providers/'+id+'/update',body:{...fields,request_id:request,expected_revision:-1}}]){
    assert.throws(()=>decodeIntent({path:'/v1/model-providers/create',body:{...fields,request_id:request},...changes}));
  }
});

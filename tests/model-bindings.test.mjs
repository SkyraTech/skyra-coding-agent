import test from 'node:test';
import assert from 'node:assert/strict';
import {ModelBindingClient,bindingInput} from '../packages/client/src/modelBindings.ts';
const id='11111111-1111-4111-8111-111111111111',model='22222222-2222-4222-8222-222222222222';
const input={model_id:model,key_slot:'GROQ_API_KEY_1',max_output_tokens:4096,timeout_seconds:90,request_id:id};
const row={...input,binding_id:id,project_id:'project',provider_code:'groq',model_code:'openai/gpt-oss-20b',runtime_provider:'catalogue_'+id.replaceAll('-',''),is_enabled:true,starts_work:false};
test('binding client preserves intent and verifies exact model/key/output acknowledgment',async()=>{
  assert.equal(bindingInput({...input,key_slot:'NVIDIA_API_KEY_1'}).key_slot,'NVIDIA_API_KEY_1');
  let calls=0;const client=new ModelBindingClient({post:async(path,body)=>{calls++;assert.equal(body.request_id,id);return {...row,private_key:'hidden'};}});
  assert.equal((await client.create('project',input)).private_key,undefined);assert.equal(calls,1);
  await assert.rejects(()=>new ModelBindingClient({post:async()=>({...row,key_slot:'GROQ_API_KEY_2'})}).create('project',input));
  assert.throws(()=>bindingInput({...input,api_key:'never-send'}));
  assert.throws(()=>bindingInput({...input,max_output_tokens:99999}));
});


test('binding validation rejects coercible identities, oversized slots and hidden authority before transport',async()=>{
  let calls=0;const client=new ModelBindingClient({post:async()=>{calls++;return row;}});
  for(const change of [
    {request_id:{toString:()=>id}},{model_id:{toString:()=>model}},
    {key_slot:{toString:()=>input.key_slot}},{key_slot:'GROQ_API_KEY_'+'1'.repeat(64)},
    {key_slot:'GROQ_API_KEY_1\n'},{key_slot:'GROQ_API_KEY__1'},
    {max_output_tokens:'4096'},{timeout_seconds:true},
  ])await assert.rejects(()=>client.create('project',{...input,...change}));
  const hidden={...input};Object.defineProperty(hidden,'grant',{value:'full'});
  await assert.rejects(()=>client.create('project',hidden));
  await assert.rejects(()=>client.create('project',{...input,[Symbol('grant')]:'full'}));
  assert.equal(calls,0);
  for(const key_slot of ['GEMINI_API_KEY','GROQ_API_KEY_01','NVIDIA_API_KEY_2'])assert.equal(bindingInput({...input,key_slot}).key_slot,key_slot);
});

test('binding responses reject malformed field types without exposing unvalidated data',async()=>{
  for(const change of [{model_id:{toString:()=>model}},{key_slot:42},{model_code:'x'.repeat(161)},{max_output_tokens:'4096'}]){
    await assert.rejects(()=>new ModelBindingClient({post:async()=>({...row,...change})}).create('project',input));
  }
});

test('Auto is optional and bound to the requested project', async () => {
  const auto = 'catalogue_auto_' + 'a'.repeat(64);
  const response = {schema_version:1,project_id:'project',bindings:[row]};
  const client = data => new ModelBindingClient({get:async()=>data});
  assert.equal((await client(response).options('project')).autoProvider, undefined);
  assert.equal((await client({...response,auto_provider:auto}).options('project')).autoProvider, auto);
  await assert.rejects(() => client({...response,auto_provider:'catalogue_auto_invalid'}).options('project'));
  await assert.rejects(() => client({...response,project_id:'another',auto_provider:auto}).options('project'));
});

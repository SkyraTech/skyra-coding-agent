import test from 'node:test';
import assert from 'node:assert/strict';
import { SourceSetupClient } from '../packages/client/src/sourceSetup.ts';
const input={files:['a.ts','test.ts'],protected_paths:['test.ts'],request_id:'stable'};
test('source SDK keeps project and intent bound through preview, preparation and recovery', async()=>{
  const calls=[];
  const client=new SourceSetupClient({post:async(path,body)=>{calls.push({path,body});return path.endsWith('/preview')?{sha256:'a'.repeat(64),plan:{version:1,project_id:'p',request_id:'stable',execution_enabled:false,provider_calls:false,policy_changes:false}}:{preparation:{state:'prepared',request_id:'stable',plan:{project_id:'p',request_id:'stable'},snapshot_intact:true,source_current:true,reconciliation_required:false,execution_enabled:false}};}});
  const review=await client.preview('p',input);
  assert.equal((await client.prepare('p',input,review)).state,'prepared');
  assert.equal(calls[1].body.request_id,'stable');
  assert.equal(calls[1].body.expected_sha256,review.sha256);
  await assert.rejects(client.preview('../p',input),TypeError);
});
test('source SDK rejects execution authority and receipt scope substitution', async()=>{
  const client=new SourceSetupClient({post:async()=>({sha256:'a'.repeat(64),plan:{version:1,project_id:'p',request_id:'stable',execution_enabled:true,provider_calls:false,policy_changes:false}})});
  await assert.rejects(client.preview('p',input),TypeError);
  assert.throws(()=>client.decode({preparation:{state:'prepared',request_id:'other',execution_enabled:false}},'p','stable'),TypeError);
});

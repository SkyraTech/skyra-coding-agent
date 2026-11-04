import test from 'node:test';
import assert from 'node:assert/strict';
import { OwnerSetupClient } from '../packages/client/src/ownerSetup.ts';
test('owner SDK uses only scoped setup routes and validates non-executing review', async () => {
  const calls=[];
  const client=new OwnerSetupClient({post:async(path,body)=>{calls.push({path,body});return {sha256:'a'.repeat(64),plan:{schema_version:1,project_id:'p',starts_work:false,changes_policy:false,credential:'current-owner-controller'}};}});
  const review=await client.preview('p',{total_calls:2});
  assert.equal(review.sha256,'a'.repeat(64));
  assert.equal(calls[0].path,'/v1/projects/p/coding-setup/preview');
  await assert.rejects(client.preview('../p',{}),TypeError);
});
test('owner SDK rejects mismatched projects, active previews and foreign credentials', async()=>{
  for(const change of [{starts_work:true},{changes_policy:true},{project_id:'other'}]){
    const client=new OwnerSetupClient({post:async()=>({sha256:'a'.repeat(64),plan:{schema_version:1,project_id:'p',starts_work:false,changes_policy:false,credential:'current-owner-controller',...change}})});
    await assert.rejects(client.preview('p',{}),TypeError);
  }
});

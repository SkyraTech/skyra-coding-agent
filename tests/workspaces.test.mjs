import test from 'node:test';
import assert from 'node:assert/strict';
import { WorkspaceClient } from '../packages/client/src/workspaces.ts';
const review = { plan: { version: 1, directory: 'C:\\Projects\\demo', name: 'Demo', mode: 'read_only', execution_enabled: false, source_access_granted: false }, sha256: 'a'.repeat(64), existing_project: null };
test('folder SDK preserves reviewed fingerprint and stable registration identity', async () => {
  const calls = [];
  const client = new WorkspaceClient({ get: async () => ({ workspace: null }), post: async (path, body) => {
    calls.push({ path, body }); return path.endsWith('preview') ? review : { project_id: 'p', created: true, execution_enabled: false };
  }});
  const plan = await client.preview('C:\\Projects\\demo', 'Demo');
  assert.equal((await client.register(plan, 'stable-intent')).project, 'p');
  assert.equal(calls[1].body.expected_sha256, review.sha256);
  assert.equal(calls[1].body.request_id, 'stable-intent');
  assert.equal(await client.get('p'), null);
});
test('folder SDK rejects authority-bearing or malformed service responses', async () => {
  for (const change of [{ execution_enabled: true }, { source_access_granted: true }, { mode: 'full' }]) {
    const client = new WorkspaceClient({ post: async () => ({ ...review, plan: { ...review.plan, ...change } }) });
    await assert.rejects(client.preview('x', 'y'), TypeError);
  }
});

test('opening an existing folder preserves mode and validates its new chat receipt', async()=>{
 for(const mode of ['ask','full']){
  let body;
  const client=new WorkspaceClient({post:async(path,value)=>{body=value;return path.endsWith('preview')?{...review,existing_project:'p',plan:{...review.plan,mode}}:{project_id:'p',created:false,execution_enabled:false,conversation_id:'chat'};}});
  const plan=await client.preview('x','y');assert.equal(plan.permissionMode,mode);
  assert.equal((await client.register(plan,'intent',true)).conversation,'chat');assert.equal(body.open_chat,true);
 }
 const invalid=new WorkspaceClient({post:async()=>({project_id:'p',created:false,execution_enabled:false})});
 await assert.rejects(invalid.register({directory:'x',name:'y',sha256:'a'.repeat(64)},'intent',true),TypeError);
});

import test from 'node:test';
import assert from 'node:assert/strict';
import {RevisionClient,revisionIntent} from '../packages/client/src/revisions.ts';
const task={task_id:'task',project_id:'project',session_id:'session',proposal_id:'proposal',state:'waiting_review'};
const input={project_id:'project',session_id:'session',proposal_id:'proposal',context_sha256:'a'.repeat(64),response_sha256:'b'.repeat(64),feedback:'Preserve this exact feedback.\nFix the compiler error.',allow_model_call:true};
const options={schema_version:1,task_id:'task',project_id:'project',session_id:'session',current_proposal_id:'proposal',eligible:true,reason:null,remaining_calls:1,remaining_cycles:1,attempts:[{proposal_id:'proposal',cycle:1,state:'review'}]};
test('revision intent pins exact hashes and feedback, rejects authority or scope substitution',()=>{
  assert.deepEqual(revisionIntent(input,task),input);
  for(const patch of [{project_id:'foreign'},{session_id:'foreign'},{response_sha256:'bad'},{allow_model_call:false},{feedback:' '},{max_calls:64}])assert.throws(()=>revisionIntent({...input,...patch},task));
});
test('revision options reject stale identity, duplicate attempts and contradictory budgets',async()=>{
  for(const patch of [{task_id:'foreign'},{project_id:'foreign'},{session_id:'foreign'},{current_proposal_id:'old'},{remaining_calls:0},{remaining_cycles:-1},{attempts:[options.attempts[0],options.attempts[0]]}]){
    const client=new RevisionClient({get:async()=>({...options,...patch}),post:async()=>assert.fail('read must not submit')});
    await assert.rejects(client.options(task));
  }
  const client=new RevisionClient({get:async()=>options,post:async()=>assert.fail('read must not submit')});
  assert.equal((await client.options(task)).remaining_calls,1);
});
test('uncertain corrections are never automatically retried or retargeted',async()=>{
  let calls=0;const client=new RevisionClient({get:async()=>options,post:async(path,body)=>{calls++;assert.equal(path,'/v1/coding-tasks/task/revision');assert.deepEqual(body,input);throw new Error('lost');}});
  await assert.rejects(client.request(task,input),/lost/);assert.equal(calls,1);
});

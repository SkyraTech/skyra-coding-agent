import {test} from 'node:test';
import assert from 'node:assert/strict';
import {GoalClient,checkedGoal,checkedGoalIntent} from '../packages/client/src/goals.ts';
const project='project',chat='chat',goal='a'.repeat(32),run='b'.repeat(32),request='c'.repeat(32);
const receipt=()=>({project,chat,goal_id:goal,run_id:run,request_id:request,objective:'Inspect the synthetic project',model:'fixture',state:'running',reason:'generation_active',rounds_reserved:1,maximum_rounds:3,model_calls_reserved:2,maximum_model_calls:12,deadline:1900000000,turn_id:'e'.repeat(32),proposal_ids:[],source_writes:false,acceptance_state:'unverified',scope:'goal_investigation'});
const intent=()=>({version:1,kind:'start',project,chat,goal,provider:'catalogue_test',sha256:'d'.repeat(64),request_id:request});

test('native correction policy keeps source delivery and model budgets outside its authority',()=>{
 const policy={request_id:request,state:'enabled',revocation_request_id:null,scope:'automatic_correction_verification',native_execution:true,source_writes:false,additional_model_calls:0,maximum_proposals:2,maximum_steps_per_proposal:4};
 const value={...receipt(),verification_policy:policy};assert.equal(checkedGoal(value,project,chat).verification_policy.maximum_proposals,2);
 for(const patch of [{source_writes:true},{additional_model_calls:1},{maximum_proposals:3},{maximum_steps_per_proposal:5},{native_execution:false}])assert.throws(()=>checkedGoal({...value,verification_policy:{...policy,...patch}},project,chat));
 const previous=checkedGoal(value,project,chat);assert.throws(()=>checkedGoal(receipt(),project,chat,previous));
});

test('native policy grant and revocation resolve without resending or adding model authority',async()=>{
 const grant={version:1,kind:'verification-policy',project,chat,run,request_id:request,sha256:'d'.repeat(64)},calls=[];
 let value={...receipt(),verification_policy:{request_id:request,state:'enabled',revocation_request_id:null,scope:'automatic_correction_verification',native_execution:true,source_writes:false,additional_model_calls:0,maximum_proposals:2,maximum_steps_per_proposal:4}};
 const client=new GoalClient({post:async(path,body)=>{calls.push({path,body});throw Error('unknown');},get:async path=>({state:'accepted',request_id:path.split('/').at(-1),receipt:value})});
 await assert.rejects(()=>client.send(grant));assert.equal((await client.resolve(grant)).state,'accepted');assert.equal(calls.length,1);
 assert.deepEqual(calls[0].body,{expected_sha256:grant.sha256,request_id:request,allow_native_execution:true});
 const revoke={version:1,kind:'verification-revoke',project,chat,run,request_id:'f'.repeat(32)};
 value={...value,verification_policy:{...value.verification_policy,state:'revoked',revocation_request_id:revoke.request_id}};
 await assert.rejects(()=>client.send(revoke));assert.equal((await client.resolve(revoke)).state,'accepted');assert.equal(calls.length,2);
});

test('failure policy is scoped, adds no execution authority and preserves revocation history',()=>{
 const policy={request_id:request,state:'enabled',revocation_request_id:null,scope:'automatic_failure_investigation',additional_model_calls:0,source_writes:false,native_execution:false};
 const decoded=checkedGoal({...receipt(),failure_policy:{...policy,private:'PRIVATE'}},project,chat);
 assert.equal(decoded.failure_policy.private,undefined);
 for(const patch of [{additional_model_calls:1},{source_writes:true},{native_execution:true},{scope:'full_access'},{state:'revoked'}])assert.throws(()=>checkedGoal({...receipt(),failure_policy:{...policy,...patch}},project,chat));
 const revoked=checkedGoal({...receipt(),failure_policy:{...policy,state:'revoked',revocation_request_id:'f'.repeat(32)}},project,chat,decoded);
 assert.throws(()=>checkedGoal({...receipt(),failure_policy:policy},project,chat,revoked));
});

test('policy consent and revocation recover through GET without duplicate model authority',async()=>{
 let current={...receipt(),failure_policy:{request_id:request,state:'enabled',revocation_request_id:null,scope:'automatic_failure_investigation',additional_model_calls:0,source_writes:false,native_execution:false}},posts=0;
 const client=new GoalClient({post:async()=>{posts++;throw Error('lost');},get:async path=>({state:'accepted',request_id:path.split('/').at(-1),receipt:current})});
 const grant={version:1,kind:'failure-policy',project,chat,run,request_id:request,sha256:'d'.repeat(64)};
 await assert.rejects(()=>client.send(grant));assert.equal((await client.resolve(grant)).state,'accepted');assert.equal(posts,1);
 current={...current,failure_policy:{...current.failure_policy,state:'revoked',revocation_request_id:'f'.repeat(32)}};
 const revoke={version:1,kind:'policy-revoke',project,chat,run,request_id:'f'.repeat(32)};
 await assert.rejects(()=>client.send(revoke));assert.equal((await client.resolve(revoke)).state,'accepted');assert.equal(posts,2);
 assert.throws(()=>checkedGoalIntent({...grant,additional_model_calls:10},project,chat));
});

test('owner acceptance is separate, scoped, immutable and cannot be fabricated by completed text',()=>{
 const outcome={request_id:'f'.repeat(32),scope:'owner_acceptance',criteria_count:1,evidence_current:true};
 const accepted={...receipt(),state:'owner_accepted',reason:'owner_reviewed',acceptance_state:'owner_accepted',outcome};
 const decoded=checkedGoal(accepted,project,chat);assert.deepEqual(decoded.outcome,outcome);
 assert.equal(checkedGoal({...accepted,outcome:{...outcome,evidence_current:false}},project,chat,decoded).outcome.evidence_current,false);
 for(const patch of [{outcome:undefined},{acceptance_state:'verified'},{state:'completed'},{state:'running'},{outcome:{...outcome,criteria_count:0}}])assert.throws(()=>checkedGoal({...accepted,...patch},project,chat));
 assert.throws(()=>checkedGoal(receipt(),project,chat,decoded));
 const saved={version:1,kind:'outcome',project,chat,run,sha256:'d'.repeat(64),criterion_ids:['1'],request_id:request};
 assert.deepEqual(checkedGoalIntent(saved,project,chat),saved);
 for(const criterion_ids of [[],['1','1'],['2']])assert.throws(()=>checkedGoalIntent({...saved,criterion_ids},project,chat));
});

test('outcome approval uses no model allowance and lost response resolves with GET only',async()=>{
 const saved={version:1,kind:'outcome',project,chat,run,sha256:'d'.repeat(64),criterion_ids:['1'],request_id:request},calls=[];
 const accepted={...receipt(),state:'owner_accepted',reason:'owner_reviewed',acceptance_state:'owner_accepted',outcome:{request_id:request,scope:'owner_acceptance',criteria_count:1,evidence_current:true}};
 const client=new GoalClient({post:async(path,body)=>{calls.push({path,body});throw Error('lost');},get:async()=>({state:'accepted',request_id:request,receipt:accepted})});
 await assert.rejects(()=>client.send(saved));assert.equal((await client.resolve(saved)).state,'accepted');assert.equal(calls.length,1);
 assert.deepEqual(calls[0].body,{expected_sha256:saved.sha256,request_id:request,criterion_ids:['1'],acknowledge_acceptance:true});
});
test('goal response strips private fields and rejects authority, budgets and cross-scope identities',()=>{
 assert.equal(checkedGoal({...receipt(),secret:'PRIVATE'},project,chat).secret,undefined);
 assert.equal(checkedGoal({...receipt(),objective:'\u{1f30d}'.repeat(1000)},project,chat).objective.length,2000);
 for(const patch of [{chat:'other'},{project:'other'},{source_writes:true},{acceptance_state:'verified'},{maximum_model_calls:13},{rounds_reserved:4},{model_calls_reserved:5},{state:'completed'},{deadline:Infinity},{turn_id:'foreign'}])assert.throws(()=>checkedGoal({...receipt(),...patch},project,chat));
 const previous=checkedGoal(receipt(),project,chat);
 for(const patch of [{goal_id:'f'.repeat(32)},{request_id:'f'.repeat(32)},{deadline:1900000001}])assert.throws(()=>checkedGoal({...receipt(),...patch},project,chat,previous));
});
test('durable goal intents reject extra authority and retargeting',()=>{
 assert.deepEqual(checkedGoalIntent(intent(),project,chat),intent());
 for(const patch of [{project:'other'},{chat:'other'},{command:'shell'},{provider:'https://example.test'},{sha256:'bad'},{request_id:'fresh'},{kind:'execute'}])assert.throws(()=>checkedGoalIntent({...intent(),...patch},project,chat));
});
test('goal read/review does not admit work; send is once with fixed bounded consent',async()=>{
 const calls=[],client=new GoalClient({get:async path=>{calls.push(['GET',path]);return {chat,plans:{plans:[{goal_id:goal,objective:'Inspect'}]},runs:[],run_limit:3,limited:false};},post:async(path,body)=>{calls.push(['POST',path,body]);if(path.endsWith('/confirm'))return receipt();return {available:true,reason:'review_required',receipt:null,sha256:'d'.repeat(64),plan:{project,chat,goal_id:goal,provider:'catalogue_test',model:'fixture',objective:'Inspect',maximum_rounds:3,calls_per_round:4,maximum_model_calls:12,maximum_output_tokens:4096,duration_seconds:600,source_writes:false,acceptance_state:'unverified'}};}});
 await client.list(project,chat);await client.review(project,chat,goal,'catalogue_test');assert.equal(calls.length,2);
 await client.send(intent());assert.equal(calls.length,3);assert.deepEqual(calls[2][2],{provider:'catalogue_test',expected_sha256:'d'.repeat(64),request_id:request,allow_model_calls:true});
});
test('uncertain mutation is not retried and lookup does not resubmit',async()=>{
 let posts=0,gets=0;
 const client=new GoalClient({post:async()=>{posts++;throw Error('uncertain');},get:async()=>{gets++;return {state:'accepted',receipt:receipt()};}});
 await assert.rejects(()=>client.send(intent()));assert.equal(posts,1);
 assert.equal((await client.resolve(intent())).state,'accepted');assert.equal(gets,1);assert.equal(posts,1);
});
test('foreign admission and changed control target are rejected',async()=>{
 let value={state:'accepted',receipt:{...receipt(),request_id:'f'.repeat(32)}};
 const client=new GoalClient({get:async()=>value,post:async()=>({...receipt(),run_id:'f'.repeat(32)})});
 await assert.rejects(()=>client.resolve(intent()));
 await assert.rejects(()=>client.send({version:1,kind:'control',project,chat,run,request_id:request,action:'stop'}));
});
test('goal verification remains scoped, strips raw diagnostics and rejects fabricated delivery',()=>{
 const proposal='f'.repeat(32),proof={proposal_id:proposal,state:'passed',source_delivery:'not_requested',source_current:null};
 const value={...receipt(),proposal_ids:[proposal],verification:[{...proof,raw_output:'PRIVATE'}]};
 const decoded=checkedGoal(value,project,chat);
 assert.equal(decoded.verification[0].state,'passed');assert.equal(decoded.acceptance_state,'unverified');assert.doesNotMatch(JSON.stringify(decoded),/PRIVATE/);
 for(const patch of [{proposal_id:'e'.repeat(32)},{state:'complete'},{source_delivery:'delivered'},{source_current:true},{state:'not_requested'}])assert.throws(()=>checkedGoal({...value,verification:[{...proof,...patch}]},project,chat));
 assert.throws(()=>checkedGoal({...value,verification:[proof,proof]},project,chat));
 assert.deepEqual(checkedGoal(receipt(),project,chat).verification,[]);
});
test('failure continuation uses its saved scope and lookup never resends model calls',async()=>{
 const p={version:1,kind:'followup',project,chat,run,sha256:'d'.repeat(64),request_id:request},calls=[];
 const client=new GoalClient({get:async path=>{calls.push(['GET',path]);return {state:'accepted',request_id:request,receipt:receipt()};},post:async(path,body)=>{calls.push(['POST',path,body]);throw Error('uncertain');}});
 assert.deepEqual(checkedGoalIntent(p,project,chat),p);assert.throws(()=>checkedGoalIntent({...p,provider:'other'},project,chat));
 await assert.rejects(()=>client.send(p));assert.equal(calls.length,1);assert.equal(calls[0][1],`/v1/conversations/${chat}/goal-runs/${run}/followup/confirm`);
 assert.equal((await client.resolve(p)).state,'accepted');assert.equal(calls.length,2);assert.equal(calls[1][0],'GET');
});

import test from 'node:test';
import assert from 'node:assert/strict';
import {checkedDelivery} from '../packages/client/src/proposalDelivery.ts';
import {checkedVerification} from '../packages/client/src/proposalVerification.ts';
import {DeliveryRecoveryClient,checkedRecoveryReview} from '../packages/client/src/deliveryRecovery.ts';
const chat='chat',proposal='a'.repeat(32),project='project',intent={version:1,chat,proposal,request_id:'f'.repeat(32),review_sha256:'e'.repeat(64)};
const attempt=()=>({chat,proposal_id:proposal,request_id:'b'.repeat(32),run_id:'c'.repeat(32),task_id:'d'.repeat(32),state:'interrupted',outcome:'reconciliation_required',written:[],source_current:null,approval_id:null,scope:'project_source'});
const recovery=classification=>({id:'e'.repeat(32),request_id:intent.request_id,classification,current_matches:true});
const recovered=classification=>({...attempt(),outcome:classification==='tested_version'?'delivered':'not_applied',written:classification==='tested_version'?['src/main.ts']:[],source_current:classification==='tested_version'?true:null,recovery:recovery(classification)});
const review=()=>({available:true,reason:'review_required',sha256:intent.review_sha256,receipt:null,plan:{chat,project,proposal_id:proposal,task_id:attempt().task_id,run_id:attempt().run_id,path:'src/main.ts',classification:'tested_version',attempt_state:'interrupted',source_sha256:'a'.repeat(64),journal_sha256:'b'.repeat(64),backup_sha256:'c'.repeat(64),scope:'delivery_observation',source_writes:false}});
test('recovery remains independent from original attempt state and strips private proof fields',()=>{
 for(const classification of ['tested_version','baseline_version']){
  const value={...recovered(classification),raw_journal:'PRIVATE',recovery:{...recovery(classification),backup:'PRIVATE'}};
  const result=checkedDelivery(value,chat,proposal);assert.equal(result.state,'interrupted');assert.equal(result.recovery.classification,classification);assert.doesNotMatch(JSON.stringify(result),/PRIVATE/);
 }
 const value=checkedRecoveryReview({...review(),plan:{...review().plan,raw_journal:'PRIVATE'}},project,chat,proposal);assert.equal(value.plan.backup_available,true);assert.doesNotMatch(JSON.stringify(value),/PRIVATE/);
});
test('false recovery outcomes, live attempts and invalid scope fail closed',()=>{
 for(const change of [{state:'queued'},{state:'succeeded'},{outcome:'cancelled'},{recovery:{...recovery('tested_version'),id:'e'.repeat(32)+'\n'}},{recovery:{...recovery('tested_version'),current_matches:'true'}}])assert.throws(()=>checkedDelivery({...recovered('tested_version'),...change},chat,proposal));
 for(const change of [{source_writes:true},{scope:'source_write'},{classification:'retry'},{attempt_state:'running'},{path:'../escape'},{journal_sha256:null},{backup_sha256:null}])assert.throws(()=>checkedRecoveryReview({...review(),plan:{...review().plan,...change}},project,chat,proposal));
 assert.equal(checkedRecoveryReview({...review(),plan:{...review().plan,classification:'baseline_version',journal_sha256:null,backup_sha256:null}},project,chat,proposal).plan.journal_available,false);
});
test('recovery confirm has no write/retry authority and never retries an unknown response',async()=>{
 const calls=[];const client=new DeliveryRecoveryClient({get:async()=>({withdrawn:false,receipt:null}),post:async(path,body)=>{calls.push({path,body});throw new Error('Unknown recovery admission');}});
 await assert.rejects(client.confirm(intent,attempt()));assert.equal(calls.length,1);assert.deepEqual(calls[0].body,{request_id:intent.request_id,expected_sha256:intent.review_sha256,acknowledge_observation:true});
 assert.match(calls[0].path,/\/delivery\/recovery\/confirm$/);assert.deepEqual(await client.intent(intent,attempt()),{withdrawn:false,receipt:null});assert.equal(calls.length,1);
});
test('recovery request identities and task/run binding cannot change during admission',async()=>{
 for(const receipt of [{...recovered('tested_version'),task_id:'f'.repeat(32)},{...recovered('tested_version'),recovery:{...recovery('tested_version'),request_id:'a'.repeat(32)}}]){
  const client=new DeliveryRecoveryClient({get:async()=>({withdrawn:false,receipt}),post:async()=>receipt});
  await assert.rejects(client.confirm(intent,attempt()));await assert.rejects(client.intent(intent,attempt()));
 }
});
test('snapshot observations retain source recovery without claiming a baseline is delivery',()=>{
 const proof={chat,proposal_id:proposal,request_id:'b'.repeat(32),run_id:'c'.repeat(32),assignment_id:'d'.repeat(32),state:'completed',run_state:'ready_for_review',position:4,maximum_steps:4,integrity_confirmed:true,control:null,checks:[{phase:'before',passed:false,exit_code:1,cleanup_confirmed:true},{phase:'after',passed:true,exit_code:0,cleanup_confirmed:true}],approval:null,source_delivery:'not_applied',source_current:null,source_recovery:recovery('baseline_version'),scope:'registered_snapshot'};
 assert.equal(checkedVerification(proof,chat,proposal).source_recovery.classification,'baseline_version');
 assert.throws(()=>checkedVerification({...proof,source_recovery:recovery('tested_version')},chat,proposal));
 assert.throws(()=>checkedVerification({...proof,source_recovery:undefined},chat,proposal));
});

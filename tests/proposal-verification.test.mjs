import test from 'node:test';
import assert from 'node:assert/strict';
import {ProposalVerificationClient,checkedReview,checkedVerification,checkedIntent,verificationPath} from '../packages/client/src/proposalVerification.ts';
const proposal='a'.repeat(32),chat='chat',project='project';
const intent={version:1,chat,proposal,request_id:'b'.repeat(32),review_sha256:'c'.repeat(64)};
const receipt=()=>({chat,proposal_id:proposal,request_id:intent.request_id,run_id:'d'.repeat(32),assignment_id:'e'.repeat(32),
 state:'queued',run_state:'planned',position:0,maximum_steps:4,integrity_confirmed:true,control:null,checks:[],approval:null,source_delivery:'not_requested',scope:'registered_snapshot'});
const review=()=>({available:true,reason:'review_required',sha256:intent.review_sha256,receipt:null,plan:{chat,project,proposal_id:proposal,path:'src/feature.ts',permission_mode:'ask',protected_test_count:1,maximum_steps:4,deadline_seconds:180,execution_scope:'registered_snapshot',source_delivery:'separate_review_required',native_access:'current_windows_account',private_secret:'NEVER_PROPAGATE'}});

test('snapshot review/receipts strip unrelated fields and preserve scope and honest evidence',()=>{
 const value=checkedReview(review(),project,chat,proposal);assert.equal(value.plan.permission_mode,'ask');assert.doesNotMatch(JSON.stringify(value),/NEVER_PROPAGATE/);
 assert.equal(checkedVerification(receipt(),chat,proposal).source_delivery,'not_requested');
 const done={...receipt(),state:'completed',run_state:'ready_for_review',position:4,checks:[
  {phase:'before',passed:false,exit_code:1,cleanup_confirmed:true},
  {phase:'after',passed:true,exit_code:0,cleanup_confirmed:true}]};
 assert.equal(checkedVerification(done,chat,proposal).state,'completed');
 assert.equal(checkedVerification({...done,integrity_confirmed:false},chat,proposal).integrity_confirmed,false);
 assert.equal(checkedVerification({...done,integrity_confirmed:false,checks:[done.checks[0],{...done.checks[1],passed:false}]},chat,proposal).checks[1].passed,false);
});

test('unverified completion, retargeting and changed approval identities fail closed',()=>{
 for(const change of [{state:'completed'},{chat:'foreign'},{proposal_id:'f'.repeat(32)},{position:5},{source_delivery:'applied'},
  {control:'resume'},{state:{}},{checks:[{phase:'after',passed:true,exit_code:0,cleanup_confirmed:true}]},
  {approval:{id:'f'.repeat(32),action:'execute'}},{run_id:'d'.repeat(32)+'\n'}]){
  assert.throws(()=>checkedVerification({...receipt(),...change},chat,proposal));
 }
 assert.throws(()=>checkedVerification({...receipt(),run_id:'f'.repeat(32)},chat,proposal,receipt()));
 for(const change of [{project:'foreign'},{native_access:'sandboxed'},{execution_scope:'project_source'},{protected_test_count:0},{permission_mode:'automatic'}])assert.throws(()=>checkedReview({...review(),plan:{...review().plan,...change}},project,chat,proposal));
});

test('approval intent pins one request and transport performs no retry after uncertain confirmation',async()=>{
 const calls=[];const client=new ProposalVerificationClient({get:async()=>({withdrawn:false,receipt:null}),post:async(path,body)=>{calls.push({path,body});throw new Error('Uncertain response');}});
 await assert.rejects(client.confirm(intent));assert.equal(calls.length,1);
 assert.deepEqual(calls[0].body,{request_id:intent.request_id,expected_sha256:intent.review_sha256,allow_native_execution:true});
 assert.equal(calls[0].path,verificationPath(chat,proposal)+'/confirm');
 assert.deepEqual(await client.request(intent),{withdrawn:false,receipt:null});assert.equal(calls.length,1);
 for(const change of [{actor:'foreign'},{chat:'other'},{request_id:'../escape'},{review_sha256:intent.review_sha256+'\n'}])assert.throws(()=>checkedIntent({...intent,...change},chat,proposal));
 assert.throws(()=>verificationPath('../escape',proposal));assert.throws(()=>verificationPath(chat,proposal+'\n'));
});

test('controls and step decisions target only the bound canonical verification',async()=>{
 const calls=[];const client=new ProposalVerificationClient({get:async()=>review(),post:async(path,body)=>{calls.push({path,body});return receipt();}});
 await client.control(receipt(),'pause');assert.deepEqual(calls[0].body,{action:'pause'});
 await client.approve({...receipt(),state:'waiting_approval',run_state:'waiting_approval',approval:{id:'f'.repeat(32),action:'execute'}});
 assert.deepEqual(calls[1].body,{approval_id:'f'.repeat(32)});
 await assert.rejects(client.control(receipt(),'anything'));assert.equal(calls.length,2);
 const other=new ProposalVerificationClient({get:async()=>review(),post:async()=>({...receipt(),run_id:'f'.repeat(32)})});
 await assert.rejects(other.control(receipt(),'cancel'));
});

test('withdrawal cannot be rewritten as cancelled execution or contradictory recovery',async()=>{
 const calls=[];const client=new ProposalVerificationClient({get:async()=>({withdrawn:false,receipt:receipt()}),post:async(path,body)=>{calls.push({path,body});return {withdrawn:false,receipt:receipt()};}});
 const result=await client.withdraw(intent);assert.equal(result.withdrawn,false);assert.equal(result.receipt.state,'queued');
 assert.deepEqual(calls[0].body,{request_id:intent.request_id});
 const malformed=new ProposalVerificationClient({get:async()=>({withdrawn:true,receipt:receipt()}),post:async()=>null});
 await assert.rejects(malformed.request(intent));
});

test('private revision reviews require registered-scope proof and preserve historical reviews',()=>{
 assert.equal(checkedReview(review(),project,chat,proposal).plan.snapshot_kind,'registered');
 const revised={...review(),plan:{...review().plan,snapshot_kind:'private_revision',prior_run_id:'f'.repeat(32),registered_workspace_sha256:'e'.repeat(64)}};
 assert.equal(checkedReview(revised,project,chat,proposal).plan.snapshot_kind,'private_revision');
 for(const change of [{snapshot_kind:'reset_source'},{prior_run_id:'../run'},{registered_workspace_sha256:'e'.repeat(64)+'\n'}])assert.throws(()=>checkedReview({...revised,plan:{...revised.plan,...change}},project,chat,proposal));
});

import test from 'node:test';
import assert from 'node:assert/strict';
import {ProposalDeliveryClient,checkedDelivery,checkedDeliveryReview,checkedDeliveryIntent} from '../packages/client/src/proposalDelivery.ts';
const chat='chat',proposal='a'.repeat(32),project='project',intent={version:1,chat,proposal,request_id:'b'.repeat(32),review_sha256:'c'.repeat(64)};
const receipt=()=>({chat,proposal_id:proposal,request_id:intent.request_id,run_id:'d'.repeat(32),task_id:'e'.repeat(32),state:'queued',outcome:'pending',written:[],source_current:null,approval_id:null,scope:'project_source'});
const review=()=>({available:true,reason:'review_required',receipt:null,sha256:intent.review_sha256,plan:{chat,project,proposal_id:proposal,run_id:'d'.repeat(32),path:'src/main.ts',before:'const n = 1;',after:'const n = 2;',grants_source_write:true,permission_mode:'full',scope:'project_source'}});
test('source-delivery decoder preserves distinct receipt outcomes and strips raw records',()=>{
 assert.equal(checkedDeliveryReview(review(),project,chat,proposal).plan.grants_source_write,true);
 const delivered={...receipt(),state:'succeeded',outcome:'delivered',written:['src/main.ts'],source_current:false,output:'PRIVATE'};
 assert.equal(checkedDelivery(delivered,chat,proposal).source_current,false);assert.doesNotMatch(JSON.stringify(checkedDelivery(delivered,chat,proposal)),/PRIVATE/);
 for(const [state,outcome] of [['cancelled','cancelled'],['failed','reconciliation_required'],['interrupted','reconciliation_required']])assert.equal(checkedDelivery({...receipt(),state,outcome},chat,proposal).outcome,outcome);
});
test('source-delivery decoder rejects false completion, traversal and retargeting',()=>{
 for(const change of [{outcome:'delivered'},{state:'succeeded',outcome:'delivered'},{scope:'snapshot'},{source_current:true},{approval_id:'f'.repeat(32)},{written:['../private']},{chat:'other'},{task_id:'e'.repeat(32)+'\n'}])assert.throws(()=>checkedDelivery({...receipt(),...change},chat,proposal));
 assert.throws(()=>checkedDelivery({...receipt(),task_id:'f'.repeat(32)},chat,proposal,receipt()));
 for(const change of [{project:'other'},{path:'C:/private'},{scope:'snapshot'},{before:''},{permission_mode:'auto'}])assert.throws(()=>checkedDeliveryReview({...review(),plan:{...review().plan,...change}},project,chat,proposal));
 assert.throws(()=>checkedDeliveryIntent({...intent,unexpected:true},chat,proposal));
});
test('source approval is never retried automatically and recovery cannot change the request',async()=>{
 const calls=[];const client=new ProposalDeliveryClient({get:async()=>({withdrawn:false,receipt:null}),post:async(path,body)=>{calls.push({path,body});throw new Error('Unknown admission');}});
 await assert.rejects(client.confirm(intent));assert.equal(calls.length,1);assert.deepEqual(calls[0].body,{request_id:intent.request_id,expected_sha256:intent.review_sha256,allow_source_write:true});
 assert.deepEqual(await client.intent(intent),{withdrawn:false,receipt:null});assert.equal(calls.length,1);
 const malformed=new ProposalDeliveryClient({get:async()=>({withdrawn:false,receipt:{...receipt(),request_id:'f'.repeat(32)}}),post:async()=>({withdrawn:true,receipt:receipt()})});
 await assert.rejects(malformed.intent(intent));await assert.rejects(malformed.intent(intent,true));
});
test('cancel and approval use the bound source task and never a command or root',async()=>{
 const calls=[];const client=new ProposalDeliveryClient({get:async()=>review(),post:async(path,body)=>{calls.push({path,body});return receipt();}});
 await client.control(receipt());assert.deepEqual(calls[0].body,{});assert.match(calls[0].path,/\/delivery\/cancel$/);
 await client.control({...receipt(),state:'waiting_approval',approval_id:'f'.repeat(32)},true);assert.deepEqual(calls[1].body,{approval_id:'f'.repeat(32)});
 await assert.rejects(client.control(receipt(),true));assert.equal(calls.length,2);
});

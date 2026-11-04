import {test} from 'node:test';
import assert from 'node:assert/strict';
import {TaskEvidenceClient,EvidenceChanged,outcomeFacts,chatOutcome} from '../packages/client/src/taskOutcome.ts';
const task=()=>({schema_version:1,task_id:'task',project_id:'project',session_id:'chat',connection_id:'connection',origin:'desktop',state:'completed',phase:'done',calls:1,steps:4,control:null,deadline:1000,proposal_id:'proposal',run_id:'run'});
const proposal=()=>({id:'proposal',project:'project',run:'run',state:'accepted',context_sha256:'a'.repeat(64),response_sha256:'b'.repeat(64),context:{files:[{path:'src/main.ts',sha256:'c'.repeat(64),protected:false,content:'return 41;\n'}]},response:{summary:'Return the correct value',patches:[{path:'src/main.ts',expected_sha256:'c'.repeat(64),old:'41',new:'42'}]}});
const run=()=>({id:'run',project:'project',state:'ready_for_review',steps:[{action:'execute',payload:{operation:'test'},expect:'failure'},{action:'execute',payload:{operation:'test'},expect:'success'}],results:[{state:'failed',expectation_met:true,evidence:[]},{state:'succeeded',expectation_met:true,evidence:['protected']}]});
const receipt=(id,state='succeeded',run='run')=>({id,run,target:'source:project',state,sha256:'d'.repeat(64),evidence:[]});
function setup(options={}) {
  const calls=[];let reads=0;
  const client=new TaskEvidenceClient({get:async path=>{
    calls.push(path);
    if(path==='/v1/coding-tasks/task')return {...task(),...(options.task||{}),...(options.changed&&++reads>1?{proposal_id:'new-proposal'}:{})};
    if(path==='/v1/repair-proposals/proposal')return {...proposal(),...(options.proposal||{})};
    if(path==='/v1/coding-runs/run'){if(options.runError)throw new Error('private server text');return {...run(),...(options.run||{})};}
    if(path==='/v1/coding-tasks/task/source-delivery'){if(options.deliveryError)throw new Error('private target text');return {task_id:'task',run_id:'run',deliveries:options.receipts||[]};}
    throw new Error('Unexpected read');
  }});
  return {client,calls};
}
test('coherent GET-only evidence separates proposal, protected execution and source delivery',async()=>{
  const {client,calls}=setup();const data=await client.read('task','project','chat',task()),facts=outcomeFacts(data);
  assert.equal(calls.length,5);assert.equal(calls.filter(p=>p==='/v1/coding-tasks/task').length,2);
  assert.equal(facts.proposal.files[0].path,'src/main.ts');assert.equal(facts.verified,true);
  assert.match(facts.delivery,/No source-delivery receipts/);
  assert.ok(calls.every(path=>!path.includes('accept')&&!path.includes('generate')&&!path.includes('confirm')));
});
test('foreign identities fail before dependent reads; concurrent task changes discard the whole bundle',async()=>{
  const foreign=setup({task:{project_id:'foreign'}});
  await assert.rejects(foreign.client.read('task','project','chat'));assert.equal(foreign.calls.length,1);
  const changed=setup({changed:true});await assert.rejects(changed.client.read('task','project','chat'),EvidenceChanged);
  const stale=setup();await assert.rejects(stale.client.read('task','project','chat',{...task(),proposal_id:'old'}),EvidenceChanged);assert.equal(stale.calls.length,1);
});
test('unavailable facets never become a claimed pass or source application',async()=>{
  const {client}=setup({runError:true,deliveryError:true});const data=await client.read('task','project','chat'),facts=outcomeFacts(data);
  assert.equal(data.run.status,'unavailable');assert.equal(facts.verified,false);assert.match(facts.verification,/no pass is inferred/);
  assert.match(facts.delivery,/no source application is inferred/);assert.equal(facts.proposal.files.length,1);
});
test('proposal/run, project/run and delivery/run mismatches do not produce combined evidence',async()=>{
  const {client}=setup({proposal:{run:'foreign'},run:{project:'foreign'},receipts:[receipt('d','succeeded','foreign')]});
  const data=await client.read('task','project','chat');
  assert.equal(data.proposal.status,'unavailable');assert.equal(data.run.status,'unavailable');assert.equal(data.deliveries.status,'unavailable');
  assert.equal(outcomeFacts(data).proposal,null);assert.equal(outcomeFacts(data).verified,false);
});
test('partial or contradictory execution cannot be summarized as protected tests passing',async()=>{
  for(const overrides of [{state:'failed'},{results:[]},{results:[{state:'failed',expectation_met:true,evidence:[]}]},{results:[{state:'failed',expectation_met:true,evidence:[]},{state:'failed',expectation_met:false,evidence:[]}]}]) {
    const {client}=setup({run:overrides});assert.equal(outcomeFacts(await client.read('task','project','chat')).verified,false);
  }
});
test('successful delivery receipts are counted independently from other outcomes',async()=>{
  const {client}=setup({receipts:[receipt('one'),receipt('two','failed'),receipt('three','queued')]});
  assert.equal(outcomeFacts(await client.read('task','project','chat')).delivery,'1 successful source delivery recorded; 2 other receipts.');
  const duplicate=setup({receipts:[receipt('one'),receipt('one')]});assert.equal((await duplicate.client.read('task','project','chat')).deliveries.status,'unavailable');
});
test('pending or failed generation does not invent proposal content or an execution run',async()=>{
  for(const [state,status] of [['generating','pending'],['failed','unavailable']]) {
    const {client,calls}=setup({task:{state:state==='generating'?'running':'failed',run_id:null},proposal:{state,response:null,run:null}});
    const data=await client.read('task','project','chat');
    assert.equal(data.proposal.status,status);assert.equal(data.run.status,'absent');assert.equal(data.deliveries.status,'absent');
    assert.equal(calls.length,3);assert.equal(outcomeFacts(data).verified,false);
  }
});

test('compact chat separates verified checks, application and missing evidence without technical record counts',async()=>{
  let data=await setup().client.read('task','project','chat');
  assert.deepEqual(chatOutcome(data),{summary:'Return the correct value',checks:'Checks passed',application:'Review before applying',verified:true,files:1,hasProposal:true});
  data=await setup({receipts:[receipt('one')]}).client.read('task','project','chat');
  assert.equal(chatOutcome(data).application,'Changes applied');
  data=await setup({runError:true,deliveryError:true}).client.read('task','project','chat');
  assert.equal(chatOutcome(data).checks,'Test results unavailable');assert.equal(chatOutcome(data).verified,false);
  assert.equal(chatOutcome(data).application,'Application status unavailable');
  data=await setup({proposal:{run:'foreign'}}).client.read('task','project','chat');
  assert.equal(chatOutcome(data).files,0);assert.equal(chatOutcome(data).hasProposal,false);
  assert.match(chatOutcome(data).summary,/unavailable/);
});

test('compact summaries remain bounded and never turn contradictory execution into success',async()=>{
  const record=proposal();record.response.summary='A bounded change. '.repeat(100);
  const data=await setup({proposal:record,run:{state:'failed'}}).client.read('task','project','chat');
  const result=chatOutcome(data);assert.ok(result.summary.length<=361);assert.equal(result.verified,false);assert.equal(result.checks,'Checks not confirmed');
});

test('host timeout is explained without exposing provider output or trusting foreign records',async()=>{
  const failed={state:'failed',response:null,run:null,error:'provider_timeout'};
  let data=await setup({task:{state:'failed',run_id:null},proposal:failed}).client.read('task','project','chat');
  assert.match(chatOutcome(data).summary,/model request timed out/);
  assert.equal(chatOutcome(data).hasProposal,false);
  assert.equal(chatOutcome(data).verified,false);
  data=await setup({task:{state:'failed',run_id:null},proposal:{...failed,error:'provider_http_429'}}).client.read('task','project','chat');
  assert.match(chatOutcome(data).summary,/provider rate limit/);
  data=await setup({task:{state:'failed'},proposal:{...failed,run:'foreign'}}).client.read('task','project','chat');
  assert.match(chatOutcome(data).summary,/unavailable/);
  for(const bad of [{error:'PRIVATE_PROVIDER_BODY'},{project:'foreign'},{error:'__proto__'},{error:'constructor'}]){
    data=await setup({task:{state:'failed',run_id:null},proposal:{...failed,...bad}}).client.read('task','project','chat');
    assert.match(chatOutcome(data).summary,/unavailable/);
    assert.doesNotMatch(chatOutcome(data).summary,/PRIVATE_PROVIDER_BODY|model request timed out/);
  }
});

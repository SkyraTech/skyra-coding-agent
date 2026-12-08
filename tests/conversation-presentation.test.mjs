import {test} from 'node:test';
import assert from 'node:assert/strict';
import {savedActivity,taskExplanation,hasRecordedTask,documentActivity,documentToolActivity,goalInstructionIds} from '../apps/desktop/src/conversationPresentation.ts';

test('goal progress hides authority payloads and identifies same-chat automated instructions',()=>{
 const row={kind:'coding.goal_turn_started',run_id:'a'.repeat(32),turn_id:'b'.repeat(32),message_id:12,round:1,project:'p',chat:'c',private:'PRIVATE_CONTEXT'};
 const messages=[{role:'tool',content:JSON.stringify(row)}];
 assert.deepEqual([...goalInstructionIds(messages,'p','c')],[12]);
 assert.equal(goalInstructionIds(messages,'p','other').size,0);
 assert.equal(goalInstructionIds([{...messages[0],role:'user'}],'p','c').size,0);
 assert.doesNotMatch(JSON.stringify(savedActivity(messages[0].content)),/PRIVATE_CONTEXT|bbbb/);
 for(const kind of ['coding.goal_started','coding.goal_round_reserved','coding.goal_turn_started','coding.goal_control']){
  const result=savedActivity(JSON.stringify({kind,private:'PRIVATE_CONTEXT'}));
  assert.equal(result.technical_details,false);assert.doesNotMatch(JSON.stringify(result),/PRIVATE_CONTEXT/);
 }
});

test('recovery history is readable, hides private proof and distinguishes baseline from delivery',()=>{
 const event={kind:'coding.source_delivery_reconciled',proposal_id:'a'.repeat(32),request_id:'b'.repeat(32),recovery_id:'c'.repeat(32),review_sha256:'d'.repeat(64),plan:{classification:'tested_version',scope:'delivery_observation',source_writes:false,raw_journal:'PRIVATE_BACKUP'}};
 assert.equal(savedActivity(JSON.stringify(event)).title,'Source recovery recorded');assert.doesNotMatch(JSON.stringify(savedActivity(JSON.stringify(event))),/PRIVATE_BACKUP/);
 const baseline={...event,plan:{...event.plan,classification:'baseline_version'}};
 assert.equal(savedActivity(JSON.stringify(baseline)).title,'Baseline recovery recorded');assert.match(savedActivity(JSON.stringify(baseline)).description,/not completed delivery/);
 for(const change of [{scope:'write_source'},{source_writes:true},{classification:'force_success'}]){const result=savedActivity(JSON.stringify({...event,plan:{...event.plan,...change}}));assert.equal(result.title,'Recovery record unavailable');assert.equal(result.technical_details,false);}
 for(const kind of ['coding.source_delivery_approved','coding.change_approved']){const result=savedActivity(JSON.stringify({kind,raw_journal:'PRIVATE_BACKUP'}));assert.equal(result.technical_details,false);assert.doesNotMatch(JSON.stringify(result),/PRIVATE_BACKUP/);}
});
test('document tool summaries hide technical identities and reject unsafe output names',()=>{
  const base={kind:'coding.investigation_result',action:'document',round:1,result:{job_id:'a'.repeat(32),render_verified:false,files:[{name:'output.docx',size_bytes:1200,sha256:'b'.repeat(64)}]}};
  assert.match(documentToolActivity(JSON.stringify(base)).description,/output.docx/);
  assert.doesNotMatch(JSON.stringify(documentToolActivity(JSON.stringify(base))),/sha256|aaaa|bbbb/);
  assert.equal(documentToolActivity(JSON.stringify({...base,result:{...base.result,files:[{name:'../private.env',size_bytes:1}]}})),null);
  assert.match(documentToolActivity(JSON.stringify({...base,result:{error:'PRIVATE'}})).title,/unavailable/);
  assert.doesNotMatch(JSON.stringify(documentToolActivity(JSON.stringify({...base,result:{error:'PRIVATE'}}))),/PRIVATE/);
});
test('document summaries show recorded state without exposing hashes or inventing verification',()=>{
  const base={kind:'coding.document_status',job_id:'a'.repeat(32),operation:'create',state:'completed',execution:'finished',has_artifacts:true};
  assert.match(documentActivity(JSON.stringify(base)).description,/not been verified/);
  assert.doesNotMatch(JSON.stringify(documentActivity(JSON.stringify(base))),/aaaa|job_id/);
  const stopped=documentActivity(JSON.stringify({...base,state:'cancelled',execution:'running',has_artifacts:false}));
  assert.match(stopped.description,/may still be finishing/);
  for(const extra of [{state:'__proto__'},{operation:'__proto__'},{job_id:'../outside'},{has_artifacts:false},{execution:'running'}])assert.equal(documentActivity(JSON.stringify({...base,...extra})),null);
  const admitted=documentActivity(JSON.stringify({kind:'coding.document_requested',job_id:'b'.repeat(32),operation:'read',request_sha256:'c'.repeat(64)}));
  assert.match(admitted.description,/not yet confirmed/);
});
test('document dependency summaries distinguish waiting, readiness and no dependent submission',()=>{
 const base={kind:'coding.document_dependency',job_id:'a'.repeat(32),turn_id:'b'.repeat(32)};
 assert.match(documentActivity(JSON.stringify({...base,phase:'waiting'})).description,/No extra model calls/);
 assert.match(documentActivity(JSON.stringify({...base,phase:'ready'})).description,/can continue/);
 assert.match(documentActivity(JSON.stringify({...base,phase:'deadline'})).description,/No dependent operation/);
 assert.equal(documentActivity(JSON.stringify({...base,phase:'__proto__'})),null);
});
test('known records describe actual saved outcomes without claiming delivery or inference',()=>{
  const receipt=savedActivity(JSON.stringify({kind:'coding.submitted',interpretation:'Everything deployed'}));
  assert.equal(receipt.title,'Task accepted');assert.match(receipt.description,/does not confirm completion/);
  const completed=savedActivity(JSON.stringify({kind:'coding.observed',task:{state:'completed'}}));
  assert.equal(completed.title,'Snapshot tests passed');assert.match(completed.description,/Delivery.*separate/);
  const stopped=savedActivity(JSON.stringify({kind:'coding.observed',task:{state:'running',control:'cancel'}}));
  assert.equal(stopped.title,'Cancellation requested');assert.match(stopped.description,/acknowledge/);
  assert.match(taskExplanation('waiting_review'),/Review/);
});
test('unknown, malformed and delegated records remain truthful display-only projections',()=>{
  for(const content of ['not JSON','null','[]','42'])assert.equal(savedActivity(content).title,'Saved tool output');
  for(const state of ['__proto__','made_up',{},null])assert.match(taskExplanation(state),/recorded/);
  const unknown=savedActivity(JSON.stringify({kind:'unknown',summary:'Deployed production'}));
  assert.doesNotMatch(unknown.description,/Deployed/);
  const delegated=savedActivity(JSON.stringify({kind:'coding.request',goal:'Review selected sources'}));
  assert.equal(delegated.title,'Jarvis requested coding work');assert.equal(delegated.goal,'Review selected sources');
});
test('current status is folded into saved evidence only for the exact latest task and scope',()=>{
  const task={task_id:'task',project_id:'project',session_id:'session',state:'completed',phase:'test',control:null};
  const record=t=>({role:'tool',content:JSON.stringify({kind:'coding.observed',task:t})});
  assert.equal(hasRecordedTask([record(task)],task),true);
  for(const change of [{project_id:'foreign'},{session_id:'foreign'},{task_id:'other'},{state:'running'},{phase:'execute'},{control:'cancel'}])assert.equal(hasRecordedTask([record({...task,...change})],task),false);
  assert.equal(hasRecordedTask([record(task),record({...task,state:'running'})],task),false);
  assert.equal(hasRecordedTask([{role:'tool',content:'null'},record(task)],task),true);
});

test('format correction activity is bounded and never displays rejected model output',()=>{
 const record={kind:'coding.investigation_protocol',turn_id:'a'.repeat(32),round:1,remaining_calls:3,phase:'correction_requested',reason:'invalid_decision',raw:'PRIVATE_MODEL_OUTPUT'};
 const correction=savedActivity(JSON.stringify(record));assert.equal(correction.title,'Correcting response format');
 assert.doesNotMatch(JSON.stringify(correction),/PRIVATE/);assert.match(correction.description,/without executing/);
 const stopped=savedActivity(JSON.stringify({...record,round:2,remaining_calls:2,phase:'stopped',reason:'correction_exhausted'}));
 assert.equal(stopped.tone,'attention');assert.match(stopped.description,/not verified/);
 for(const changes of [{round:5},{round:'1'},{remaining_calls:4},{phase:'PRIVATE_PHASE'},{reason:{toString:null}},{turn_id:'foreign'}]){
  const view=savedActivity(JSON.stringify({...record,...changes}));assert.equal(view.title,'Saved tool activity');assert.doesNotMatch(view.description,/PRIVATE/);
 }
});

test('document reuse and unconfirmed admission do not imply a new successful job',()=>{
 const base={kind:'coding.investigation_result',action:'document',round:2,result:{
  job_id:'a'.repeat(32),operation:'create',state:'failed',execution:'finished',has_artifacts:false,
  failure:'execution_failed',reused_existing_job:true}};
 const reused=documentToolActivity(JSON.stringify(base));
 assert.equal(reused.title,'Existing document job reused');assert.equal(reused.tone,'attention');
 assert.match(reused.description,/No new job/);assert.match(reused.description,/failed/);
 const unknown=documentToolActivity(JSON.stringify({...base,result:{error_code:'document_admission_unconfirmed',error:'PRIVATE_DETAIL'}}));
 assert.equal(unknown.title,'Document admission is unconfirmed');assert.doesNotMatch(unknown.description,/PRIVATE/);
 assert.match(unknown.description,/No replacement job/);
});

test('proposed goal plans do not become approval or verified acceptance in history',()=>{
 const row={kind:'coding.investigation_result',action:'plan',turn_id:'a'.repeat(32),round:1,result:{
  goal_id:'a'.repeat(32),user_message_id:1,revision:1,state:'proposed',acceptance_state:'unverified',starts_work:false,
  objective:'Inspect the synthetic feature',steps:[{id:'1',description:'Inspect files',state:'proposed'}],
  acceptance:[{id:'1',description:'Cite actual evidence',state:'unverified'}],assumptions:[],questions:[]}};
 const view=savedActivity(JSON.stringify(row));assert.equal(view.title,'Plan proposed');
 assert.match(view.description,/1 proposed step/);assert.match(view.description,/unverified/);assert.match(view.description,/not been authorized/);
 assert.deepEqual(view.plan.steps,['Inspect files']);
 const recalled={...row,action:'goal',turn_id:'b'.repeat(32),result:{...row.result,source_message_id:2,source_sha256:'c'.repeat(64)}};
 assert.equal(savedActivity(JSON.stringify(recalled)).title,'Earlier plan recalled');
 for(const change of [{source_message_id:0},{source_sha256:'not-a-hash'},{acceptance_state:'passed'}])assert.notEqual(savedActivity(JSON.stringify({...recalled,result:{...recalled.result,...change}})).title,'Earlier plan recalled');
 for(const change of [{state:'completed'},{acceptance_state:'passed'},{starts_work:true},{goal_id:'b'.repeat(32)},
  {steps:[{id:'1',description:'Unsafe',state:'applied'}]},{user_message_id:'1'}]){
  assert.notEqual(savedActivity(JSON.stringify({...row,result:{...row.result,...change}})).title,'Plan proposed');
 }
});

test('file proposal projection distinguishes a draft replacement from applied or tested code',()=>{
 const row={kind:'coding.investigation_result',action:'change',turn_id:'a'.repeat(32),round:2,result:{
  turn_id:'a'.repeat(32),proposal_id:'b'.repeat(32),path:'src/feature.ts',state:'proposed',applied:false,tests_run:false,
  source_sha256:'c'.repeat(64),proposed_sha256:'d'.repeat(64),before:'count = 1',after:'count = 2'}};
 const view=savedActivity(JSON.stringify(row));assert.equal(view.title,'File change proposed');
 assert.deepEqual(view.change,{id:'b'.repeat(32),path:'src/feature.ts',before:'count = 1',after:'count = 2'});assert.match(view.description,/unapplied, untested proposal/);
 for(const change of [{applied:true},{tests_run:true},{state:'completed'},{turn_id:'e'.repeat(32)},{path:'../escape.ts'},
  {source_sha256:'bad'},{after:'count = 1'}])assert.notEqual(savedActivity(JSON.stringify({...row,result:{...row.result,...change}})).title,'File change proposed');
});

test('model-observed verification shows scoped evidence without raw logs or completion inflation',()=>{
 const proof={chat:'chat',proposal_id:'a'.repeat(32),request_id:'b'.repeat(32),run_id:'c'.repeat(32),assignment_id:'d'.repeat(32),
  state:'completed',run_state:'ready_for_review',position:4,maximum_steps:4,integrity_confirmed:true,control:null,approval:null,
  checks:[{phase:'before',passed:false,exit_code:1,cleanup_confirmed:true},{phase:'after',passed:true,exit_code:0,cleanup_confirmed:true}],
  source_delivery:'not_requested',scope:'registered_snapshot',stdout:'PRIVATE_RAW_OUTPUT'};
 const row={kind:'coding.investigation_result',action:'verification',round:1,turn_id:'e'.repeat(32),result:proof};
 const view=savedActivity(JSON.stringify(row));assert.equal(view.title,'Snapshot verification passed');
 assert.match(view.description,/Before change: not passed/);assert.match(view.description,/After change: passed/);
 assert.match(view.description,/source delivery.*separate/);assert.doesNotMatch(JSON.stringify(view),/PRIVATE_RAW/);
 assert.notEqual(savedActivity(JSON.stringify({...row,result:{...proof,integrity_confirmed:false}})).tone,'success');
 const missing=savedActivity(JSON.stringify({...row,result:{error_code:'verification_unavailable',error:'PRIVATE'}}));
 assert.equal(missing.title,'Verification evidence unavailable');assert.doesNotMatch(JSON.stringify(missing),/PRIVATE/);
});

test('owner outcome activity never renders private receipts or pretends to independently verify the goal',()=>{
 for(const row of [{kind:'coding.goal_outcome',run_id:'a'.repeat(32),request_id:'b'.repeat(32),plan:{private:'PRIVATE_RECEIPT'}},{kind:'coding.goal_outcome',run_id:'invalid',raw:'PRIVATE_RECEIPT'}]){
  const view=savedActivity(JSON.stringify(row));assert.equal(view.technical_details,false);
  assert.doesNotMatch(JSON.stringify(view),/PRIVATE_RECEIPT/);assert.notEqual(view.tone,'success');
 }
});

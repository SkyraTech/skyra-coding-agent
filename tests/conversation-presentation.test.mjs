import {test} from 'node:test';
import assert from 'node:assert/strict';
import {savedActivity,taskExplanation,hasRecordedTask,documentActivity,documentToolActivity} from '../apps/desktop/src/conversationPresentation.ts';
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

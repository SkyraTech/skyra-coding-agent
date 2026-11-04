import {test} from 'node:test';
import assert from 'node:assert/strict';
import {recordedTaskId,scopedTask,runEvidence} from '../packages/client/src/taskReview.ts';
const task={schema_version:1,task_id:'task',project_id:'project',session_id:'chat',connection_id:'connection',origin:'desktop',state:'completed',phase:'done',calls:1,steps:4,control:null,deadline:1000,proposal_id:'proposal',run_id:'run'};
test('saved references remain non-authoritative and bound to selected conversation',()=>{
  assert.equal(recordedTaskId(JSON.stringify({kind:'coding.submitted',task_id:'task'}),'project','chat'),'task');
  assert.equal(recordedTaskId(JSON.stringify({kind:'coding.observed',task}),'project','chat'),'task');
  for(const value of [null,[],{kind:'coding.observed',task:{...task,session_id:'foreign'}},{kind:'coding.submitted',task_id:'../escape'},{kind:'unknown',task_id:'task'},{kind:'coding.submitted',task_id:'task',session_id:'foreign'}])assert.equal(recordedTaskId(JSON.stringify(value),'project','chat'),null);
  assert.equal(scopedTask(task,'task','project','chat').task_id,'task');
  for(const fields of [{task_id:'other'},{project_id:'foreign'},{session_id:'foreign'}])assert.throws(()=>scopedTask({...task,...fields},'task','project','chat'));
});
test('execution evidence keeps expected baseline failure distinct from unsuccessful workflow',()=>{
  const raw={id:'run',project:'project',state:'ready_for_review',steps:[{action:'execute',payload:{operation:'test'},expect:'failure'},{action:'execute',payload:{operation:'test'},expect:'success'}],results:[{state:'failed',expectation_met:true,evidence:['reference']}]};
  const decoded=runEvidence(raw,'run','project');
  assert.equal(decoded.steps[0].state,'failed');assert.equal(decoded.steps[0].matched,true);
  assert.equal(decoded.steps[1].state,'Not recorded');assert.equal(decoded.steps[1].matched,null);
  for(const change of [{id:'other'},{project:'foreign'},{results:[{state:'failed',expectation_met:'true',evidence:[]}]},{steps:[{action:'shell',payload:{},expect:'success'}]}])assert.throws(()=>runEvidence({...raw,...change},'run','project'));
});

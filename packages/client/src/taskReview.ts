import { object, text } from './catalog.ts';
import { identifier } from './index.ts';
import { codingTask } from './tasks.ts';
export function scopedTask(raw:unknown,id:string,project:string,session:string) {
  const task=codingTask(raw);
  if(task.task_id!==id||task.project_id!==project||task.session_id!==session)throw new TypeError('Task outside selected project or chat');
  return task;
}
/** A saved reference is navigation input only; always fetch and validate its task. */
export function recordedTaskId(content:string,project:string,session:string):string|null {
  try {
    const item=object(JSON.parse(content));
    if(item.kind==='coding.submitted'||item.kind==='coding.revision_requested') {
      if(item.kind==='coding.revision_requested'&&(item.project_id!==project||item.session_id!==session))return null;
      if(item.session_id!==undefined&&item.session_id!==session)return null;
      if(item.project_id!==undefined&&item.project_id!==project)return null;
      return identifier(text(item.task_id,64));
    }
    if(item.kind==='coding.observed') {
      const task=object(item.task);
      if(task.project_id!==project||task.session_id!==session)return null;
      return identifier(text(task.task_id,64));
    }
  } catch { /* Unknown legacy output remains readable without a navigable identity. */ }
  return null;
}
export function runEvidence(raw:unknown,id:string,project:string) {
  const run=object(raw);
  if(run.id!==id||run.project!==project||!Array.isArray(run.steps)||run.steps.length>100||!Array.isArray(run.results)||run.results.length>run.steps.length)throw new TypeError('Invalid run evidence binding');
  const state=text(run.state,64);
  const results=run.results;
  const steps=run.steps.map((raw,index)=>{
    const step=object(raw),payload=object(step.payload);
    if(!['execute','write','read'].includes(String(step.action))||!['success','failure','complete'].includes(String(step.expect)))throw new TypeError('Invalid run step');
    const label=step.action==='execute'&&payload.operation==='test'?'Test execution':step.action==='write'?'Snapshot change':step.action==='read'?'Snapshot inspection':'Execution';
    const value=results[index];
    if(value===undefined)return {label,expected:String(step.expect),state:'Not recorded',matched:null as boolean|null,evidence:[] as string[]};
    const result=object(value);
    if(typeof result.expectation_met!=='boolean'||!Array.isArray(result.evidence)||result.evidence.length>100)throw new TypeError('Invalid run result');
    return {label,expected:String(step.expect),state:text(result.state,64),matched:result.expectation_met,evidence:result.evidence.map(v=>text(v,1024))};
  });
  return {id,state,steps};
}

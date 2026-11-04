import {object} from './catalog.ts';
import {identifier,type ReadTransport} from './index.ts';
import {proposalReview,proposalFailure,type ProposalReview} from './proposal.ts';
import {deliveryReceipt,type DeliveryReceipt} from './delivery.ts';
import {scopedTask,runEvidence} from './taskReview.ts';
import type {CodingTask} from './tasks.ts';

export type Evidence<T> = {status:'available';value:T}|{status:'absent'|'pending'}|{status:'unavailable';message:string};
export type TaskEvidence = {
  task:CodingTask;
  proposal:Evidence<ProposalReview>;
  run:Evidence<ReturnType<typeof runEvidence>>;
  deliveries:Evidence<DeliveryReceipt[]>;
};
export class EvidenceChanged extends Error {
  constructor(){super('Task evidence changed while loading. Refresh task status and try again.');}
}
export function sameTaskEvidence(a:CodingTask,b:CodingTask):boolean {
  return (['task_id','project_id','session_id','connection_id','state','phase','proposal_id','run_id','control','calls','steps'] as const).every(key=>a[key]===b[key]);
}
function facet<T>(result:PromiseSettledResult<Evidence<T>>,message:string):Evidence<T> {
  return result.status==='fulfilled'?result.value:{status:'unavailable',message};
}
/** GET-only capability. No admission, acceptance, delivery or provider commands. */
export class TaskEvidenceClient {
  #transport:ReadTransport;
  constructor(transport:ReadTransport){this.#transport=transport;}
  async read(id:string,project:string,session:string,expected?:CodingTask):Promise<TaskEvidence> {
    identifier(id);identifier(project);identifier(session);
    const readTask=async()=>scopedTask(await this.#transport.get(`/v1/coding-tasks/${id}`),id,project,session);
    const task=await readTask();
    if(expected&&!sameTaskEvidence(task,expected))throw new EvidenceChanged();
    const proposal:Promise<Evidence<ProposalReview>>=task.proposal_id?(async()=>{
      const raw=await this.#transport.get(`/v1/repair-proposals/${task.proposal_id}`);
      if(task.run_id&&object(raw).run!==task.run_id)throw new TypeError('Proposal/run mismatch');
      const failure=proposalFailure(raw,task.proposal_id!,project);
      if(failure)return {status:'unavailable',message:failure};
      const decoded=proposalReview(raw,task.proposal_id!,project);
      if(decoded===null)return {status:'pending'};
      return {status:'available',value:decoded};
    })():Promise.resolve({status:'absent'});
    const run:Promise<TaskEvidence['run']>=task.run_id?(async()=>({status:'available',value:runEvidence(await this.#transport.get(`/v1/coding-runs/${task.run_id}`),task.run_id!,project)}))():Promise.resolve({status:'absent'});
    const deliveries:Promise<TaskEvidence['deliveries']>=task.run_id?(async()=>{
      const raw=object(await this.#transport.get(`/v1/coding-tasks/${id}/source-delivery`));
      if(raw.task_id!==id||raw.run_id!==task.run_id||!Array.isArray(raw.deliveries)||raw.deliveries.length>100)throw new TypeError('Delivery catalogue mismatch');
      const values=raw.deliveries.map(deliveryReceipt);
      if(values.some(value=>value.run!==task.run_id)||new Set(values.map(v=>v.id)).size!==values.length)throw new TypeError('Delivery identity mismatch');
      return {status:'available',value:values};
    })():Promise.resolve({status:'absent'});
    const results=await Promise.allSettled([proposal,run,deliveries] as const);
    const latest=await readTask();
    if(!sameTaskEvidence(task,latest))throw new EvidenceChanged();
    return {task:latest,
      proposal:facet(results[0],'The change summary is unavailable. Open task details to inspect the records.'),
      run:facet(results[1],'Execution records could not be verified.'),
      deliveries:facet(results[2],'Source-delivery records could not be verified.')};
  }
}

/** Facts only: proposal text is labelled as a recorded proposal, not execution proof. */
export function outcomeFacts(data:TaskEvidence) {
  const proposal=data.proposal.status==='available'?data.proposal.value:null;
  let verification='No execution run is attached.',verified=false;
  if(data.run.status==='unavailable')verification='Execution evidence is unavailable; no pass is inferred.';
  else if(data.run.status==='available') {
    const run=data.run.value,tests=run.steps.filter(step=>step.label==='Test execution'),last=tests.at(-1);
    verified=run.state==='ready_for_review'&&run.steps.length>0&&run.steps.every(step=>step.matched===true)&&!!last&&last.state==='succeeded'&&last.expected==='success'&&last.matched===true;
    verification=verified?'Recorded protected test execution passed.':run.steps.some(s=>s.matched===false)?'A recorded workflow expectation was not met.':'Execution is incomplete or lacks a confirmed final protected-test result.';
  }
  let delivery='No execution run is attached.';
  if(data.deliveries.status==='unavailable')delivery='Delivery evidence is unavailable; no source application is inferred.';
  else if(data.deliveries.status==='available') {
    const rows=data.deliveries.value,success=rows.filter(row=>row.state==='succeeded').length;
    delivery=!rows.length?'No source-delivery receipts are recorded.':`${success} successful source ${success===1?'delivery':'deliveries'} recorded; ${rows.length-success} other ${rows.length-success===1?'receipt':'receipts'}.`;
  }
  return {proposal,verified,verification,delivery};
}

/** Compact display facts; full records remain available through the scoped inspector. */
export function chatOutcome(data:TaskEvidence) {
  const facts=outcomeFacts(data);
  const raw=facts.proposal?.summary.replace(/\s+/g,' ').trim();
  const summary=raw?(raw.length>360?raw.slice(0,360).replace(/\s+\S*$/,'')+'…':raw):
    data.proposal.status==='pending'?'The change summary is still being prepared.':
    data.proposal.status==='unavailable'?data.proposal.message:'No change summary is available for this task.';
  const checks=facts.verified?'Checks passed':data.run.status==='unavailable'?'Test results unavailable':
    data.run.status==='available'&&data.run.value.steps.some(step=>step.matched===false)?'Checks need attention':'Checks not confirmed';
  let application='';
  if(data.deliveries.status==='unavailable')application='Application status unavailable';
  else if(data.deliveries.status==='available') {
    const rows=data.deliveries.value;
    application=rows.some(row=>row.state==='succeeded')?'Changes applied':
      rows.some(row=>['queued','running'].includes(row.state))?'Application pending':
      rows.length?'Application needs attention':facts.verified?'Review before applying':'';
  }
  return {summary,checks,application,verified:facts.verified,files:facts.proposal?.files.length||0,hasProposal:!!facts.proposal};
}

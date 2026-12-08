import {documentFailure} from './documentFailure.ts';
import {checkedVerification} from '../../../packages/client/src/proposalVerification.ts';
export type SavedActivity = { title: string; description: string; tone: string; technical_details?:false; goal?: string; plan?:{steps:string[];acceptance:string[];assumptions:string[];questions:string[]}; change?:{id:string;path:string;before:string;after:string} };
export function goalInstructionIds(messages:{role:string;content:string}[],project:string,chat:string):Set<number>{
 const ids=new Set<number>();
 for(const message of messages){
  if(message.role!=='tool')continue;
  try{const row=JSON.parse(message.content);
   if(row?.kind==='coding.goal_turn_started'&&row.project===project&&row.chat===chat&&[row.run_id,row.turn_id].every(value=>typeof value==='string'&&/^[a-f0-9]{32}$/.test(value))&&Number.isSafeInteger(row.message_id)&&row.message_id>0&&Number.isInteger(row.round)&&row.round>=1&&row.round<=3)ids.add(row.message_id);
  }catch{/* Malformed records confer no automated-message identity. */}
 }
 return ids;
}
export function verificationActivity(content:string):SavedActivity|null{
 try{
  const row=JSON.parse(content),p=row?.result;
  if(row?.kind!=='coding.investigation_result'||row.action!=='verification'||!Number.isInteger(row.round)||row.round<1||row.round>3||typeof row.turn_id!=='string'||!/^[a-f0-9]{32}$/.test(row.turn_id)||!p||typeof p!=='object')return null;
  if(p.error_code==='verification_unavailable')return {title:'Verification evidence unavailable',description:'The saved verification could not be confirmed. No work was started by this observation.',tone:'attention'};
  if(typeof p.chat!=='string'||typeof p.proposal_id!=='string')return null;
  const proof=checkedVerification(p,p.chat,p.proposal_id),complete=proof.state==='completed'&&proof.integrity_confirmed;
  const title=complete?'Snapshot verification passed':!proof.integrity_confirmed?'Snapshot verification needs review':proof.control==='cancel'?'Snapshot cancellation requested':`Snapshot verification: ${proof.state.replaceAll('_',' ')}`;
  const checks=proof.checks.map(c=>`${c.phase==='before'?'Before change':'After change'}: ${c.passed?'passed':'not passed'}${c.exit_code===null?'':` (exit ${c.exit_code})`}${c.cleanup_confirmed?'':', cleanup unconfirmed'}`).join('. ');
  const locations=proof.checks.filter(c=>!c.passed&&c.diagnostics?.available).flatMap(c=>c.diagnostics!.locations.map(l=>`${l.path}:${l.line}${l.code?` (${l.code})`:''}`)).slice(0,8);
  const delivery=proof.source_delivery==='delivered'?`Project-file delivery recorded${proof.source_current?'':'; the file has changed since delivery'}. `:proof.source_delivery==='not_requested'?'':`Source delivery: ${proof.source_delivery.replaceAll('_',' ')}. `;
  return {title,description:`${checks?checks+'. ':''}${locations.length?`Reported locations (untrusted): ${locations.join(', ')}. `:''}${delivery}Registered snapshot evidence only. Project source delivery and overall acceptance are separate.`,tone:complete?'success':!proof.integrity_confirmed||['failed','blocked','budget_limited'].includes(proof.state)?'attention':'neutral'};
 }catch{return null;}
}
export function changeActivity(content:string):SavedActivity|null{
 try{
  const row=JSON.parse(content),p=row?.result;
  if(row?.kind!=='coding.investigation_result'||row.action!=='change'||!Number.isInteger(row.round)||row.round<1||row.round>3||!p||typeof row.turn_id!=='string'||!/^[a-f0-9]{32}$/.test(row.turn_id)||p.turn_id!==row.turn_id||typeof p.proposal_id!=='string'||!/^[a-f0-9]{32}$/.test(p.proposal_id)||p.state!=='proposed'||p.applied!==false||p.tests_run!==false)return null;
  if(typeof p.path!=='string'||!p.path||p.path.length>512||p.path.startsWith('/')||/[\\:]/.test(p.path)||p.path.split('/').some((part:string)=>!part||part==='.'||part==='..'))return null;
  if(typeof p.source_sha256!=='string'||!/^[a-f0-9]{64}$/.test(p.source_sha256)||typeof p.proposed_sha256!=='string'||!/^[a-f0-9]{64}$/.test(p.proposed_sha256)||typeof p.before!=='string'||!p.before||p.before.length>4000||typeof p.after!=='string'||p.after.length>4000||p.before===p.after)return null;
  return {title:'File change proposed',description:'Recorded as an unapplied, untested proposal. Review the replacement and its verification status below.',tone:'neutral',change:{id:p.proposal_id,path:p.path,before:p.before,after:p.after}};
 }catch{return null;}
}
export function planActivity(content:string):SavedActivity|null{
 try{
  const row=JSON.parse(content),p=row?.result;
  if(row?.kind!=='coding.investigation_result'||!['plan','goal'].includes(row.action)||!Number.isInteger(row.round)||row.round<1||row.round>3||!p||typeof row.turn_id!=='string'||!/^[a-f0-9]{32}$/.test(row.turn_id)||typeof p.goal_id!=='string'||!/^[a-f0-9]{32}$/.test(p.goal_id)||!Number.isInteger(p.revision)||p.revision<1||p.revision>3||!Number.isSafeInteger(p.user_message_id)||p.user_message_id<1||p.state!=='proposed'||p.acceptance_state!=='unverified'||p.starts_work!==false)return null;
  if(row.action==='plan'&&(p.goal_id!==row.turn_id||p.revision!==row.round))return null;
  if(row.action==='goal'&&(!Number.isSafeInteger(p.source_message_id)||p.source_message_id<=p.user_message_id||typeof p.source_sha256!=='string'||!/^[a-f0-9]{64}$/.test(p.source_sha256)))return null;
  const valid=(rows:unknown,state:string)=>Array.isArray(rows)&&rows.length>=1&&rows.length<=8&&rows.every((r,i)=>r&&r.id===String(i+1)&&r.state===state&&typeof r.description==='string'&&r.description.trim()&&r.description.length<=500);
  if(!valid(p.steps,'proposed')||!valid(p.acceptance,'unverified')||typeof p.objective!=='string'||!p.objective.trim()||p.objective.length>1000)return null;
  const validNotes=(rows:unknown)=>Array.isArray(rows)&&rows.length<=5&&rows.every(text=>typeof text==='string'&&!!text.trim()&&text.length<=500);
  if(!validNotes(p.assumptions)||!validNotes(p.questions))return null;
  return {title:row.action==='goal'?'Earlier plan recalled':'Plan proposed',description:`${p.steps.length} proposed ${p.steps.length===1?'step':'steps'} · ${p.acceptance.length} acceptance ${p.acceptance.length===1?'check':'checks'}. Implementation has not been authorized by this plan; acceptance is unverified.`,tone:'neutral',goal:p.objective,
   plan:{steps:p.steps.map((r:{description:string})=>r.description),acceptance:p.acceptance.map((r:{description:string})=>r.description),assumptions:[...p.assumptions],questions:[...p.questions]}};
 }catch{return null;}
}
export function protocolActivity(content:string):SavedActivity|null{
 try{
  const item=JSON.parse(content);
  if(!item||item.kind!=='coding.investigation_protocol'||typeof item.turn_id!=='string'||!/^[a-f0-9]{32}$/.test(item.turn_id)||typeof item.round!=='number'||!Number.isInteger(item.round)||item.round<1||item.round>4||item.remaining_calls!==4-item.round)return null;
  if(item.phase==='correction_requested'&&item.reason==='invalid_decision'&&item.round<4)return {title:'Correcting response format',description:'The previous response was rejected without executing its requests. One format correction can use the remaining call budget.',tone:'neutral'};
  if(item.phase==='stopped'&&typeof item.reason==='string'&&['invalid_decision','correction_exhausted','call_limit'].includes(item.reason))return {title:'Response correction stopped',description:'The agent could not produce a valid request within this turn’s limits. Rejected requests were not executed; the requested result is not verified.',tone:'attention'};
  return null;
 }catch{return null;}
}
/** Only recognized, validated records become document progress, never model prose. */
export function documentActivity(content:string):SavedActivity|null {
  try {
    const item=JSON.parse(content);
    if(!item||typeof item!=='object'||Array.isArray(item)||typeof item.job_id!=='string'||!/^[a-f0-9]{32}$/.test(item.job_id))return null;
    if(item.kind==='coding.document_dependency'){
      if(typeof item.turn_id!=='string'||!/^[a-f0-9]{32}$/.test(item.turn_id))return null;
      switch(item.phase){
        case 'waiting':return {title:'Waiting for source document',description:'The next operation will continue when its source is ready. No extra model calls are used while waiting.',tone:'neutral'};
        case 'ready':return {title:'Source document ready',description:'The source finished. The dependent operation can continue.',tone:'neutral'};
        case 'source_terminal':return {title:'Source document did not complete',description:'The dependent operation was not started.',tone:'attention'};
        case 'deadline':return {title:'Source document is still processing',description:'The waiting deadline was reached. No dependent operation was started.',tone:'attention'};
        default:return null;
      }
    }
    const operations:Record<string,string>={inspect:'Inspect document',read:'Read document',create:'Create document',edit:'Edit document',convert:'Convert document',render:'Render document'};
    if(typeof item.operation!=='string'||!Object.hasOwn(operations,item.operation))return null;
    if(item.kind==='coding.document_requested'){
      if(typeof item.request_sha256!=='string'||!/^[a-f0-9]{64}$/.test(item.request_sha256))return null;
      return {title:operations[item.operation],description:'Request recorded. Completion is not yet confirmed.',tone:'neutral'};
    }
    if(item.kind!=='coding.document_status'||!['queued','running','finished','unobserved'].includes(item.execution)||typeof item.has_artifacts!=='boolean')return null;
    const descriptions:Record<string,string>={queued:'Waiting for a document worker.',running:'Processing the document.',completed:'Document output is ready. Visual layout has not been verified.',cancelled:item.execution==='finished'?'Cancelled. No new output will be delivered.':'Cancelled. The worker may still be finishing; late output will be withheld.',failed:'Document processing failed. No completed output is available.',interrupted:'The host stopped before completion could be confirmed. Work was not automatically restarted.'};
    if(typeof item.state!=='string'||!Object.hasOwn(descriptions,item.state))return null;
    if(item.state==='completed'&&(item.execution!=='finished'||!item.has_artifacts)||item.state!=='completed'&&item.has_artifacts)return null;
    return {title:`${operations[item.operation]} · ${item.state}`,description:item.state==='failed'?documentFailure(item.failure):descriptions[item.state],tone:item.state==='completed'?'success':['failed','interrupted'].includes(item.state)?'attention':'neutral'};
  }catch{return null;}
}
export function documentToolActivity(content:string):SavedActivity|null {
  try {
    const value=JSON.parse(content);
    if(value?.kind!=='coding.investigation_result'||value.action!=='document'||!Number.isSafeInteger(value.round)||value.round<1||value.round>4||!value.result||typeof value.result!=='object'||Array.isArray(value.result))return null;
    const result=value.result;
    if(result.error_code==='document_admission_unconfirmed')return {title:'Document admission is unconfirmed',description:'The recorded job could not be confirmed. No replacement job was started.',tone:'attention'};
    if(typeof result.source_job_id==='string'&&/^[a-f0-9]{32}$/.test(result.source_job_id)){
      if(result.error_code==='document_source_pending')return {title:'Source document is still processing',description:'The waiting deadline was reached. No dependent operation was started.',tone:'neutral'};
      if(result.error_code==='document_source_terminal'&&['failed','cancelled','interrupted'].includes(result.source_state))return {title:'Source document did not complete',description:'The dependent operation was not started. Other work is unchanged.',tone:'attention'};
    }
    if(typeof result.error==='string')return {title:'Document operation unavailable',description:'The request was denied, invalid, unavailable or its output is not ready.',tone:'attention'};
    const status=documentActivity(JSON.stringify({...result,kind:'coding.document_status'}));
    if(status)return result.reused_existing_job===true?{...status,title:'Existing document job reused',description:'No new job was started. '+status.description}:status;
    if(typeof result.job_id==='string'&&/^[a-f0-9]{32}$/.test(result.job_id)&&result.untrusted_document_content===true&&['content.md','content.json','document.json'].includes(result.name)&&typeof result.text==='string'&&Array.from(result.text).length<=2000&&Number.isSafeInteger(result.offset)&&result.offset>=0&&Number.isSafeInteger(result.next_offset)&&result.next_offset===result.offset+Array.from(result.text).length&&Number.isSafeInteger(result.total_chars)&&result.next_offset<=result.total_chars&&result.total_chars<=2400000)
      return {title:`Read document reference · ${result.name}`,description:`Characters ${result.offset}–${result.next_offset} of ${result.total_chars}. Extracted reference content, not a visual review.\n\n${result.text}`,tone:'neutral'};
    if(typeof result.job_id!=='string'||!/^[a-f0-9]{32}$/.test(result.job_id)||result.render_verified!==false||!Array.isArray(result.files)||result.files.length>14)return null;
    if(result.files.some((file:any)=>typeof file?.name!=='string'||!/^[a-z0-9][a-z0-9.-]{0,31}$/.test(file.name)||!Number.isSafeInteger(file.size_bytes)||file.size_bytes<0||file.size_bytes>24000000))return null;
    return {title:'Document outputs listed',description:result.files.map((file:any)=>file.name).join(', ')+'. Visual layout has not been verified.',tone:'neutral'};
  }catch{return null;}
}
export function hasRecordedTask(messages: readonly {role:string;content:string}[], task: {task_id:string;project_id:string;session_id:string;state:string;phase:string;control:unknown}): boolean {
  for(let i=messages.length-1;i>=0;i--) {
    if(messages[i].role!=='tool')continue;
    try {
      const item=JSON.parse(messages[i].content);
      if(item?.kind!=='coding.observed'||!item.task||item.task.task_id!==task.task_id||item.task.project_id!==task.project_id||item.task.session_id!==task.session_id)continue;
      return item.task.state===task.state&&item.task.phase===task.phase&&item.task.control===task.control;
    } catch { /* Keep legacy output inspectable without treating it as a task receipt. */ }
  }
  return false;
}
export function taskExplanation(state: unknown, control?: unknown): string {
  if (control === 'cancel') return 'Cancellation was requested. The worker must acknowledge it before work is considered stopped.';
  const explanations: Record<string, string> = {
    queued: 'The request is queued for the configured background worker.',
    running: 'The task is in progress. Review the recorded activity and any actions that need your approval.',
    waiting_review: 'Proposed file changes are ready. Review them before running the protected tests.',
    waiting_approval: 'An action needs your approval before this task can continue.',
    completed: 'The task finished and its snapshot tests passed. Delivery to the source folder is a separate step.',
    cancelled: 'The task was cancelled. Inspect any existing changes before starting another task.',
    failed: 'The task stopped with a failure. Open task details for the recorded cause and test evidence.',
    blocked: 'The task cannot continue with its current configuration. Review the recorded reason in task details.',
    budget_limited: 'The task reached its configured model-call budget. More work needs an approved allowance.',
  };
  return typeof state === 'string' && Object.hasOwn(explanations, state)
    ? explanations[state] : 'A task update was recorded. Its original details remain available below.';
}
/** Display-only summaries of known saved events. No inference or hidden reasoning. */
export function savedActivity(content: string): SavedActivity {
  const document=documentActivity(content)||documentToolActivity(content)||protocolActivity(content)||planActivity(content)||changeActivity(content)||verificationActivity(content);if(document)return document;
  let item: Record<string, unknown>;
  try {
    const value: unknown = JSON.parse(content);
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error();
    item = value as Record<string, unknown>;
  } catch {
    return { title: 'Saved tool output', description: 'Open technical details to inspect the original output.', tone: 'neutral' };
  }
  if (item.kind === 'coding.submitted') return { title: 'Task accepted', description: 'Your request was accepted by the coding service. This receipt does not confirm completion.', tone: 'neutral' };
  if(item.kind==='coding.goal_outcome')return {title:[item.run_id,item.request_id].every(v=>typeof v==='string'&&/^[a-f0-9]{32}$/.test(v))?'Owner outcome recorded':'Outcome record unavailable',description:'Owner acceptance is separate from independent verification. Check Project goals for current evidence.',tone:'neutral',technical_details:false};
  if(['coding.goal_failure_policy','coding.goal_failure_policy_revoked'].includes(String(item.kind)))return {title:'Investigation policy recorded',description:'Check Project goals for current owner permissions. Test execution and project writes remain separate.',tone:'neutral',technical_details:false};
  if(['coding.goal_verification_policy','coding.goal_verification_policy_revoked'].includes(String(item.kind)))return {title:'Correction check policy recorded',description:'Registered private checks require their own owner grant. Source delivery remains separate.',tone:'neutral',technical_details:false};
  if(item.kind==='coding.goal_followup'||item.kind==='coding.goal_followup_reserved')return {title:[item.run_id,item.request_id].every(v=>typeof v==='string'&&/^[a-f0-9]{32}$/.test(v))?'Failure investigation recorded':'Failure record unavailable',description:'Continuation cannot authorize verification or source delivery. Goal acceptance remains unverified.',tone:'neutral',technical_details:false};
  if(typeof item.kind==='string'&&['coding.goal_started','coding.goal_round_reserved','coding.goal_turn_started','coding.goal_control'].includes(item.kind)){
    const valid=typeof item.run_id==='string'&&/^[a-f0-9]{32}$/.test(item.run_id);
    const unavailable={title:'Goal record unavailable',description:'Unvalidated update; acceptance is unverified.',tone:'attention',technical_details:false as const};
    if(!valid)return unavailable;
    if(item.kind==='coding.goal_started'){
      const plan=item.plan as Record<string,unknown>|undefined;
      if(!plan||plan.source_writes!==false||plan.acceptance_state!=='unverified'||plan.maximum_rounds!==3||plan.maximum_model_calls!==12)return unavailable;
      return {title:'Goal investigation approved',description:'3 rounds, 12 calls, 10 minutes maximum. No project writes; acceptance unverified.',tone:'neutral',technical_details:false};
    }
    if(item.kind==='coding.goal_control'){
      const labels:Record<string,string>={pause:'Goal paused',resume:'Goal continuation requested',stop:'Goal stopped'};
      if(typeof item.action!=='string'||!Object.hasOwn(labels,item.action))return unavailable;
      return {title:labels[item.action],description:'Control saved. In-flight requests may finish; earlier work is retained.',tone:'neutral',technical_details:false};
    }
    if(!Number.isInteger(item.round)||Number(item.round)<1||Number(item.round)>3)return unavailable;
    return {title:item.kind==='coding.goal_round_reserved'?'Investigation round reserved':'Goal instruction recorded',description:`Round ${item.round} of 3; implementation unverified.`,tone:'neutral',technical_details:false};
  }
  if(item.kind==='coding.source_delivery_reconciled'){
    const plan=item.plan&&typeof item.plan==='object'&&!Array.isArray(item.plan)?item.plan as Record<string,unknown>:{};
    if([item.proposal_id,item.request_id,item.recovery_id].every(v=>typeof v==='string'&&v.length===32&&/^[a-f0-9]{32}$/.test(v))&&typeof item.review_sha256==='string'&&item.review_sha256.length===64&&/^[a-f0-9]{64}$/.test(item.review_sha256)&&plan.scope==='delivery_observation'&&plan.source_writes===false&&['tested_version','baseline_version'].includes(String(plan.classification)))return {title:plan.classification==='tested_version'?'Source recovery recorded':'Baseline recovery recorded',description:plan.classification==='tested_version'?'An owner-reviewed observation confirmed matching tested source. Original attempt history is retained; recovery did not write or retry project files.':'An owner-reviewed observation confirmed matching baseline source. This is not completed delivery; no source write or restore was performed.',tone:'neutral',technical_details:false};
    return {title:'Recovery record unavailable',description:'This saved observation could not be validated. No source outcome is confirmed by this record.',tone:'attention',technical_details:false};
  }
  if(item.kind==='coding.source_delivery_approved'&&[item.proposal_id,item.run_id,item.task_id,item.request_id].every(value=>typeof value==='string'&&/^[a-f0-9]{32}$/.test(value))&&typeof item.review_sha256==='string'&&/^[a-f0-9]{64}$/.test(item.review_sha256))return {title:'Project-file delivery approved',description:'A separate source-write task was queued. This approval is not a completed delivery; check its receipt.',tone:'neutral',technical_details:false};
  if(item.kind==='coding.change_approved'&&[item.proposal_id,item.run_id,item.assignment_id,item.request_id].every(value=>typeof value==='string'&&/^[a-f0-9]{32}$/.test(value))&&typeof item.review_sha256==='string'&&/^[a-f0-9]{64}$/.test(item.review_sha256))return {title:'Snapshot verification approved',description:'A reviewed workflow was queued in the registered snapshot. Project source delivery remains a separate review.',tone:'neutral',technical_details:false};
  if(item.kind==='coding.source_delivery_approved'||item.kind==='coding.change_approved')return {title:'Approval record unavailable',description:'This saved approval could not be validated. No completion is confirmed by this record.',tone:'attention',technical_details:false};
  if (item.kind === 'coding.revision_requested') return { title: 'Changes requested', description: 'Feedback was queued within the task’s original correction allowance. A new proposal still needs review and tests.', tone: 'neutral' };
  if (item.kind === 'coding.withdrawn') return { title: 'Unsent request withdrawn', description: 'This request was withdrawn before task admission. Delayed retries cannot start it.', tone: 'neutral' };
  if (item.kind === 'coding.request') return { title: 'Jarvis requested coding work', description: 'A delegated instruction was saved in this chat.', tone: 'neutral', ...(typeof item.goal === 'string' && item.goal.length <= 8000 ? { goal: item.goal } : {}) };
  if (item.kind === 'coding.observed') {
    const task = item.task && typeof item.task === 'object' && !Array.isArray(item.task) ? item.task as Record<string, unknown> : {};
    const titles: Record<string, string> = { queued: 'Task queued', running: 'Work in progress', waiting_review: 'Changes ready to review', waiting_approval: 'Approval needed', completed: 'Snapshot tests passed', failed: 'Task failed', cancelled: 'Task cancelled', blocked: 'Task needs attention', budget_limited: 'Model-call budget reached' };
    const state = typeof task.state === 'string' ? task.state : '';
    return { title: task.control === 'cancel' ? 'Cancellation requested' : Object.hasOwn(titles, state) ? titles[state] : 'Task update saved', description: taskExplanation(state, task.control), tone: state === 'completed' ? 'success' : ['failed', 'blocked', 'budget_limited'].includes(state) ? 'attention' : 'neutral' };
  }
  return { title: 'Saved tool activity', description: 'This activity has no supported summary. Its original record is available in technical details.', tone: 'neutral' };
}

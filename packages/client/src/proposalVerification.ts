import {identifier} from './index.ts';
import type {TaskTransport} from './tasks.ts';
import {checkedDiagnostics,type TestDiagnostics} from './testDiagnostics.ts';
import {checkedResolution,type DeliveryResolution} from './deliveryResolution.ts';
const id=/^[a-f0-9]{32}$/,hash=/^[a-f0-9]{64}$/;
function obj(value:unknown):Record<string,unknown>{if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('Invalid verification response.');return value as Record<string,unknown>;}
function count(v:unknown,min:number,max:number):v is number{return typeof v==='number'&&Number.isSafeInteger(v)&&v>=min&&v<=max;}
function sha(v:unknown):v is string{return typeof v==='string'&&v.length===64&&hash.test(v);}
function ref(v:unknown):v is string{return typeof v==='string'&&v.length===32&&id.test(v);}
export type VerificationReceipt={chat:string;proposal_id:string;request_id:string;run_id:string;assignment_id:string;
 state:string;run_state:string;position:number;maximum_steps:4;integrity_confirmed:boolean;control:'pause'|'cancel'|null;
 checks:{phase:'before'|'after';passed:boolean;exit_code:number|null;cleanup_confirmed:boolean;diagnostics?:TestDiagnostics}[];
 approval:{id:string;action:'read'|'write'|'execute'}|null;source_delivery:'not_requested'|'pending'|'delivered'|'cancelled'|'reconciliation_required'|'not_applied';source_current?:boolean|null;source_recovery?:DeliveryResolution;scope:'registered_snapshot'};
export type VerificationReview={available:boolean;reason:string;sha256?:string;plan?:{chat:string;project:string;proposal_id:string;path:string;permission_mode:'ask'|'full';protected_test_count:number;maximum_steps:4;deadline_seconds:number;snapshot_kind:'registered'|'private_revision'};receipt:VerificationReceipt|null};
export type VerificationIntent={version:1;chat:string;proposal:string;request_id:string;review_sha256:string};
export function verificationPath(chat:string,proposal:string){if(!ref(proposal))throw new Error('Invalid change proposal.');return `/v1/conversations/${identifier(chat)}/changes/${proposal}`;}
export function checkedIntent(value:unknown,chat:string,proposal:string):VerificationIntent{
 const p=obj(value);if(Object.keys(p).sort().join(',')!=='chat,proposal,request_id,review_sha256,version'||p.version!==1||p.chat!==chat||p.proposal!==proposal||!ref(p.request_id)||!sha(p.review_sha256))throw new Error('Saved approval needs recovery.');
 return {version:1,chat,proposal,request_id:p.request_id,review_sha256:p.review_sha256};
}
export function checkedVerification(value:unknown,chat:string,proposal:string,previous?:VerificationReceipt):VerificationReceipt{
 const p=obj(value);
 const recovery=p.source_recovery===undefined?undefined:checkedResolution(p.source_recovery);
 if(p.source_delivery==='not_applied'&&recovery?.classification!=='baseline_version'||recovery&&(p.source_delivery!==(recovery.classification==='tested_version'?'delivered':'not_applied')))throw new Error('Recovery outcome changed.');
 if(p.control!==null&&p.control!=='pause'&&p.control!=='cancel')throw new Error('Invalid verification control state.');
 if(p.chat!==chat||p.proposal_id!==proposal||!ref(p.request_id)||!ref(p.run_id)||!ref(p.assignment_id)||typeof p.state!=='string'||typeof p.run_state!=='string'||!['queued','running','waiting_approval','paused','completed','failed','cancelled','budget_limited','blocked','cancellation_requested'].includes(String(p.state))||!['planned','running','waiting_approval','blocked','ready_for_review','failed','cancelled','cancellation_requested'].includes(String(p.run_state))||!count(p.position,0,4)||p.maximum_steps!==4||typeof p.integrity_confirmed!=='boolean'||p.scope!=='registered_snapshot'||!['not_requested','pending','delivered','cancelled','reconciliation_required','not_applied'].includes(String(p.source_delivery))||p.source_current!==undefined&&p.source_current!==null&&typeof p.source_current!=='boolean'||p.source_delivery==='delivered'&&typeof p.source_current!=='boolean'||p.source_delivery!=='not_requested'&&p.state!=='completed'||p.source_delivery!=='delivered'&&p.source_current!==undefined&&p.source_current!==null||!Array.isArray(p.checks)||p.checks.length>2)throw new Error('Verification identity or state changed.');
 const checks=p.checks.map((raw,index)=>{const c=obj(raw);if(c.phase!==(index===0?'before':'after')||typeof c.passed!=='boolean'||typeof c.cleanup_confirmed!=='boolean'||c.exit_code!==null&&!count(c.exit_code,-4294967295,4294967295)||c.passed&&(c.exit_code!==0||c.cleanup_confirmed!==true))throw new Error('Invalid test evidence.');const diagnostics=c.diagnostics===undefined?undefined:checkedDiagnostics(c.diagnostics);return {phase:c.phase as 'before'|'after',passed:c.passed,exit_code:c.exit_code as number|null,cleanup_confirmed:c.cleanup_confirmed,...(diagnostics===undefined?{}:{diagnostics})};});
 if(p.state==='completed'&&(p.run_state!=='ready_for_review'||p.position!==4||checks.length!==2||p.integrity_confirmed&&!checks[1].passed))throw new Error('Incomplete verification cannot be called complete.');
 let approval:VerificationReceipt['approval']=null;
 if(p.approval!==null){const a=obj(p.approval);if(!ref(a.id)||typeof a.action!=='string'||!['read','write','execute'].includes(String(a.action))||p.run_state!=='waiting_approval')throw new Error('Invalid step approval.');approval={id:a.id,action:a.action as 'read'|'write'|'execute'};}
 if(previous&&(p.request_id!==previous.request_id||p.run_id!==previous.run_id||p.assignment_id!==previous.assignment_id))throw new Error('Verification target changed.');
 return {chat,proposal_id:proposal,request_id:p.request_id,run_id:p.run_id,assignment_id:p.assignment_id,state:String(p.state),run_state:String(p.run_state),position:p.position,maximum_steps:4,integrity_confirmed:p.integrity_confirmed,control:p.control,checks,approval,source_delivery:p.source_delivery as VerificationReceipt['source_delivery'],...(p.source_current===undefined?{}:{source_current:p.source_current as boolean|null}),...(recovery?{source_recovery:recovery}:{}),scope:'registered_snapshot'};
}
export function checkedReview(value:unknown,project:string,chat:string,proposal:string):VerificationReview{
 const p=obj(value);if(typeof p.available!=='boolean'||typeof p.reason!=='string')throw new Error('Invalid verification review.');
 const receipt=p.receipt===null?null:checkedVerification(p.receipt,chat,proposal);
 if(!p.available){if(!['already_queued','execution_unavailable','project_read_only','workspace_selection_required'].includes(String(p.reason))||(p.reason==='already_queued')!==(receipt!==null))throw new Error('Invalid verification availability.');return {available:false,reason:String(p.reason),receipt};}
 const plan=obj(p.plan);
 const kind=plan.snapshot_kind===undefined?'registered':plan.snapshot_kind;
 if(kind!=='registered'&&kind!=='private_revision'||kind==='private_revision'&&(!ref(plan.prior_run_id)||!sha(plan.registered_workspace_sha256)))throw new Error('Revision snapshot review changed.');
 if(p.reason!=='review_required'||receipt!==null||!sha(p.sha256)||plan.chat!==chat||plan.project!==project||plan.proposal_id!==proposal||typeof plan.path!=='string'||!plan.path||plan.path.length>512||typeof plan.permission_mode!=='string'||!['ask','full'].includes(plan.permission_mode)||!count(plan.protected_test_count,1,100)||plan.maximum_steps!==4||!count(plan.deadline_seconds,60,3600)||plan.execution_scope!=='registered_snapshot'||plan.source_delivery!=='separate_review_required'||plan.native_access!=='current_windows_account')throw new Error('Review scope changed.');
 return {available:true,reason:'review_required',sha256:p.sha256,plan:{chat,project,proposal_id:proposal,path:plan.path,permission_mode:plan.permission_mode as 'ask'|'full',protected_test_count:plan.protected_test_count,maximum_steps:4,deadline_seconds:plan.deadline_seconds,snapshot_kind:kind},receipt:null};
}
export class ProposalVerificationClient{
 transport:TaskTransport;
 constructor(transport:TaskTransport){this.transport=transport;}
 async review(project:string,chat:string,proposal:string){return checkedReview(await this.transport.get(verificationPath(chat,proposal)),project,chat,proposal);}
 async confirm(intent:VerificationIntent){const p=checkedIntent(intent,intent.chat,intent.proposal);const result=checkedVerification(await this.transport.post(verificationPath(p.chat,p.proposal)+'/confirm',{request_id:p.request_id,expected_sha256:p.review_sha256,allow_native_execution:true}),p.chat,p.proposal);if(result.request_id!==p.request_id)throw new Error('Approval receipt changed.');return result;}
 async request(intent:VerificationIntent){const p=checkedIntent(intent,intent.chat,intent.proposal);return this.intentResult(await this.transport.get(verificationPath(p.chat,p.proposal)+'/requests/'+p.request_id),p);}
 async withdraw(intent:VerificationIntent){const p=checkedIntent(intent,intent.chat,intent.proposal);return this.intentResult(await this.transport.post(verificationPath(p.chat,p.proposal)+'/withdraw',{request_id:p.request_id}),p);}
 private intentResult(value:unknown,p:VerificationIntent){const row=obj(value);if(typeof row.withdrawn!=='boolean')throw new Error('Invalid approval recovery.');const receipt=row.receipt===null?null:checkedVerification(row.receipt,p.chat,p.proposal);if(row.withdrawn&&receipt)throw new Error('Contradictory approval recovery.');return {withdrawn:row.withdrawn,receipt};}
 async control(receipt:VerificationReceipt,action:'pause'|'resume'|'cancel'){const p=checkedVerification(receipt,receipt.chat,receipt.proposal_id);if(!['pause','resume','cancel'].includes(action))throw new Error('Invalid verification control.');return checkedVerification(await this.transport.post(verificationPath(p.chat,p.proposal_id)+'/control',{action}),p.chat,p.proposal_id,p);}
 async approve(receipt:VerificationReceipt){const p=checkedVerification(receipt,receipt.chat,receipt.proposal_id);if(!p.approval)throw new Error('No current step approval.');return checkedVerification(await this.transport.post(verificationPath(p.chat,p.proposal_id)+'/approve-step',{approval_id:p.approval.id}),p.chat,p.proposal_id,p);}
}

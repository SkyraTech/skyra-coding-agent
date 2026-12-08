import {identifier} from './index.ts';
import type {TaskTransport} from './tasks.ts';
import {checkedResolution,type DeliveryResolution} from './deliveryResolution.ts';
const ref=(v:unknown):v is string=>typeof v==='string'&&v.length===32&&/^[a-f0-9]{32}$/.test(v);
const sha=(v:unknown):v is string=>typeof v==='string'&&v.length===64&&/^[a-f0-9]{64}$/.test(v);
function obj(v:unknown):Record<string,unknown>{if(!v||typeof v!=='object'||Array.isArray(v))throw new Error('Invalid source-delivery response.');return v as Record<string,unknown>;}
function path(v:unknown):v is string{return typeof v==='string'&&!!v&&v.length<=512&&!/[\\:\u0000-\u001f\u007f]/.test(v)&&!v.split('/').some(p=>!p||p==='.'||p==='..');}
export type DeliveryReceipt={chat:string;proposal_id:string;request_id:string;run_id:string;task_id:string;state:string;outcome:'pending'|'delivered'|'cancelled'|'reconciliation_required'|'not_applied';written:string[];source_current:boolean|null;approval_id:string|null;recovery?:DeliveryResolution;scope:'project_source'};
export type DeliveryReview={available:boolean;reason:'review_required'|'already_requested';sha256?:string;plan?:{chat:string;project:string;proposal_id:string;run_id:string;path:string;before:string;after:string;grants_source_write:boolean;permission_mode:'ask'|'full'};receipt:DeliveryReceipt|null};
export type DeliveryIntent={version:1;chat:string;proposal:string;request_id:string;review_sha256:string};
export function deliveryPath(chat:string,proposal:string){if(!ref(proposal))throw new Error('Invalid proposal.');return `/v1/conversations/${identifier(chat)}/changes/${proposal}/delivery`;}
export function checkedDeliveryIntent(v:unknown,chat:string,proposal:string):DeliveryIntent{const p=obj(v);if(Object.keys(p).sort().join(',')!=='chat,proposal,request_id,review_sha256,version'||p.version!==1||p.chat!==chat||p.proposal!==proposal||!ref(p.request_id)||!sha(p.review_sha256))throw new Error('Saved source-delivery intent needs recovery.');return {version:1,chat,proposal,request_id:p.request_id,review_sha256:p.review_sha256};}
export function checkedDelivery(v:unknown,chat:string,proposal:string,previous?:DeliveryReceipt):DeliveryReceipt{
 const p=obj(v),recovery=p.recovery===undefined?undefined:checkedResolution(p.recovery);
 if(p.chat!==chat||p.proposal_id!==proposal||!ref(p.request_id)||!ref(p.run_id)||!ref(p.task_id)||!['queued','waiting_approval','running','succeeded','failed','cancelled','interrupted','cancellation_requested','cancellation_unconfirmed'].includes(String(p.state))||!['pending','delivered','cancelled','reconciliation_required','not_applied'].includes(String(p.outcome))||p.scope!=='project_source'||!Array.isArray(p.written)||p.written.length>1||!p.written.every(path)||p.source_current!==null&&typeof p.source_current!=='boolean'||p.approval_id!==null&&!ref(p.approval_id)||recovery&&!['failed','interrupted','cancellation_unconfirmed'].includes(String(p.state)))throw new Error('Source-delivery identity or state changed.');
 const outcome=recovery?(recovery.classification==='tested_version'?'delivered':'not_applied'):p.state==='succeeded'?'delivered':p.state==='cancelled'?'cancelled':['failed','interrupted','cancellation_unconfirmed'].includes(String(p.state))?'reconciliation_required':'pending';
 if(p.outcome!==outcome||outcome==='delivered'&&(p.written.length!==1||typeof p.source_current!=='boolean')||outcome!=='delivered'&&(p.written.length!==0||p.source_current!==null)||p.approval_id!==null&&p.state!=='waiting_approval')throw new Error('Unconfirmed source-delivery result.');
 if(previous&&(p.task_id!==previous.task_id||p.run_id!==previous.run_id||p.request_id!==previous.request_id))throw new Error('Source-delivery target changed.');
 return {chat,proposal_id:proposal,request_id:p.request_id,run_id:p.run_id,task_id:p.task_id,state:String(p.state),outcome,written:p.written as string[],source_current:p.source_current as boolean|null,approval_id:p.approval_id as string|null,...(recovery?{recovery}:{}),scope:'project_source'};
}
export function checkedDeliveryReview(v:unknown,project:string,chat:string,proposal:string):DeliveryReview{
 const p=obj(v);
 if(p.available===false&&p.reason==='already_requested')return {available:false,reason:'already_requested',receipt:checkedDelivery(p.receipt,chat,proposal)};
 const plan=obj(p.plan);
 if(p.available!==true||p.reason!=='review_required'||p.receipt!==null||!sha(p.sha256)||plan.chat!==chat||plan.project!==project||plan.proposal_id!==proposal||!ref(plan.run_id)||!path(plan.path)||typeof plan.before!=='string'||!plan.before||plan.before.length>4000||typeof plan.after!=='string'||plan.after.length>4000||plan.before===plan.after||typeof plan.grants_source_write!=='boolean'||!['ask','full'].includes(String(plan.permission_mode))||plan.scope!=='project_source')throw new Error('Source-delivery review changed.');
 return {available:true,reason:'review_required',sha256:p.sha256,receipt:null,plan:{chat,project,proposal_id:proposal,run_id:plan.run_id,path:plan.path,before:plan.before,after:plan.after,grants_source_write:plan.grants_source_write,permission_mode:plan.permission_mode as 'ask'|'full'}};
}
export class ProposalDeliveryClient{
 transport:TaskTransport;
 constructor(transport:TaskTransport){this.transport=transport;}
 async review(project:string,chat:string,proposal:string){return checkedDeliveryReview(await this.transport.get(deliveryPath(chat,proposal)),project,chat,proposal);}
 async confirm(intent:DeliveryIntent){const p=checkedDeliveryIntent(intent,intent.chat,intent.proposal);const result=checkedDelivery(await this.transport.post(deliveryPath(p.chat,p.proposal)+'/confirm',{request_id:p.request_id,expected_sha256:p.review_sha256,allow_source_write:true}),p.chat,p.proposal);if(result.request_id!==p.request_id)throw new Error('Delivery receipt changed.');return result;}
 async intent(intent:DeliveryIntent,withdraw=false){const p=checkedDeliveryIntent(intent,intent.chat,intent.proposal);const raw=obj(withdraw?await this.transport.post(deliveryPath(p.chat,p.proposal)+'/withdraw',{request_id:p.request_id}):await this.transport.get(deliveryPath(p.chat,p.proposal)+'/requests/'+p.request_id));if(typeof raw.withdrawn!=='boolean')throw new Error('Invalid delivery recovery.');const receipt=raw.receipt===null?null:checkedDelivery(raw.receipt,p.chat,p.proposal);if(receipt&&receipt.request_id!==p.request_id||receipt&&raw.withdrawn)throw new Error('Delivery recovery identity changed.');return {withdrawn:raw.withdrawn,receipt};}
 async control(receipt:DeliveryReceipt,approve=false){const p=checkedDelivery(receipt,receipt.chat,receipt.proposal_id);if(approve&&!p.approval_id)throw new Error('No pending source-write approval.');return checkedDelivery(await this.transport.post(deliveryPath(p.chat,p.proposal_id)+(approve?'/approve':'/cancel'),approve?{approval_id:p.approval_id}:{}),p.chat,p.proposal_id,p);}
}

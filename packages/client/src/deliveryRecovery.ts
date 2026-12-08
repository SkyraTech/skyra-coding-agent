import {deliveryPath,checkedDelivery,type DeliveryIntent,type DeliveryReceipt} from './proposalDelivery.ts';
import type {TaskTransport} from './tasks.ts';
const ref=(v:unknown):v is string=>typeof v==='string'&&v.length===32&&/^[a-f0-9]{32}$/.test(v);
const sha=(v:unknown):v is string=>typeof v==='string'&&v.length===64&&/^[a-f0-9]{64}$/.test(v);
function obj(v:unknown):Record<string,unknown>{if(!v||typeof v!=='object'||Array.isArray(v))throw new Error('Invalid recovery response.');return v as Record<string,unknown>;}
export type RecoveryReview={available:boolean;reason:string;sha256?:string;plan?:{task_id:string;run_id:string;path:string;classification:'tested_version'|'baseline_version';attempt_state:string;backup_available:boolean;journal_available:boolean};receipt:DeliveryReceipt|null};
export type RecoveryIntent=DeliveryIntent;
export function checkedRecoveryIntent(value:unknown,chat:string,proposal:string):RecoveryIntent{
 const p=obj(value);if(Object.keys(p).sort().join(',')!=='chat,proposal,request_id,review_sha256,version'||p.version!==1||p.chat!==chat||p.proposal!==proposal||!ref(p.request_id)||!sha(p.review_sha256))throw new Error('Recovery intent needs reconciliation.');
 return {version:1,chat,proposal,request_id:p.request_id,review_sha256:p.review_sha256};
}
export function checkedRecoveryReview(value:unknown,project:string,chat:string,proposal:string):RecoveryReview{
 const p=obj(value);
 if(p.available===false){
  if(!['already_recorded','attempt_not_settled','source_diverged','evidence_unavailable'].includes(String(p.reason)))throw new Error('Invalid recovery availability.');
  const receipt=p.receipt===null?null:checkedDelivery(p.receipt,chat,proposal);
  if((p.reason==='already_recorded')!==!!receipt||receipt&&!receipt.recovery)throw new Error('Recovery receipt unavailable.');
  return {available:false,reason:String(p.reason),receipt};
 }
 const plan=obj(p.plan);
 if(p.available!==true||p.reason!=='review_required'||!sha(p.sha256)||p.receipt!==null||plan.chat!==chat||plan.project!==project||plan.proposal_id!==proposal||!ref(plan.task_id)||!ref(plan.run_id)||typeof plan.path!=='string'||!plan.path||plan.path.length>512||/[\\:\u0000-\u001f\u007f]/.test(plan.path)||plan.path.split('/').some(x=>!x||x==='.'||x==='..')||!['failed','interrupted','cancellation_unconfirmed'].includes(String(plan.attempt_state))||plan.classification!=='tested_version'&&plan.classification!=='baseline_version'||!sha(plan.source_sha256)||plan.journal_sha256!==null&&!sha(plan.journal_sha256)||plan.backup_sha256!==null&&!sha(plan.backup_sha256)||plan.scope!=='delivery_observation'||plan.source_writes!==false)throw new Error('Recovery observation scope changed.');
 if(plan.classification==='tested_version'&&(plan.journal_sha256===null||plan.backup_sha256===null))throw new Error('Tested source requires a journal and backup.');
 return {available:true,reason:'review_required',sha256:p.sha256,receipt:null,plan:{task_id:plan.task_id,run_id:plan.run_id,path:plan.path,classification:plan.classification,attempt_state:String(plan.attempt_state),backup_available:plan.backup_sha256!==null,journal_available:plan.journal_sha256!==null}};
}
export class DeliveryRecoveryClient{
 transport:TaskTransport;
 constructor(transport:TaskTransport){this.transport=transport;}
 async review(project:string,chat:string,proposal:string){return checkedRecoveryReview(await this.transport.get(deliveryPath(chat,proposal)+'/recovery'),project,chat,proposal);}
 async confirm(intent:RecoveryIntent,previous:DeliveryReceipt){const p=checkedRecoveryIntent(intent,intent.chat,intent.proposal);const result=checkedDelivery(await this.transport.post(deliveryPath(p.chat,p.proposal)+'/recovery/confirm',{request_id:p.request_id,expected_sha256:p.review_sha256,acknowledge_observation:true}),p.chat,p.proposal,previous);if(!result.recovery||result.recovery.request_id!==p.request_id)throw new Error('Recovery was not recorded.');return result;}
 async intent(intent:RecoveryIntent,previous:DeliveryReceipt,withdraw=false){const p=checkedRecoveryIntent(intent,intent.chat,intent.proposal);const value=obj(withdraw?await this.transport.post(deliveryPath(p.chat,p.proposal)+'/recovery/withdraw',{request_id:p.request_id}):await this.transport.get(deliveryPath(p.chat,p.proposal)+'/recovery/requests/'+p.request_id));if(typeof value.withdrawn!=='boolean')throw new Error('Invalid recovery lookup.');const receipt=value.receipt===null?null:checkedDelivery(value.receipt,p.chat,p.proposal,previous);if(receipt&&(!receipt.recovery||receipt.recovery.request_id!==p.request_id||value.withdrawn))throw new Error('Contradictory recovery lookup.');return {withdrawn:value.withdrawn,receipt};}
}

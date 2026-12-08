import {identifier} from './index.ts';
import type {TaskTransport} from './tasks.ts';
const ref=(v:unknown):v is string=>typeof v==='string'&&/^[a-f0-9]{32}$/.test(v);
const sha=(v:unknown):v is string=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);
function obj(v:unknown):Record<string,unknown>{if(!v||typeof v!=='object'||Array.isArray(v))throw new Error('Invalid goal response.');return v as Record<string,unknown>;}
const states=['ready_to_continue','running','paused','blocked','stopped','budget_limited','findings_ready','waiting_change_review','waiting_plan_review','owner_accepted'];
export type GoalVerification={proposal_id:string;state:'unavailable'|'not_requested'|'pending'|'passed'|'failed'|'unconfirmed';source_delivery:string|null;source_current:boolean|null};
export type GoalPolicy={request_id:string;state:'enabled'|'revoked'|'expired';revocation_request_id:string|null;scope:'automatic_failure_investigation';additional_model_calls:0;source_writes:false;native_execution:false};
export type GoalVerificationPolicy={request_id:string;state:'enabled'|'revoked'|'expired';revocation_request_id:string|null;scope:'automatic_correction_verification';additional_model_calls:0;source_writes:false;native_execution:true;maximum_proposals:number;maximum_steps_per_proposal:4};
export type GoalRun={project:string;chat:string;run_id:string;goal_id:string;request_id:string;objective:string;model:string;state:string;reason:string;rounds_reserved:number;model_calls_reserved:number;deadline:number;turn_id:string|null;proposal_ids:string[];verification:GoalVerification[];source_writes:false;acceptance_state:'unverified'|'owner_accepted';correction_round?:boolean;failure_policy?:GoalPolicy;verification_policy?:GoalVerificationPolicy;outcome?:{request_id:string;scope:'owner_acceptance';criteria_count:number;evidence_current:boolean};scope:'goal_investigation'};
function proofs(value:unknown,proposals:string[]):GoalVerification[]{
 if(value===undefined)return [];
 if(!Array.isArray(value)||value.length!==proposals.length)throw new Error('Goal verification evidence changed.');
 const result=value.map(raw=>{const p=obj(raw);
  if(!ref(p.proposal_id)||!proposals.includes(p.proposal_id)||!['unavailable','not_requested','pending','passed','failed','unconfirmed'].includes(String(p.state))||p.source_delivery!==null&&!['not_requested','pending','delivered','cancelled','reconciliation_required','not_applied'].includes(String(p.source_delivery))||p.source_current!==null&&typeof p.source_current!=='boolean'||['unavailable','not_requested'].includes(String(p.state))&&(p.source_delivery!==null||p.source_current!==null)||!['unavailable','not_requested'].includes(String(p.state))&&p.source_delivery===null||p.source_delivery==='delivered'&&typeof p.source_current!=='boolean'||p.source_delivery!=='delivered'&&p.source_current!==null)throw new Error('Unconfirmed goal verification.');
  return {proposal_id:p.proposal_id,state:p.state as GoalVerification['state'],source_delivery:p.source_delivery as string|null,source_current:p.source_current as boolean|null};
 });
 if(new Set(result.map(p=>p.proposal_id)).size!==result.length)throw new Error('Duplicate verification evidence.');
 return result;
}
export type GoalPlan={goal_id:string;objective:string};
export type GoalIntent={version:1;project:string;chat:string;request_id:string}&({kind:'start';goal:string;provider:string;sha256:string}|{kind:'control';run:string;action:'pause'|'resume'|'stop'}|{kind:'followup';run:string;sha256:string}|{kind:'failure-policy';run:string;sha256:string}|{kind:'policy-revoke';run:string}|{kind:'verification-policy';run:string;sha256:string}|{kind:'verification-revoke';run:string}|{kind:'outcome';run:string;sha256:string;criterion_ids:string[]});
export function goalPath(chat:string){return `/v1/conversations/${identifier(chat)}`;}
export function checkedGoalIntent(value:unknown,project:string,chat:string):GoalIntent{
 const p=obj(value),common=['version','project','chat','request_id'],keys=p.kind==='start'?[...common,'kind','goal','provider','sha256']:p.kind==='outcome'?[...common,'kind','run','sha256','criterion_ids']:['policy-revoke','verification-revoke'].includes(String(p.kind))?[...common,'kind','run']:['followup','failure-policy','verification-policy'].includes(String(p.kind))?[...common,'kind','run','sha256']:[...common,'kind','run','action'];
 if(Object.keys(p).sort().join(',')!==keys.sort().join(',')||p.version!==1||p.project!==project||p.chat!==chat||!ref(p.request_id))throw new Error('Saved goal request needs recovery.');
 identifier(project);identifier(chat);
 if(p.kind==='start'&&ref(p.goal)&&typeof p.provider==='string'&&/^catalogue_[a-zA-Z0-9_-]{1,100}$/.test(p.provider)&&sha(p.sha256))return p as GoalIntent;
 if(p.kind==='control'&&ref(p.run)&&['pause','resume','stop'].includes(String(p.action)))return p as GoalIntent;
 if(['followup','failure-policy','verification-policy'].includes(String(p.kind))&&ref(p.run)&&sha(p.sha256))return p as GoalIntent;
 if(['policy-revoke','verification-revoke'].includes(String(p.kind))&&ref(p.run))return p as GoalIntent;
 if(p.kind==='outcome'&&ref(p.run)&&sha(p.sha256)&&Array.isArray(p.criterion_ids)&&p.criterion_ids.length>=1&&p.criterion_ids.length<=8&&p.criterion_ids.every((id,i)=>id===String(i+1)))return p as GoalIntent;
 throw new Error('Invalid goal request.');
}
export function checkedGoal(value:unknown,project:string,chat:string,previous?:GoalRun):GoalRun{
 const p=obj(value),count=(v:unknown,max:number)=>Number.isInteger(v)&&Number(v)>=0&&Number(v)<=max;
 if(p.project!==project||p.chat!==chat||![p.run_id,p.goal_id,p.request_id].every(ref)||typeof p.objective!=='string'||!p.objective.trim()||[...p.objective].length>1000||typeof p.model!=='string'||!p.model||p.model.length>256||!states.includes(String(p.state))||typeof p.reason!=='string'||!/^[a-z_]{1,64}$/.test(p.reason)||p.maximum_rounds!==3||p.maximum_model_calls!==12||!count(p.rounds_reserved,3)||!count(p.model_calls_reserved,12)||Number(p.model_calls_reserved)>Number(p.rounds_reserved)*4||typeof p.deadline!=='number'||!Number.isFinite(p.deadline)||p.deadline<=0||p.turn_id!==null&&!ref(p.turn_id)||!Array.isArray(p.proposal_ids)||p.proposal_ids.length>3||!p.proposal_ids.every(ref)||p.source_writes!==false||!['unverified','owner_accepted'].includes(String(p.acceptance_state))||p.scope!=='goal_investigation')throw new Error('Goal scope or budget changed.');
 let outcome:GoalRun['outcome'];
 if(p.state==='owner_accepted'){
  const o=obj(p.outcome);
  if(p.acceptance_state!=='owner_accepted'||p.reason!=='owner_reviewed'||!ref(o.request_id)||o.scope!=='owner_acceptance'||!count(o.criteria_count,8)||Number(o.criteria_count)<1||typeof o.evidence_current!=='boolean')throw new Error('Owner outcome unconfirmed.');
  outcome={request_id:o.request_id,scope:'owner_acceptance',criteria_count:Number(o.criteria_count),evidence_current:o.evidence_current};
 }else if(p.acceptance_state!=='unverified'||p.outcome!==undefined)throw new Error('Unexpected goal acceptance.');
 if(previous&&(p.run_id!==previous.run_id||p.goal_id!==previous.goal_id||p.request_id!==previous.request_id||p.deadline!==previous.deadline))throw new Error('Goal target changed.');
 if(previous?.outcome&&(outcome?.request_id!==previous.outcome.request_id||outcome.criteria_count!==previous.outcome.criteria_count))throw new Error('Owner outcome changed.');
 let policy:GoalPolicy|undefined;
 if(p.failure_policy!==undefined){const v=obj(p.failure_policy);if(!ref(v.request_id)||!['enabled','revoked','expired'].includes(String(v.state))||v.scope!=='automatic_failure_investigation'||v.additional_model_calls!==0||v.source_writes!==false||v.native_execution!==false||v.state==='revoked'&&!ref(v.revocation_request_id)||v.state!=='revoked'&&v.revocation_request_id!==null)throw new Error('Failure policy changed.');policy={request_id:v.request_id,state:v.state as GoalPolicy['state'],revocation_request_id:v.revocation_request_id as string|null,scope:'automatic_failure_investigation',additional_model_calls:0,source_writes:false,native_execution:false};}
 if(previous?.failure_policy&&(policy?.request_id!==previous.failure_policy.request_id||previous.failure_policy.state==='revoked'&&(policy.state!=='revoked'||policy.revocation_request_id!==previous.failure_policy.revocation_request_id)||previous.failure_policy.state==='expired'&&policy.state==='enabled'))throw new Error('Failure policy history changed.');
 if(p.correction_round!==undefined&&typeof p.correction_round!=='boolean')throw new Error('Correction round changed.');
 let native:GoalVerificationPolicy|undefined;
 if(p.verification_policy!==undefined){const v=obj(p.verification_policy);if(!ref(v.request_id)||!['enabled','revoked','expired'].includes(String(v.state))||v.scope!=='automatic_correction_verification'||v.additional_model_calls!==0||v.source_writes!==false||v.native_execution!==true||v.maximum_steps_per_proposal!==4||!Number.isInteger(v.maximum_proposals)||Number(v.maximum_proposals)<1||Number(v.maximum_proposals)>2||v.state==='revoked'&&!ref(v.revocation_request_id)||v.state!=='revoked'&&v.revocation_request_id!==null)throw new Error('Native policy changed.');native={request_id:v.request_id,state:v.state as GoalVerificationPolicy['state'],revocation_request_id:v.revocation_request_id as string|null,scope:'automatic_correction_verification',additional_model_calls:0,source_writes:false,native_execution:true,maximum_proposals:Number(v.maximum_proposals),maximum_steps_per_proposal:4};}
 if(previous?.verification_policy&&(native?.request_id!==previous.verification_policy.request_id||native.maximum_proposals!==previous.verification_policy.maximum_proposals||previous.verification_policy.state==='revoked'&&(native.state!=='revoked'||native.revocation_request_id!==previous.verification_policy.revocation_request_id)||previous.verification_policy.state==='expired'&&native.state==='enabled'))throw new Error('Native policy history changed.');
 return {project,chat,run_id:p.run_id as string,goal_id:p.goal_id as string,request_id:p.request_id as string,objective:p.objective,model:p.model,state:String(p.state),reason:p.reason,rounds_reserved:Number(p.rounds_reserved),model_calls_reserved:Number(p.model_calls_reserved),deadline:p.deadline,turn_id:p.turn_id as string|null,proposal_ids:p.proposal_ids as string[],verification:proofs(p.verification,p.proposal_ids as string[]),source_writes:false,acceptance_state:p.acceptance_state as GoalRun['acceptance_state'],...(outcome?{outcome}:{}),...(policy?{failure_policy:policy}:{}),...(native?{verification_policy:native}:{}),...(p.correction_round!==undefined?{correction_round:p.correction_round as boolean}:{}),scope:'goal_investigation'};
}
export class GoalClient{
 transport:TaskTransport;
 constructor(transport:TaskTransport){this.transport=transport;}
 async nativePolicy(project:string,chat:string,run:string){
  if(!ref(run))throw new Error('Invalid goal run.');
  const p=obj(await this.transport.get(goalPath(chat)+`/goal-runs/${run}/verification-policy/review`)),plan=obj(p.plan);
  if(!sha(p.sha256)||plan.project!==project||plan.chat!==chat||plan.run_id!==run||!sha(plan.start_sha256)||plan.scope!=='automatic_correction_verification'||plan.additional_model_calls!==0||plan.source_writes!==false||plan.native_execution!==true||plan.maximum_steps_per_proposal!==4||!Number.isInteger(plan.maximum_proposals)||Number(plan.maximum_proposals)<1||Number(plan.maximum_proposals)>2||typeof plan.profile!=='string'||!plan.profile||plan.profile.length>256||typeof plan.deadline!=='number'||!Number.isFinite(plan.deadline)||plan.deadline<=0)throw new Error('Native policy review changed.');
  return {sha256:p.sha256,profile:plan.profile,maximum_proposals:Number(plan.maximum_proposals),deadline:plan.deadline};
 }
 async policy(project:string,chat:string,run:string){
  if(!ref(run))throw new Error('Invalid goal run.');
  const p=obj(await this.transport.get(goalPath(chat)+`/goal-runs/${run}/failure-policy/review`)),plan=obj(p.plan);
  if(!sha(p.sha256)||plan.project!==project||plan.chat!==chat||plan.run_id!==run||!sha(plan.start_sha256)||plan.scope!=='automatic_failure_investigation'||plan.additional_model_calls!==0||plan.source_writes!==false||plan.native_execution!==false||!Number.isInteger(plan.remaining_rounds)||Number(plan.remaining_rounds)<1||Number(plan.remaining_rounds)>2||plan.maximum_remaining_model_calls!==4*Number(plan.remaining_rounds)||typeof plan.model!=='string'||!plan.model||plan.model.length>256||typeof plan.deadline!=='number'||!Number.isFinite(plan.deadline)||plan.deadline<=0)throw new Error('Failure policy review changed.');
  return {sha256:p.sha256,maximum_model_calls:Number(plan.maximum_remaining_model_calls),model:plan.model,deadline:plan.deadline};
 }
 async outcome(project:string,chat:string,run:string){
  if(!ref(run))throw new Error('Invalid goal run.');
  const p=obj(await this.transport.get(goalPath(chat)+`/goal-runs/${run}/outcome`)),plan=obj(p.plan);
  if(!sha(p.sha256)||plan.project!==project||plan.chat!==chat||plan.run_id!==run||plan.scope!=='owner_acceptance'||plan.source_writes!==false||plan.model_calls_authorized!==false||!sha(plan.start_sha256)||!sha(plan.evidence_sha256)||!Array.isArray(plan.criteria)||plan.criteria.length<1||plan.criteria.length>8)throw new Error('Outcome review changed.');
  const criteria=plan.criteria.map((raw,i)=>{const c=obj(raw);if(c.id!==String(i+1)||typeof c.description!=='string'||!c.description.trim()||[...c.description].length>500)throw new Error('Acceptance criteria changed.');return {id:c.id as string,description:c.description};});
  return {sha256:p.sha256,criteria};
 }
 async failure(project:string,chat:string,run:string){
  if(!ref(run))throw new Error('Invalid goal run.');
  const p=obj(await this.transport.get(goalPath(chat)+`/goal-runs/${run}/followup`)),plan=obj(p.plan);
  if(!sha(p.sha256)||plan.project!==project||plan.chat!==chat||plan.run_id!==run||!ref(plan.proposal_id)||!sha(plan.evidence_sha256)||!Number.isInteger(plan.next_round)||Number(plan.next_round)<2||Number(plan.next_round)>3||plan.remaining_rounds!==4-Number(plan.next_round)||plan.maximum_model_calls!==4*Number(plan.remaining_rounds)||plan.source_writes!==false||plan.acceptance_state!=='unverified')throw new Error('Failure review changed.');
  return {sha256:p.sha256,maximum_model_calls:Number(plan.maximum_model_calls)};
 }
 async list(project:string,chat:string,previous:GoalRun[]=[]){
  identifier(project);const p=obj(await this.transport.get(goalPath(chat)+'/goals')),catalog=obj(p.plans);
  if(p.chat!==chat||p.run_limit!==3||typeof p.limited!=='boolean'||!Array.isArray(p.runs)||p.runs.length>3||!Array.isArray(catalog.plans)||catalog.plans.length>3)throw new Error('Goal catalogue changed.');
  const plans=catalog.plans.map(value=>{const v=obj(value);if(!ref(v.goal_id)||typeof v.objective!=='string'||!v.objective.trim()||[...v.objective].length>300)throw new Error('Invalid goal plan.');return {goal_id:v.goal_id,objective:v.objective};});
  const runs=p.runs.map(value=>checkedGoal(value,project,chat,previous.find(run=>run.run_id===obj(value).run_id)));
  if(new Set(plans.map(v=>v.goal_id)).size!==plans.length||new Set(runs.map(v=>v.run_id)).size!==runs.length)throw new Error('Duplicate goal identities.');
  return {plans,runs,limited:p.limited||catalog.discovery_limited===true};
 }
 async review(project:string,chat:string,goal:string,provider:string){
  if(!ref(goal)||!/^catalogue_[a-zA-Z0-9_-]{1,100}$/.test(provider))throw new Error('Select a configured project model.');
  const p=obj(await this.transport.post(goalPath(chat)+`/goals/${goal}/review`,{provider}));
  if(p.available===false&&p.reason==='already_started'){const receipt=checkedGoal(p.receipt,project,chat);if(receipt.goal_id!==goal)throw new Error('Goal changed.');return {receipt,sha256:null,objective:receipt.objective,model:receipt.model};}
  const plan=obj(p.plan);
  if(p.available!==true||p.reason!=='review_required'||p.receipt!==null||!sha(p.sha256)||plan.project!==project||plan.chat!==chat||plan.goal_id!==goal||plan.provider!==provider||plan.maximum_rounds!==3||plan.calls_per_round!==4||plan.maximum_model_calls!==12||plan.duration_seconds!==600||plan.source_writes!==false||plan.acceptance_state!=='unverified'||typeof plan.objective!=='string'||!plan.objective||[...plan.objective].length>1000||typeof plan.model!=='string'||!plan.model||plan.model.length>256||!Number.isInteger(plan.maximum_output_tokens)||Number(plan.maximum_output_tokens)<256||Number(plan.maximum_output_tokens)>8192)throw new Error('Goal review changed.');
  return {receipt:null,sha256:p.sha256,objective:plan.objective,model:plan.model};
 }
 async send(intent:GoalIntent){
  const p=checkedGoalIntent(intent,intent.project,intent.chat),path=goalPath(p.chat);
  const raw=p.kind==='start'?await this.transport.post(path+`/goals/${p.goal}/confirm`,{provider:p.provider,expected_sha256:p.sha256,request_id:p.request_id,allow_model_calls:true}):p.kind==='verification-policy'?await this.transport.post(path+`/goal-runs/${p.run}/verification-policy/confirm`,{expected_sha256:p.sha256,request_id:p.request_id,allow_native_execution:true}):p.kind==='verification-revoke'?await this.transport.post(path+`/goal-runs/${p.run}/verification-policy/revoke`,{request_id:p.request_id}):p.kind==='outcome'?await this.transport.post(path+`/goal-runs/${p.run}/outcome/confirm`,{expected_sha256:p.sha256,request_id:p.request_id,criterion_ids:p.criterion_ids,acknowledge_acceptance:true}):p.kind==='policy-revoke'?await this.transport.post(path+`/goal-runs/${p.run}/failure-policy/revoke`,{request_id:p.request_id}):p.kind==='followup'||p.kind==='failure-policy'?await this.transport.post(path+`/goal-runs/${p.run}/${p.kind==='followup'?'followup':'failure-policy'}/confirm`,{expected_sha256:p.sha256,request_id:p.request_id,allow_model_calls:true}):await this.transport.post(path+`/goal-runs/${p.run}/control`,{action:p.action,request_id:p.request_id});
  const run=checkedGoal(raw,p.project,p.chat);
  if(p.kind==='start'&&(run.request_id!==p.request_id||run.goal_id!==p.goal)||p.kind!=='start'&&run.run_id!==p.run)throw new Error('Goal receipt changed.');
  if(p.kind==='outcome'&&(run.state!=='owner_accepted'||run.outcome?.request_id!==p.request_id))throw new Error('Owner acceptance unconfirmed.');
  if(p.kind==='failure-policy'&&run.failure_policy?.request_id!==p.request_id||p.kind==='policy-revoke'&&(run.failure_policy?.state!=='revoked'||run.failure_policy.revocation_request_id!==p.request_id))throw new Error('Policy intent unconfirmed.');
  if(p.kind==='verification-policy'&&run.verification_policy?.request_id!==p.request_id||p.kind==='verification-revoke'&&(run.verification_policy?.state!=='revoked'||run.verification_policy.revocation_request_id!==p.request_id))throw new Error('Native policy intent unconfirmed.');
  return run;
 }
 async resolve(intent:GoalIntent,withdraw=false){
  const p=checkedGoalIntent(intent,intent.project,intent.chat);
  if(p.kind==='control')throw new Error('Check goal status or retry the saved control.');
  const base=goalPath(p.chat)+(p.kind==='start'?`/goals/${p.goal}`:`/goal-runs/${p.run}/${p.kind==='outcome'?'outcome':p.kind==='followup'?'followup':['verification-policy','verification-revoke'].includes(p.kind)?'verification-policy':'failure-policy'}`),raw=obj(withdraw?await this.transport.post(base+'/withdraw',{request_id:p.request_id}):await this.transport.get(base+'/requests/'+p.request_id));
  if(!['accepted','withdrawn','not_observed'].includes(String(raw.state)))throw new Error('Unknown goal admission.');
  const receipt=raw.receipt===null?null:checkedGoal(raw.receipt,p.project,p.chat);
  if(raw.state==='accepted'&&!receipt||raw.state!=='accepted'&&receipt||p.kind!=='start'&&raw.request_id!==p.request_id||receipt&&(p.kind==='start'?(receipt.goal_id!==p.goal||receipt.request_id!==p.request_id):receipt.run_id!==p.run)||receipt&&p.kind==='outcome'&&(receipt.state!=='owner_accepted'||receipt.outcome?.request_id!==p.request_id))throw new Error('Goal admission identity changed.');
  if(receipt&&(p.kind==='failure-policy'&&receipt.failure_policy?.request_id!==p.request_id||p.kind==='policy-revoke'&&(receipt.failure_policy?.state!=='revoked'||receipt.failure_policy.revocation_request_id!==p.request_id)))throw new Error('Policy recovery changed.');
  if(receipt&&(p.kind==='verification-policy'&&receipt.verification_policy?.request_id!==p.request_id||p.kind==='verification-revoke'&&(receipt.verification_policy?.state!=='revoked'||receipt.verification_policy.revocation_request_id!==p.request_id)))throw new Error('Native policy recovery changed.');
  return {state:String(raw.state),receipt};
 }
}

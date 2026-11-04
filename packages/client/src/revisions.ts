import {object,text} from './catalog.ts';
import {identifier} from './index.ts';
import {scopedTask} from './taskReview.ts';
import type {CodingTask,TaskTransport} from './tasks.ts';
export type RevisionIntent={project_id:string;session_id:string;proposal_id:string;context_sha256:string;response_sha256:string;feedback:string;allow_model_call:true};
export type RevisionOptions={eligible:boolean;reason:string|null;remaining_calls:number;remaining_cycles:number;current_proposal_id:string|null;attempts:{proposal_id:string;cycle:number;state:string}[]};
const hash=(value:unknown):value is string=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value);
export function revisionIntent(raw:unknown,task:Pick<CodingTask,'project_id'|'session_id'>):RevisionIntent{
  const v=object(raw);
  const keys=['project_id','session_id','proposal_id','context_sha256','response_sha256','feedback','allow_model_call'];
  if(Object.keys(v).length!==keys.length||Object.keys(v).some(k=>!keys.includes(k))||v.project_id!==task.project_id||v.session_id!==task.session_id||!hash(v.context_sha256)||!hash(v.response_sha256)||v.allow_model_call!==true)throw new Error('Invalid saved correction scope.');
  return {project_id:identifier(text(v.project_id,64)),session_id:identifier(text(v.session_id,64)),proposal_id:identifier(text(v.proposal_id,64)),context_sha256:v.context_sha256,response_sha256:v.response_sha256,feedback:text(v.feedback,8000),allow_model_call:true};
}
export class RevisionClient{
  constructor(privateTransport:TaskTransport){this.transport=privateTransport;}
  private transport:TaskTransport;
  async options(task:CodingTask):Promise<RevisionOptions>{
    const v=object(await this.transport.get(`/v1/coding-tasks/${identifier(task.task_id)}/revision`));
    if(v.schema_version!==1||v.task_id!==task.task_id||v.project_id!==task.project_id||v.session_id!==task.session_id||typeof v.eligible!=='boolean'||!(v.reason===null||typeof v.reason==='string')||!Array.isArray(v.attempts)||v.attempts.length>64)throw new Error('Invalid correction options.');
    for(const name of ['remaining_calls','remaining_cycles'])if(!Number.isSafeInteger(v[name])||Number(v[name])<0||Number(v[name])>64)throw new Error('Invalid correction budget.');
    const current=v.current_proposal_id===null?null:identifier(text(v.current_proposal_id,64));
    if(current!==task.proposal_id)throw new Error('Task proposal changed. Refresh task details.');
    if(v.eligible&&(!current||!v.remaining_calls||!v.remaining_cycles||v.reason!==null||task.state!=='waiting_review'))throw new Error('Contradictory correction options.');
    const attempts=v.attempts.map(raw=>{const a=object(raw);if(!Number.isSafeInteger(a.cycle)||Number(a.cycle)<1||Number(a.cycle)>64)throw new Error('Invalid proposal attempt.');return {proposal_id:identifier(text(a.proposal_id,64)),cycle:Number(a.cycle),state:text(a.state,64)};});
    if(new Set(attempts.map(a=>a.proposal_id)).size!==attempts.length||new Set(attempts.map(a=>a.cycle)).size!==attempts.length)throw new Error('Duplicate proposal attempts.');
    return {eligible:v.eligible,reason:v.reason as string|null,remaining_calls:Number(v.remaining_calls),remaining_cycles:Number(v.remaining_cycles),current_proposal_id:current,attempts};
  }
  async request(task:CodingTask,intent:RevisionIntent){
    const input=revisionIntent(intent,task);
    return scopedTask(await this.transport.post(`/v1/coding-tasks/${identifier(task.task_id)}/revision`,input),task.task_id,task.project_id,task.session_id);
  }
}

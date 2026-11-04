import type {TaskTransport} from '../../../packages/client/src/tasks.ts';
import {identifier} from '../../../packages/client/src/index.ts';
import {isFailureCode,type ExecutionScope} from './chatExecution.ts';
export type ResponseState={turn_id:string;message_id:number;state:'planned'|'generating'|'completed'|'failed'|'interrupted';failure?:string;scheduling?:'not_started'|'queued'|'running'|'unobserved'};
export async function responseHistory(transport:TaskTransport,scope:ExecutionScope,ids:number[]):Promise<ResponseState[]>{
 identifier(scope.project);identifier(scope.session);
 if(!ids.length||ids.length>60||ids.some(id=>!Number.isSafeInteger(id)||id<1)||new Set(ids).size!==ids.length)throw new Error('Invalid response history selection.');
 const value=await transport.post(`/v1/conversations/${scope.session}/response-status`,{message_ids:ids}) as {project:string;conversation:string;items:ResponseState[]};
 if(!value||value.project!==scope.project||value.conversation!==scope.session||!Array.isArray(value.items)||value.items.length>ids.length)throw new Error('Response history scope changed.');
 const seen=new Set<number>();
 return value.items.map(row=>{
  if(!row||!ids.includes(row.message_id)||seen.has(row.message_id)||!['planned','generating','completed','failed','interrupted'].includes(row.state)||row.state==='failed'&&!isFailureCode(row.failure)||row.state!=='failed'&&row.failure!==undefined)throw new Error('Invalid response history record.');
  identifier(row.turn_id);seen.add(row.message_id);
  if(['planned','generating'].includes(row.state)?!['not_started','queued','running','unobserved'].includes(row.scheduling||''):row.scheduling!==undefined)throw new Error('Invalid response execution observation.');
  if(row.scheduling==='unobserved'&&row.state!=='generating')throw new Error('Invalid uncertain response state.');
  return {turn_id:row.turn_id,message_id:row.message_id,state:row.state,...(row.failure?{failure:row.failure}:{}),...(row.scheduling?{scheduling:row.scheduling}:{})};
 });
}

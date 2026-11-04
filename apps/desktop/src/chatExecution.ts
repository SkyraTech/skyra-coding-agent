import {identifier} from '../../../packages/client/src/index.ts';
import type {TaskTransport} from '../../../packages/client/src/tasks.ts';

export type ExecutionScope={project:string;session:string};
export type Execution={turn_id:string;project:string;conversation:string;state:'planned'|'generating'|'completed'|'failed'|'interrupted';scheduling:'not_started'|'queued'|'running'|'unobserved'|'terminal';failure?:string;document_cancellation?:{cancelled:number;unavailable:number}};
export function stoppedNotice(value:Execution):string{
 if(value.state!=='interrupted')return 'The response had already finished.';
 const text='Stopped locally. An in-flight provider request may still finish, but its late reply will not be added.';
 if(value.document_cancellation?.unavailable)return text+' Some document cancellations could not be confirmed. Check the document controls.';
 return text+(value.document_cancellation?.cancelled?' This response’s document jobs were cancelled; native workers may still finish privately.':'');
}
const failures=new Set(['dispatch_failed','generation_failed','invalid_model_response','context_budget_exceeded','provider_timeout','provider_connection_failed','provider_output_limit','provider_incomplete_response',...[400,401,403,404,408,413,429,500,502,503,504].map(code=>'provider_http_'+code)]);
export const isFailureCode=(value:unknown):value is string=>typeof value==='string'&&failures.has(value);
export function executionNotice(state:string,failure?:string):string{
 if(state==='completed')return '';
 if(state==='interrupted')return 'This response was stopped. Your message and history were retained.';
 const suffix=' Your message and history were retained.';
 if(failure==='provider_connection_failed')return 'Could not connect to the model provider.'+suffix;
 if(failure==='provider_timeout'||failure==='provider_http_408'||failure==='provider_http_504')return 'The model provider did not respond before the deadline.'+suffix;
 if(failure==='provider_http_401'||failure==='provider_http_403')return 'The model provider rejected access. Check its key and model permissions in Settings.'+suffix;
 if(failure==='provider_http_429')return 'The model provider reported a rate or quota limit. Check your provider allowance before retrying.'+suffix;
 if(failure==='context_budget_exceeded')return 'The request exceeded the available context limit.'+suffix;
 if(failure==='provider_output_limit'||failure==='provider_incomplete_response'||failure==='invalid_model_response')return 'The model returned an incomplete or unusable response.'+suffix;
 return 'The response could not be completed.'+suffix;
}
export async function execution(transport:TaskTransport,scope:ExecutionScope,turn:string,action:'status'|'start'|'stop'):Promise<Execution>{
 identifier(scope.project);identifier(scope.session);identifier(turn);
 if(!['status','start','stop'].includes(action))throw new Error('Invalid chat execution operation.');
 const path=`/v1/model-turns/${turn}/${action==='status'?'dispatch':action}`;
 const value=(action==='status'?await transport.get(path):await transport.post(path,{})) as Execution;
 if(!value||value.turn_id!==turn||value.project!==scope.project||value.conversation!==scope.session||
  !['planned','generating','completed','failed','interrupted'].includes(value.state)||
  !['not_started','queued','running','unobserved','terminal'].includes(value.scheduling)||
  ['completed','failed','interrupted'].includes(value.state)!==(value.scheduling==='terminal'))throw new Error('Chat execution response scope/state mismatch.');
 if(value.failure!==undefined&&(value.state!=='failed'||!failures.has(value.failure)))throw new Error('Invalid safe failure code.');
 const docs=value.document_cancellation;
 if(docs!==undefined&&(!docs||value.state!=='interrupted'||!Number.isSafeInteger(docs.cancelled)||docs.cancelled<0||!Number.isSafeInteger(docs.unavailable)||docs.unavailable<0||docs.cancelled+docs.unavailable>4))throw new Error('Invalid document cancellation result.');
 return {turn_id:turn,project:value.project,conversation:value.conversation,state:value.state,scheduling:value.scheduling,...(value.failure?{failure:value.failure}:{}),...(docs?{document_cancellation:{cancelled:docs.cancelled,unavailable:docs.unavailable}}:{})};
}

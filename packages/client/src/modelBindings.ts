import type {TaskTransport} from './tasks.ts';
import {identifier} from './index.ts';
import {object,text} from './catalog.ts';
export type ModelBinding={binding_id:string;project_id:string;model_id:string;provider_code:string;model_code:string;key_slot:string;
  runtime_provider:string;max_output_tokens:number;timeout_seconds:number;request_id:string;is_enabled:boolean;starts_work:false};
export type BindingInput={model_id:string;key_slot:string;max_output_tokens:number;timeout_seconds:number;request_id:string};
const uuid=/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
function bindingId(value:unknown):string{
  const id=text(value,36);if(!uuid.test(id))throw new Error('Invalid binding identity.');return id;
}
function keySlot(value:unknown):string{
  const slot=text(value,64);
  for(const prefix of ['GEMINI_API_KEY','GROQ_API_KEY','NVIDIA_API_KEY']){
    if(slot===prefix)return slot;
    if(slot.startsWith(prefix+'_')&&/^[0-9]+$/.test(slot.slice(prefix.length+1)))return slot;
  }
  throw new Error('Invalid model key slot.');
}
function integer(value:unknown,min:number,max:number):number{
  if(typeof value!=='number'||!Number.isInteger(value)||value<min||value>max)throw new Error('Invalid binding limit.');return value;
}
export function bindingInput(value:unknown):BindingInput{
  const b=object(value),keys=Reflect.ownKeys(b);
  if(keys.some(key=>typeof key!=='string')||keys.length!==5||keys.sort().join(',')!=='key_slot,max_output_tokens,model_id,request_id,timeout_seconds')throw new Error('Invalid saved model binding request.');
  return {model_id:bindingId(b.model_id),key_slot:keySlot(b.key_slot),
    max_output_tokens:integer(b.max_output_tokens,256,8192),timeout_seconds:integer(b.timeout_seconds,15,120),request_id:bindingId(b.request_id)};
}
function decode(raw:unknown,project:string):ModelBinding{
  const b=object(raw),id=bindingId(b.binding_id);
  if(b.project_id!==project||b.runtime_provider!=='catalogue_'+id.replaceAll('-','')||b.starts_work!==false||typeof b.is_enabled!=='boolean')throw new Error('Invalid model binding response.');
  return {binding_id:id,project_id:project,model_id:bindingId(b.model_id),provider_code:text(b.provider_code,64),model_code:text(b.model_code,160),
    key_slot:keySlot(b.key_slot),runtime_provider:b.runtime_provider,max_output_tokens:integer(b.max_output_tokens,256,8192),timeout_seconds:integer(b.timeout_seconds,15,120),
    request_id:bindingId(b.request_id),is_enabled:b.is_enabled,starts_work:false};
}
export class ModelBindingClient{
  transport:TaskTransport;
  constructor(transport:TaskTransport){this.transport=transport;}
  path(project:string){return `/v1/projects/${identifier(project)}/model-bindings`;}
  async options(project:string){const data=object(await this.transport.get(this.path(project)));
    if(data.schema_version!==1||data.project_id!==project||!Array.isArray(data.bindings)||data.bindings.length>64)throw new Error('Invalid model binding list.');
    const autoProvider=data.auto_provider;
    if(autoProvider!==undefined&&(typeof autoProvider!=='string'||!/^catalogue_auto_[a-f0-9]{64}$/.test(autoProvider)))throw new Error('Invalid Auto route.');
    return {bindings:data.bindings.map(b=>decode(b,project)),autoProvider};}
  async list(project:string){return (await this.options(project)).bindings;}
  async create(project:string,body:BindingInput){
    body=bindingInput(body);
    const result=decode(await this.transport.post(this.path(project)+'/create',body),project);
    if(result.request_id!==body.request_id||result.model_id!==body.model_id||result.key_slot!==body.key_slot
      ||result.max_output_tokens!==body.max_output_tokens||result.timeout_seconds!==body.timeout_seconds)throw new Error('Binding acknowledgment does not match saved request.');return result;
  }
  async disable(project:string,id:string){id=bindingId(id);
    const result=object(await this.transport.post(this.path(project)+'/'+id+'/disable',{}));
    if(result.binding_id!==id||result.is_enabled!==false)throw new Error('Unverified binding revocation');}
}

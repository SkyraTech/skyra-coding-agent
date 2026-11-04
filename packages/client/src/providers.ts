import type {TaskTransport} from './tasks.ts';

export type ProviderFields={provider_code:string;display_name:string;adapter_key:string;base_url:string;is_enabled:boolean};
export type Provider=ProviderFields&{provider_id:string;revision:number;created_at:string;updated_at:string};
export type Catalogue={scope_id:string;adapters:{key:string;label:string}[];providers:Provider[]};
export type ProviderIntent={path:string;body:ProviderFields&{request_id:string;expected_revision?:number}};
const uuid=/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
function object(value:unknown):Record<string,unknown>{
  if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('Invalid provider response.');
  return value as Record<string,unknown>;
}
function string(value:unknown,max:number):string{
  if(typeof value!=='string'||!value.length||value.length>max)throw new Error('Invalid provider field.');return value;
}
function fields(value:unknown):ProviderFields{
  const p=object(value),code=string(p.provider_code,64);
  if(!/^[a-z][a-z0-9_]*$/.test(code)||typeof p.is_enabled!=='boolean')throw new Error('Invalid provider fields.');
  const url=string(p.base_url,2048),parsed=new URL(url);
  if(parsed.username||parsed.password||/[?#\s\\]/.test(url)||!['https:','http:'].includes(parsed.protocol)
    ||(parsed.protocol==='http:'&&!['localhost','127.0.0.1','[::1]'].includes(parsed.hostname)))throw new Error('Unsafe provider endpoint.');
  return {provider_code:code,display_name:string(p.display_name,120),adapter_key:string(p.adapter_key,48),base_url:url,is_enabled:p.is_enabled};
}
function provider(value:unknown):Provider{
  const p=object(value),id=string(p.provider_id,36);
  if(!uuid.test(id)||!Number.isSafeInteger(p.revision)||Number(p.revision)<0)throw new Error('Invalid provider identity.');
  for(const key of ['created_at','updated_at'])if(typeof p[key]!=='string'||!Number.isFinite(Date.parse(p[key] as string)))throw new Error('Invalid provider timestamp.');
  return {...fields(value),provider_id:id,revision:Number(p.revision),created_at:p.created_at as string,updated_at:p.updated_at as string};
}
export function decodeIntent(value:unknown):ProviderIntent{
  const intent=object(value),body=object(intent.body),path=string(intent.path,120),request=string(body.request_id,36);
  if(!uuid.test(request)||!(path==='/v1/model-providers/create'||/^\/v1\/model-providers\/[a-f0-9-]{36}\/update$/.test(path)))throw new Error('Invalid saved provider request.');
  const updating=path.endsWith('/update');
  if(updating&&(!uuid.test(path.split('/')[3])||!Number.isSafeInteger(body.expected_revision)||Number(body.expected_revision)<0))throw new Error('Invalid provider revision.');
  return {path,body:{...fields(body),request_id:request,...(updating?{expected_revision:Number(body.expected_revision)}:{})}};
}
export class ProviderClient{
  private transport:TaskTransport;
  constructor(transport:TaskTransport){this.transport=transport;}
  async list():Promise<Catalogue>{
    const value=object(await this.transport.get('/v1/model-providers'));
    if(value.schema_version!==1||typeof value.scope_id!=='string'||!/^[a-f0-9]{64}$/.test(value.scope_id)
      ||!Array.isArray(value.providers)||value.providers.length>100||!Array.isArray(value.adapters)||value.adapters.length>32)throw new Error('Invalid provider catalogue.');
    const adapters=value.adapters.map(item=>{const a=object(item);return {key:string(a.key,48),label:string(a.label,120)};});
    const providers=value.providers.map(provider);
    if(new Set(providers.map(p=>p.provider_id)).size!==providers.length)throw new Error('Duplicate provider identity.');
    return {scope_id:value.scope_id,adapters,providers};
  }
  async save(value:ProviderIntent){
    const intent=decodeIntent(value);
    const result=object(await this.transport.post(intent.path,intent.body));
    const row=provider(result.provider);
    if(result.request_id!==intent.body.request_id||typeof result.replayed!=='boolean'
      ||(intent.path.endsWith('/update')&&row.provider_id!==intent.path.split('/')[3]))throw new Error('Provider acknowledgment could not be verified. Reconcile the saved request.');
    return {provider:row,replayed:result.replayed};
  }
}

import type {TaskTransport} from './tasks.ts';
export type Model={model_id:string;provider_id:string;provider_code:string;provider_name:string;model_code:string;display_name:string;
  input_token_limit:number|null;output_token_limit:number|null;supports_reasoning:boolean|null;published_tokens_per_second:number|null;
  documentation_url:string;documentation_verified_at:string|null;discovered_at:string;metadata_source:string;probe_summary?:ProbeSummary|null};
export type ProbeSummary={probe_kind:'status_json_v1';state:string;elapsed_client_ms:number;observed_at:string;error_code:string|null};
export type Ranking='balanced'|'throughput'|'context'|'probe';
const uuid=/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
function obj(v:unknown):Record<string,unknown>{if(!v||typeof v!=='object'||Array.isArray(v))throw new Error('Invalid model response.');return v as Record<string,unknown>;}
function str(v:unknown,max=200):string{if(typeof v!=='string'||!v||v.length>max)throw new Error('Invalid model field.');return v;}
function optionalNumber(v:unknown):number|null{if(v===null)return null;if(!Number.isSafeInteger(v)||Number(v)<=0)throw new Error('Invalid model limit.');return Number(v);}
function decodeProbe(value:unknown):ProbeSummary|null{
  if(value==null)return null;const p=obj(value);
  if(p.probe_kind!=='status_json_v1'||!['valid_json_response','unexpected_response','request_failed','preflight_failed'].includes(String(p.state))
    ||typeof p.elapsed_client_ms!=='number'||!Number.isFinite(p.elapsed_client_ms)||p.elapsed_client_ms<0||p.elapsed_client_ms>=3600000
    ||typeof p.observed_at!=='string'||!Number.isFinite(Date.parse(p.observed_at))
    ||(p.error_code!==null&&(typeof p.error_code!=='string'||!/^[a-z0-9_]{1,64}$/.test(p.error_code))))throw new Error('Invalid model probe evidence.');
  return {probe_kind:'status_json_v1',state:String(p.state),elapsed_client_ms:p.elapsed_client_ms,observed_at:p.observed_at,error_code:p.error_code as string|null};
}
export class ModelClient{
  transport:TaskTransport;
  constructor(transport:TaskTransport){this.transport=transport;}
  async list():Promise<Model[]>{
    const data=obj(await this.transport.get('/v1/provider-models'));
    if(data.schema_version!==1||!Array.isArray(data.models)||data.models.length>1000||data.latency_status!=='not_benchmarked'||data.account_cost_status!=='unknown')throw new Error('Invalid model catalogue.');
    const result=data.models.map(raw=>{
      const m=obj(raw),id=str(m.model_id,36),providerId=str(m.provider_id,36);
      if(!uuid.test(id)||!uuid.test(providerId)||![true,false,null].includes(m.supports_reasoning as boolean|null))throw new Error('Invalid model identity.');
      const source=str(m.documentation_url,500);
      if(!['https://console.groq.com/docs/models','https://ai.google.dev/api/models','https://docs.api.nvidia.com/nim/reference/llm-apis'].includes(source))throw new Error('Untrusted model documentation link.');
      const discovered=str(m.discovered_at,64),verified=m.documentation_verified_at===null?null:str(m.documentation_verified_at,10);
      if(!Number.isFinite(Date.parse(discovered))||(verified!==null&&!/^\d{4}-\d{2}-\d{2}$/.test(verified)))throw new Error('Invalid model observation date.');
      return {model_id:id,provider_id:providerId,provider_code:str(m.provider_code,64),provider_name:str(m.provider_name,120),
        model_code:str(m.model_code,160),display_name:str(m.display_name),input_token_limit:optionalNumber(m.input_token_limit),
        output_token_limit:optionalNumber(m.output_token_limit),supports_reasoning:m.supports_reasoning as boolean|null,
        published_tokens_per_second:optionalNumber(m.published_tokens_per_second),documentation_url:source,
        documentation_verified_at:verified,discovered_at:discovered,metadata_source:str(m.metadata_source,64),probe_summary:decodeProbe(m.probe_summary)};
    });
    if(new Set(result.map(m=>m.model_id)).size!==result.length)throw new Error('Duplicate model identities.');
    return result;
  }
}
export function publishedSpeed(model:Model,now=Date.now()):number|null{
  if(!model.documentation_verified_at||now-Date.parse(model.documentation_verified_at)>7*86400000)return null;
  return model.published_tokens_per_second;
}
export function observedProbeMs(model:Model,now=Date.now()):number|null{
  const p=model.probe_summary;if(!p||p.state!=='valid_json_response')return null;
  const age=now-Date.parse(p.observed_at);return age>=0&&age<=7*86400000?p.elapsed_client_ms:null;
}
/** Everyday setup suggestions require recent positive evidence; the full catalogue stays in Settings. */
export function responsiveModels(models:Model[],now=Date.now()):Model[]{
  return ranked(models.filter(model=>observedProbeMs(model,now)!==null
    && !/preview|experimental|latest/i.test(model.model_code)),'probe',now);
}
/** Transparent capability heuristic; not an inference-quality or latency benchmark. */
export function ranked(models:Model[],mode:Ranking,now=Date.now()):Model[]{
  return [...models].sort((a,b)=>{
    if(mode==='probe'){
      const left=observedProbeMs(a,now),right=observedProbeMs(b,now);
      if(left!==null&&right!==null&&left!==right)return left-right;
      if(left!==null&&right===null)return -1;if(left===null&&right!==null)return 1;
    }
    if(mode==='throughput'){const delta=(publishedSpeed(b,now)||0)-(publishedSpeed(a,now)||0);if(delta)return delta;}
    if(mode==='context'){const delta=(b.input_token_limit||0)-(a.input_token_limit||0);if(delta)return delta;}
    const preview=(m:Model)=>/preview|experimental|latest/.test(m.model_code)?1:0;
    return preview(a)-preview(b)||Number(b.supports_reasoning===true)-Number(a.supports_reasoning===true)
      ||(b.input_token_limit||0)-(a.input_token_limit||0)||a.model_code.localeCompare(b.model_code);
  });
}

import test from 'node:test';
import assert from 'node:assert/strict';
import {ranked,publishedSpeed,observedProbeMs,responsiveModels,ModelClient} from '../packages/client/src/models.ts';
const base={model_id:'11111111-1111-4111-8111-111111111111',provider_id:'22222222-2222-4222-8222-222222222222',provider_code:'groq',provider_name:'Groq',model_code:'openai/gpt-oss-20b',display_name:'GPT',input_token_limit:131072,output_token_limit:65536,supports_reasoning:true,published_tokens_per_second:1000,documentation_url:'https://console.groq.com/docs/models',documentation_verified_at:'2026-10-26',discovered_at:'2026-10-26T10:00:00Z',metadata_source:'provider_api+reviewed_docs'};
test('model rankings distinguish published throughput, context and unknown latency',()=>{
  const gemini={...base,model_id:'33333333-3333-4333-8333-333333333333',model_code:'gemini-3.8-flash',input_token_limit:1048576,published_tokens_per_second:null};
  const now=Date.parse('2026-10-26T12:00:00Z');
  assert.equal(ranked([gemini,base],'throughput',now)[0].model_code,base.model_code);
  assert.equal(ranked([gemini,base],'context',now)[0].model_code,gemini.model_code);
  assert.equal(publishedSpeed(base,Date.parse('2026-11-15')),null);
  assert.equal(publishedSpeed(gemini,now),null);
});
test('model client rejects foreign links and unsafe limits and strips private extras',async()=>{
  const response=row=>({schema_version:1,models:[row],latency_status:'not_benchmarked',account_cost_status:'unknown'});
  const client=new ModelClient({get:async()=>response({...base,key:'hidden'})});
  assert.equal((await client.list())[0].key,undefined);
  const nvidia={...base,provider_code:'nvidia',provider_name:'NVIDIA NIM',model_code:'z-ai/glm-5.3',documentation_url:'https://docs.api.nvidia.com/nim/reference/llm-apis',input_token_limit:null,output_token_limit:null,documentation_verified_at:null,published_tokens_per_second:null};
  assert.equal((await new ModelClient({get:async()=>response(nvidia)}).list())[0].provider_code,'nvidia');
  await assert.rejects(()=>new ModelClient({get:async()=>response({...base,documentation_url:'javascript:alert(1)'})}).list());
  await assert.rejects(()=>new ModelClient({get:async()=>response({...base,input_token_limit:Infinity})}).list());
});
test('observed ranking never promotes quick failures, unmeasured models or stale samples',()=>{
  const now=Date.parse('2026-10-26T12:00:00Z');
  const good={...base,probe_summary:{probe_kind:'status_json_v1',state:'valid_json_response',elapsed_client_ms:2000,observed_at:'2026-10-26T11:00:00Z',error_code:null}};
  const failed={...base,model_id:'33333333-3333-4333-8333-333333333333',model_code:'failed',probe_summary:{...good.probe_summary,state:'request_failed',elapsed_client_ms:1,error_code:'provider_http_504'}};
  assert.equal(ranked([failed,base,good],'probe',now)[0].model_code,good.model_code);
  assert.equal(observedProbeMs(failed,now),null);assert.equal(observedProbeMs(base,now),null);
  assert.equal(observedProbeMs(good,Date.parse('2026-11-15')),null);
});

test('everyday suggestions keep only fresh successful stable models while retaining catalogue data',()=>{
  const now=Date.parse('2026-10-27T12:00:00Z');
  const good={...base,probe_summary:{probe_kind:'status_json_v1',state:'valid_json_response',elapsed_client_ms:2000,observed_at:'2026-10-26T11:00:00Z',error_code:null}};
  const fast={...good,model_code:'openai/gpt-oss-120b',probe_summary:{...good.probe_summary,elapsed_client_ms:1400}};
  const failed={...good,model_code:'gemini-3.8-flash',probe_summary:{...good.probe_summary,state:'request_failed',elapsed_client_ms:1}};
  const stale={...good,model_code:'stale',probe_summary:{...good.probe_summary,observed_at:'2026-10-01T00:00:00Z'}};
  const preview={...good,model_code:'gemini-preview'};
  const all=[failed,stale,base,preview,good,fast];
  assert.deepEqual(responsiveModels(all,now).map(m=>m.model_code),['openai/gpt-oss-120b','openai/gpt-oss-20b']);
  assert.equal(all.length,6);assert.deepEqual(responsiveModels(all,Date.parse('2026-11-15')),[]);
});

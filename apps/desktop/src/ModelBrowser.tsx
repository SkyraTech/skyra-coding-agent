import {useEffect,useState} from 'react';
import {ModelClient,ranked,publishedSpeed,observedProbeMs,type Model,type Ranking} from '../../../packages/client/src/models.ts';
import {transport} from './transport';
import ModelVisibility from './ModelVisibility';
const client=new ModelClient(transport);
export default function ModelBrowser({runtimeModels=[]}:{runtimeModels?:{binding:string;model:string}[]}){
  const [models,setModels]=useState<Model[]>([]),[mode,setMode]=useState<Ranking>('balanced'),[selected,setSelected]=useState(''),[error,setError]=useState('');
  const [loading,setLoading]=useState(true);
  async function load(){setLoading(true);try{setError('');setModels(await client.list());}catch{setError('Model catalogue is unavailable.');}finally{setLoading(false);}}
  useEffect(()=>{void load();},[]);
  const options=ranked(models,mode),current=models.find(m=>m.model_id===selected);
  return <section className="provider-catalogue model-browser" aria-labelledby="model-browser-title" aria-busy={loading}>
    <h3 id="model-browser-title">Coding model catalogue</h3>
    <p className="muted">Listed by the provider, with coding-model filters. This browser does not change an approved coding connection.</p>
    {!loading&&!error&&<ModelVisibility models={models} legacyCodes={[...new Set(runtimeModels.filter(binding=>!binding.binding.startsWith('catalogue_')&&models.filter(model=>model.model_code===binding.model).length!==1).map(binding=>binding.model))]}/>}
    <label htmlFor="model-ranking">Compare models by</label>
    <select id="model-ranking" value={mode} onChange={e=>setMode(e.target.value as Ranking)}>
      <option value="balanced">Balanced capabilities (heuristic)</option><option value="throughput">Published output speed</option><option value="context">Largest context</option>
      <option value="probe">Observed small JSON response</option>
    </select>
    <label htmlFor="catalogue-model">Browse coding models</label>
    <select id="catalogue-model" disabled={loading} value={selected} onChange={e=>setSelected(e.target.value)}>
      <option value="">Choose a model to compare</option>
      {options.map(m=><option key={m.model_id} value={m.model_id}>{m.provider_name} · {m.model_code}{publishedSpeed(m)?` · ~${publishedSpeed(m)} published tokens/s`:''}</option>)}
    </select>
    <button type="button" disabled={loading} onClick={()=>void load()}>Reload saved models</button>
    {loading&&<p role="status">Loading saved model catalogue…</p>}
    {error&&<p role="status">{error}</p>}
    {!loading&&!error&&!models.length&&<p>No discovered coding models yet. Run the host model-discovery command.</p>}
    {current&&<dl>
      <dt>Context / output limits</dt><dd>{current.input_token_limit?.toLocaleString()||'Unknown'} / {current.output_token_limit?.toLocaleString()||'Unknown'} tokens</dd>
      <dt>Reasoning capability</dt><dd>{current.supports_reasoning===null?'Unknown':current.supports_reasoning?'Provider/documentation reported':'Not reported as supported'}</dd>
      <dt>Published throughput</dt><dd>{publishedSpeed(current)?`~${publishedSpeed(current)} output tokens/s`:'No current published comparison'} · not measured request latency</dd>
      <dt>Coding-workload latency</dt><dd>Not benchmarked</dd>
      <dt>Last small JSON probe</dt><dd>{current.probe_summary?<>
        {current.probe_summary.state==='valid_json_response'?'Valid JSON response':'Probe did not return valid JSON'} · {(current.probe_summary.elapsed_client_ms/1000).toFixed(2)}s client elapsed
        {current.probe_summary.error_code?` · ${current.probe_summary.error_code.replace('provider_http_','HTTP ')}`:''}
        <br/>{new Date(current.probe_summary.observed_at).toLocaleString()} · one sample, includes client setup
        {observedProbeMs(current)===null?' · excluded from observed-speed ranking':''}
      </>:'No recorded probe'}</dd>
      <dt>Account free allowance / billing</dt><dd>Not verified by the model-list API</dd>
      <dt>Model list checked</dt><dd>{new Date(current.discovered_at).toLocaleString()}</dd>
      <dt>Evidence</dt><dd><a href={current.documentation_url} target="_blank" rel="noreferrer">Official model documentation</a>{current.documentation_verified_at?` · reviewed ${current.documentation_verified_at}`:''}</dd>
    </dl>}
    <p className="muted">Output throughput and time to first response are different. A single fixed-JSON probe is not a coding or quality benchmark; failed/stale probes are excluded from observed-speed ranking. Capability sorting is a heuristic. Existing approved model access remains separate.</p>
  </section>;
}

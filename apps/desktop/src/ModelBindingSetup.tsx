import {useEffect,useState} from 'react';
import {ModelBindingClient,bindingInput,type BindingInput,type ModelBinding} from '../../../packages/client/src/modelBindings.ts';
import {ModelClient,type Model} from '../../../packages/client/src/models.ts';
import {transport,ServiceError} from './transport';
const client=new ModelBindingClient(transport);
type Slot={provider_id:string;key_slot:string;is_enabled:boolean};
export default function ModelBindingSetup({project,reviewAccess,changed}:{project:string;reviewAccess:(alias:string)=>void;changed?:()=>Promise<unknown>}){
  const [models,setModels]=useState<Model[]>([]),[slots,setSlots]=useState<Slot[]>([]),[bindings,setBindings]=useState<ModelBinding[]>([]);
  const [model,setModel]=useState(''),[slot,setSlot]=useState(''),[output,setOutput]=useState(4096);
  const [pending,setPending]=useState<BindingInput|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[loaded,setLoaded]=useState(false);
  const key='skyra.code.model-binding-intent.v1.'+project;
  const current=models.find(m=>m.model_id===model);
  const choices=slots.filter(s=>s.provider_id===current?.provider_id&&s.is_enabled);
  async function load(){setBusy(true);setError('');try{
    const [rows,available,keys]=await Promise.all([client.list(project),new ModelClient(transport).list(),transport.get('/v1/provider-credentials')]);
    const data=keys as {credentials:Slot[]};if(!Array.isArray(data.credentials))throw new Error('Invalid key status.');
    const raw=localStorage.getItem(key);setPending(raw?bindingInput(JSON.parse(raw)):null);
    setBindings(rows);setModels(available);setSlots(data.credentials);setLoaded(true);
  }catch(e){setError(e instanceof Error?e.message:'Cannot load model setup.');setLoaded(false);}finally{setBusy(false);}}
  useEffect(()=>{void load();},[project]);
  useEffect(()=>{function changed(e:StorageEvent){if(e.key!==key)return;
    try{setPending(e.newValue?bindingInput(JSON.parse(e.newValue)):null);if(!e.newValue)void client.list(project).then(setBindings).catch(()=>setError('Reload bindings to see the latest state.'));}
    catch{setLoaded(false);setError('Saved binding request changed in another window. Preserve it and reload for recovery.');}}
    addEventListener('storage',changed);return()=>removeEventListener('storage',changed);},[project]);
  async function submit(body:BindingInput){if(busy||!loaded)return;setBusy(true);setError('');
    try{if(!navigator.locks)throw new Error('Safe model setup requires Windows WebView2 Web Locks support.');await navigator.locks.request(key,async()=>{
      const saved=localStorage.getItem(key);
      if(saved&&JSON.stringify(bindingInput(JSON.parse(saved)))!==JSON.stringify(bindingInput(body))){setPending(bindingInput(JSON.parse(saved)));throw new Error('Another window has a saved binding request. Reconcile it first.');}
      localStorage.setItem(key,JSON.stringify(body));setPending(body);
      await client.create(project,body);localStorage.removeItem(key);setPending(null);setBindings(await client.list(project));await changed?.();
    });}catch(e){if(e instanceof ServiceError&&!e.uncertain){localStorage.removeItem(key);setPending(null);}setError(e instanceof Error?e.message:'Binding could not be verified.');}finally{setBusy(false);}}
  return <section className="provider-catalogue" aria-labelledby="binding-setup-title"><h3 id="binding-setup-title">Project model setup</h3>
    <p className="muted">Register an exact model and protected key revision. This starts no work. Review source access and call limits separately. Model context is capped at 24 KB; free allowance and inference compatibility are not yet benchmarked.</p>
    {error&&<p role="alert">{error}</p>}<button disabled={busy} onClick={()=>void load()}>Reload model bindings</button>
    {pending?<><p>A saved binding request needs reconciliation.</p><button disabled={busy||!loaded} onClick={()=>void submit(pending)}>Reconcile model binding</button></>:<fieldset disabled={busy||!loaded}>
      <legend>New model binding</legend><label htmlFor="binding-model">Coding model</label>
      <select id="binding-model" value={model} onChange={e=>{setModel(e.target.value);setSlot('');}}><option value="">Choose listed model</option>{models.map(m=><option key={m.model_id} value={m.model_id}>{m.provider_name} · {m.model_code}</option>)}</select>
      <label htmlFor="binding-slot">Protected key slot</label><select id="binding-slot" value={slot} onChange={e=>setSlot(e.target.value)}><option value="">Choose stored key</option>{choices.map(s=><option key={s.key_slot}>{s.key_slot}</option>)}</select>
      <label htmlFor="binding-output">Maximum output tokens</label><input id="binding-output" type="number" min={256} max={Math.min(8192,current?.output_token_limit||8192)} value={output} onChange={e=>setOutput(Number(e.target.value))}/>
      <button disabled={!model||!slot||!Number.isInteger(output)||output<256||output>Math.min(8192,current?.output_token_limit||8192)} onClick={()=>void submit({model_id:model,key_slot:slot,max_output_tokens:output,timeout_seconds:90,request_id:crypto.randomUUID()})}>Register model binding</button>
    </fieldset>}
    <ul>{bindings.map(b=><li key={b.binding_id}><strong>{b.model_code}</strong> · {b.key_slot} · {b.is_enabled?'Registered':'Disabled'}
      <button disabled={busy||!b.is_enabled||!!pending} onClick={()=>reviewAccess(b.runtime_provider)}>Review access for {b.model_code}</button>
      <button disabled={busy||!b.is_enabled||!!pending} onClick={async()=>{setBusy(true);setError('');try{await client.disable(project,b.binding_id);setBindings(await client.list(project));await changed?.();}catch{setError('Revocation response unavailable. Reload or repeat the same revocation; no new grant is created.');}finally{setBusy(false);}}}>Disable {b.model_code}</button>
    </li>)}</ul>
  </section>;
}

import { useEffect, useState } from 'react';
import { ServiceError, transport } from './transport';
import {ProviderClient,decodeIntent,type ProviderFields as Fields,type Provider,type Catalogue,type ProviderIntent as Intent} from '../../../packages/client/src/providers.ts';
const client=new ProviderClient(transport);
const empty:Fields={provider_code:'',display_name:'',adapter_key:'',base_url:'',is_enabled:false};
const key=(scope:string)=>`skyra.code.provider-intent.v1.${scope}`;

/** Metadata only. Existing connection grants, API keys and model bindings are unchanged. */
export default function ProviderCatalogue(){
  const [data,setData]=useState<Catalogue|null>(null);
  const [form,setForm]=useState<Fields>(empty);
  const [editing,setEditing]=useState<Provider|null>(null);
  const [pending,setPending]=useState<Intent|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  const [journalBlocked,setJournalBlocked]=useState(false);
  async function load(){
    setBusy(true);setError('');
    try{
      const next=await client.list();
      const raw=localStorage.getItem(key(next.scope_id));
      let intent:Intent|null=null;
      if(raw){
        intent=decodeIntent(JSON.parse(raw));
      }
      setData(next);setPending(intent);setJournalBlocked(false);
      setForm(current=>({...current,adapter_key:current.adapter_key||next.adapters[0]?.key||''}));
    }catch(e){setError(e instanceof Error?e.message:'Cannot load providers.');setJournalBlocked(true);}
    finally{setBusy(false);}
  }
  useEffect(()=>{void load();},[]);
  useEffect(()=>{
    if(!data)return;
    function changed(event:StorageEvent){
      if(event.key!==key(data!.scope_id))return;
      try{setPending(event.newValue?decodeIntent(JSON.parse(event.newValue)):null);}
      catch{setJournalBlocked(true);setError('Another window changed the saved provider request. Reload to reconcile it.');}
    }
    addEventListener('storage',changed);return()=>removeEventListener('storage',changed);
  },[data?.scope_id]);
  async function submit(intent:Intent){
    if(!data || busy || journalBlocked)return;
    setBusy(true);setError('');setNotice('');
    if(!navigator.locks){setError('Safe provider saving requires Windows WebView2 with Web Locks support.');setBusy(false);return;}
    await navigator.locks.request(key(data.scope_id),async()=>{
    try{
      const saved=localStorage.getItem(key(data.scope_id));
      if(saved&&JSON.stringify(decodeIntent(JSON.parse(saved)))!==JSON.stringify(decodeIntent(intent))){
        setPending(decodeIntent(JSON.parse(saved)));setError('Another window has a pending provider request. Reconcile it first.');return;
      }
      // Persist the exact identity before sending. An uncertain outcome locks editing.
      localStorage.setItem(key(data.scope_id),JSON.stringify(intent));setPending(intent);
      await client.save(intent);
      localStorage.removeItem(key(data.scope_id));setPending(null);setEditing(null);
      setForm({...empty,adapter_key:data.adapters[0]?.key||''});
      setNotice('Provider request recorded. Existing coding connections are unchanged.');
      const next=await client.list();setData(next);
    }catch(e){
      if(e instanceof ServiceError && !e.uncertain){
        localStorage.removeItem(key(data.scope_id));setPending(null);
      }
      setError(e instanceof Error?e.message:'Could not save provider.');
    }finally{setBusy(false);}
    }).catch(()=>{setError('Provider request could not acquire safe storage. Reload to reconcile before retrying.');setJournalBlocked(true);setBusy(false);});
  }
  function save(event:React.FormEvent){
    event.preventDefault();if(pending||!data)return;
    try{
      const url=new URL(form.base_url);
      if(url.username||url.password||url.search||url.hash||/[?#\s\\]/.test(form.base_url)
        ||!['http:','https:'].includes(url.protocol)
        ||(url.protocol==='http:'&&!['localhost','127.0.0.1','[::1]'].includes(url.hostname)))
        throw new Error('Use HTTPS or local HTTP without credentials, query parameters or fragments.');
      void submit({path:editing?`/v1/model-providers/${editing.provider_id}/update`:'/v1/model-providers/create',
        body:{...form,display_name:form.display_name.trim(),request_id:crypto.randomUUID(),
          ...(editing?{expected_revision:editing.revision}:{})}});
    }catch(e){setError(e instanceof Error?e.message:'Invalid endpoint.');}
  }
  return <section className="provider-catalogue" aria-labelledby="providers-title">
    <h3 id="providers-title">Model provider catalogue</h3>
    <p className="muted">Save non-secret provider details here. Models, API keys and execution permissions remain separate; catalogue availability does not enable model calls.</p>
    {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
    <button type="button" disabled={busy} onClick={()=>void load()}>Reload providers</button>
    {pending&&<div role="status"><p>A saved request needs reconciliation. Retry uses its original identity and values.</p>
      <button type="button" disabled={busy||journalBlocked} onClick={()=>void submit(pending)}>Reconcile saved provider request</button></div>}
    {data&&<>
      <ul>{data.providers.map(p=><li key={p.provider_id}>
        <span className="provider-identity"><strong>{p.display_name}</strong><small>{p.provider_code}</small></span><span className="provider-availability">{p.is_enabled?'Available':'Disabled'}</span>
        <button type="button" disabled={busy||!!pending||journalBlocked} onClick={()=>{setEditing(p);setForm({provider_code:p.provider_code,display_name:p.display_name,adapter_key:p.adapter_key,base_url:p.base_url,is_enabled:p.is_enabled});setNotice('');}}>Edit {p.display_name}</button>
      </li>)}</ul>
      {!data.providers.length&&<p>No providers configured yet.</p>}
      <details className="provider-editor" open={!!editing||!!pending}><summary>{editing?'Edit provider details':'Add a provider'}</summary><form onSubmit={save}>
        <fieldset disabled={busy||!!pending||journalBlocked}>
          <legend>{editing?`Edit ${editing.display_name}`:'Add provider'}</legend>
          <label>Provider code<input required maxLength={64} pattern="[a-z][a-z0-9_]*" value={form.provider_code} onChange={e=>setForm({...form,provider_code:e.target.value})}/></label>
          <label>Display name<input required maxLength={120} value={form.display_name} onChange={e=>setForm({...form,display_name:e.target.value})}/></label>
          <label htmlFor="provider-protocol">Protocol</label><select id="provider-protocol" value={form.adapter_key} onChange={e=>setForm({...form,adapter_key:e.target.value})}>{data.adapters.map(a=><option key={a.key} value={a.key}>{a.label}</option>)}</select>
          <label>API base URL<input required type="url" maxLength={2048} value={form.base_url} onChange={e=>setForm({...form,base_url:e.target.value})}/></label>
          <label><input type="checkbox" checked={form.is_enabled} onChange={e=>setForm({...form,is_enabled:e.target.checked})}/> Available in catalogue</label>
          <button type="submit">{editing?'Save provider':'Add provider'}</button>
          {editing&&<button type="button" onClick={()=>{setEditing(null);setForm({...empty,adapter_key:data.adapters[0]?.key||''});}}>Cancel editing</button>}
        </fieldset>
      </form></details>
    </>}
  </section>;
}

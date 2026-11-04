import {useState} from 'react';
import type {Model} from '../../../packages/client/src/models';
import {observedProbeMs} from '../../../packages/client/src/models';
import {modelLabel} from './ModelPicker';
import {useModelVisibility} from './modelVisibilityStore';
export default function ModelVisibility({models,legacyCodes=[]}:{models:Model[];legacyCodes?:string[]}){
  const visibility=useModelVisibility(),[query,setQuery]=useState('');
  const rows=models.filter(model=>`${model.provider_name} ${model.model_code} ${model.display_name}`.toLowerCase().includes(query.trim().toLowerCase()));
  const providers=[...new Set(rows.map(model=>model.provider_id))];
  const legacyRows=legacyCodes.filter(code=>code.toLowerCase().includes(query.trim().toLowerCase()));
  const ids=[...models.map(model=>model.model_id),...legacyCodes.map(code=>'legacy:'+code)];
  const count=ids.filter(id=>visibility.shown(id)).length;
  return <section className="model-visibility" aria-labelledby="model-visibility-title">
    <h4 id="model-visibility-title">Models in chat dropdown</h4>
    <p className="muted">Check models to show them in chat. Changes apply immediately on this Windows device and do not grant project access. Untested models can be shown too.</p>
    {visibility.error&&<p role="alert">{visibility.error}</p>}
    <div className="model-visibility-tools"><label className="sr-only" htmlFor="model-visibility-search">Search available models</label><input id="model-visibility-search" type="search" placeholder="Search models or providers…" value={query} onChange={event=>setQuery(event.target.value)}/><span>{count} of {ids.length} shown</span></div>
    <div className="model-visibility-actions"><button type="button" disabled={!!visibility.error||!ids.length||count===ids.length} onClick={()=>visibility.update(Object.fromEntries(ids.map(id=>[id,true])))}>Show all models</button><button type="button" disabled={!!visibility.error||!count} onClick={()=>visibility.update(Object.fromEntries(ids.map(id=>[id,false])))}>Hide all models</button>{visibility.error&&<button type="button" onClick={()=>visibility.update({},true)}>Restore model visibility defaults</button>}</div>
    <div className="model-visibility-list">{providers.map(id=><fieldset key={id} disabled={!!visibility.error}><legend>{rows.find(model=>model.provider_id===id)!.provider_name}</legend>{rows.filter(model=>model.provider_id===id).map(model=>{
      const elapsed=observedProbeMs(model);
      return <label className="model-visibility-row" key={model.model_id}><input type="checkbox" aria-label={`Show ${model.provider_name} ${model.model_code} in chat dropdown`} checked={visibility.shown(model.model_id)} onChange={event=>visibility.update({[model.model_id]:event.target.checked})}/><span><strong>{modelLabel(model.model_code)}</strong>{modelLabel(model.model_code)!==model.model_code&&<small>{model.model_code}</small>}</span><small className="model-check-status">{elapsed!==null?`Response checked · ${(elapsed/1000).toFixed(2)}s`:model.probe_summary?.state==='valid_json_response'?'Response check expired':model.probe_summary?'Last check failed':'Not tested'}</small></label>;
    })}</fieldset>)}{legacyRows.length>0&&<fieldset disabled={!!visibility.error}><legend>Existing project models</legend>{legacyRows.map(code=><label className="model-visibility-row" key={code}><input type="checkbox" aria-label={`Show project model ${code} in chat dropdown`} checked={visibility.shown('legacy:'+code)} onChange={event=>visibility.update({['legacy:'+code]:event.target.checked})}/><span><strong>{modelLabel(code)}</strong><small>Existing project connection</small></span></label>)}</fieldset>}</div>
    {!rows.length&&!legacyRows.length&&<p className="muted">{ids.length?'No matching models.':'No saved coding models available.'}</p>}
  </section>;
}

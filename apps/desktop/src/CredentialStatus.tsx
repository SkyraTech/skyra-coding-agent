import {useEffect,useState} from 'react';
import {transport} from './transport';
type Status={provider_code:string;key_slot:string;is_enabled:boolean;protection_scheme:string};
export default function CredentialStatus(){
  const [rows,setRows]=useState<Status[]>([]),[error,setError]=useState('');
  const [loaded,setLoaded]=useState(false);
  useEffect(()=>{let active=true;
    void transport.get('/v1/provider-credentials').then(raw=>{
      const data=raw as {schema_version:number;credentials:Status[]};
      if(data?.schema_version!==1||!Array.isArray(data.credentials)||data.credentials.length>3200||data.credentials.some(c=>
        typeof c.provider_code!=='string'||typeof c.key_slot!=='string'||typeof c.is_enabled!=='boolean'||c.protection_scheme!=='windows_dpapi_v1'))throw new Error('Invalid credential status response.');
      if(active){setRows(data.credentials.map(c=>({provider_code:c.provider_code,key_slot:c.key_slot,is_enabled:c.is_enabled,protection_scheme:c.protection_scheme})));setLoaded(true);}
    }).catch(()=>{if(active)setError('Protected key status is unavailable.');});
    return()=>{active=false;};
  },[]);
  return <section className="credential-status" aria-labelledby="credential-status-title"><h3 id="credential-status-title">Protected provider keys</h3>
    <p className="muted">Keys are encrypted for your Windows account. Secret values are never displayed here.</p>
    {error?<p role="status">{error}</p>:!loaded?<p role="status">Loading protected key status…</p>:rows.length?<ul>{rows.map(c=><li key={c.provider_code+':'+c.key_slot}>{c.provider_code} · {c.key_slot} · {c.is_enabled?'Stored and enabled':'Disabled'} · Windows encrypted</li>)}</ul>:<p>No imported keys.</p>}
  </section>;
}

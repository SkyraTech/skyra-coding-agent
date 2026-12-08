import {useEffect,useState} from 'react';
import {transport} from './transport';

/** Local health and device connectivity are separate from provider availability. */
export default function ConnectionStatus({configured}:{configured:boolean}){
 const [state,setState]=useState<'checking'|'available'|'unavailable'>('checking');
 const [online,setOnline]=useState(navigator.onLine);
 useEffect(()=>{
  let live=true,timer:ReturnType<typeof setTimeout>;
  async function probe(){
   try{const result=await transport.get('/v1/health') as {status?:unknown};if(live)setState((result?.status==='ready'||result?.status==='ok')?'available':'unavailable');}
   catch{if(live)setState('unavailable');}
   if(live)timer=setTimeout(probe,15000);
  }
  if(configured)void probe();
  return()=>{live=false;clearTimeout(timer);};
 },[configured]);
 useEffect(()=>{const changed=()=>setOnline(navigator.onLine);window.addEventListener('online',changed);window.addEventListener('offline',changed);return()=>{window.removeEventListener('online',changed);window.removeEventListener('offline',changed);};},[]);
 const label=!configured?'Connection not configured':state==='available'?'Local service available':state==='checking'?'Checking local service…':'Local service unavailable';
 return <span aria-label="Connection status" title="Local service health does not confirm model-provider availability.">{label}{!online?' · device network offline':''}</span>;
}

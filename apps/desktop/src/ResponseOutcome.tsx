import {useEffect,useRef,useState} from 'react';
import type {ResponseState} from './responseHistory';
import {execution,executionNotice,type ExecutionScope} from './chatExecution';
import {transport} from './transport';

export default function ResponseOutcome({value,scope,refresh}:{value:ResponseState;scope:ExecutionScope;refresh:(id:number)=>void}){
 const gate=useRef(false),alive=useRef(true);
 const [busy,setBusy]=useState(false),[error,setError]=useState('');
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 const uncertain=value.state==='generating'&&value.scheduling==='unobserved';
 async function stop(){
  if(gate.current)return;gate.current=true;setBusy(true);setError('');
  try{await execution(transport,scope,value.turn_id,'stop');if(alive.current)refresh(value.message_id);}
  catch{if(alive.current)setError('Could not confirm Stop. Check the local service and try again.');}
  finally{gate.current=false;if(alive.current)setBusy(false);}
 }
 if(!uncertain&&!['failed','interrupted'].includes(value.state))return null;
 const title=uncertain?'Response needs attention':value.state==='failed'?'Response failed':'Response stopped';
 return <div className="response-outcome" role="note" aria-label={title}><strong>{title}</strong><p>{uncertain?'The current service cannot confirm this earlier execution. It will not send the request again. A provider request may still be in flight.':executionNotice(value.state,value.failure)}</p>{uncertain&&<button disabled={busy} onClick={()=>void stop()}>Stop this response</button>}{error&&<p role="alert">{error}</p>}</div>;
}

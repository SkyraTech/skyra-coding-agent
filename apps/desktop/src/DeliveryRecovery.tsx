import {useEffect,useLayoutEffect,useRef,useState} from 'react';
import {DeliveryRecoveryClient,checkedRecoveryIntent,type RecoveryIntent,type RecoveryReview} from '../../../packages/client/src/deliveryRecovery.ts';
import type {DeliveryReceipt} from '../../../packages/client/src/proposalDelivery.ts';
import {transport} from './transport';
const client=new DeliveryRecoveryClient(transport);
export default function DeliveryRecovery({project,chat,proposal,path,receipt,disabled,layout,observed}:{project:string;chat:string;proposal:string;path:string;receipt:DeliveryReceipt;disabled:boolean;layout:()=>void;observed:(value:DeliveryReceipt)=>void}){
 const key=`skyra.code.recovery-intent.v1.${chat}.${proposal}`;
 const [review,setReview]=useState<RecoveryReview|null>(null),[pending,setPending]=useState<RecoveryIntent|null>(null),[ack,setAck]=useState(false),[busy,setBusy]=useState(false),[blocked,setBlocked]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const alive=useRef(true),gate=useRef(false);
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 useLayoutEffect(()=>layout(),[layout,review,pending,ack,busy,error,notice]);
 async function action(operation:()=>Promise<void>){if(disabled||gate.current)return;gate.current=true;setBusy(true);setError('');setNotice('');try{await operation();}catch{if(alive.current)setError('Recovery was not confirmed. Check the saved observation before recording another.');}finally{gate.current=false;if(alive.current)setBusy(false);}}
 function accept(value:DeliveryReceipt){if(!alive.current)return;localStorage.removeItem(key);observed(value);}
 async function inspect(){const result=await client.review(project,chat,proposal);if(!alive.current)return;if(result.receipt)accept(result.receipt);else{if(result.plan&&(result.plan.task_id!==receipt.task_id||result.plan.run_id!==receipt.run_id||result.plan.path!==path))throw new Error('Recovery scope changed.');setReview(result);setAck(false);}}
 useEffect(()=>{try{const raw=localStorage.getItem(key);if(raw)setPending(checkedRecoveryIntent(JSON.parse(raw),chat,proposal));}catch{setBlocked(true);setError('The saved recovery intent is unreadable and was preserved. Check the existing observation.');}},[key]);
 useEffect(()=>{
  const sync=(event:StorageEvent)=>{if(event.key!==key&&event.key!==null)return;try{const raw=localStorage.getItem(key);setPending(raw?checkedRecoveryIntent(JSON.parse(raw),chat,proposal):null);setReview(null);setAck(false);}catch{setBlocked(true);setError('Another window changed the saved recovery intent. It was preserved.');}};
  addEventListener('storage',sync);return()=>removeEventListener('storage',sync);
 },[key,chat,proposal]);
 async function confirm(){
  if(!review?.available||!review.sha256||!ack||pending||blocked)return;
  const raw=localStorage.getItem(key);if(raw!==null){try{setPending(checkedRecoveryIntent(JSON.parse(raw),chat,proposal));setReview(null);setAck(false);}catch{setBlocked(true);setError('The existing saved recovery intent was preserved.');}return;}
  const intent:RecoveryIntent={version:1,chat,proposal,request_id:crypto.randomUUID().replaceAll('-',''),review_sha256:review.sha256};
  checkedRecoveryIntent(intent,chat,proposal);localStorage.setItem(key,JSON.stringify(intent));setPending(intent);accept(await client.confirm(intent,receipt));
 }
 async function recover(withdraw=false){if(!pending)return;const result=await client.intent(pending,receipt,withdraw);if(!alive.current)return;if(result.receipt)accept(result.receipt);else if(result.withdrawn){localStorage.removeItem(key);setPending(null);setReview(null);setAck(false);setNotice('Recovery intent withdrawn. No source files were changed.');}else setNotice('No accepted recovery was found. Retry the same observation or withdraw it.');}
 const reasons:Record<string,string>={attempt_not_settled:'The source attempt is not settled yet. Let the host finish or recover its expired lease before reviewing recovery.',source_diverged:'Selected source files differ from the recorded tested version and baseline. Review those file changes before resolving the attempt.',evidence_unavailable:'The saved test evidence, journal or backup could not be verified. Recovery remains blocked.'};
 return <section aria-label="Delivery recovery">
  {!review&&!pending&&!blocked&&<button type="button" disabled={busy||disabled} onClick={()=>void action(inspect)}>Inspect delivery recovery</button>}
  {blocked&&<button type="button" disabled={busy||disabled} onClick={()=>void action(inspect)}>Check existing recovery</button>}
  {review&&!review.available&&<><p>{Object.hasOwn(reasons,review.reason)?reasons[review.reason]:'Recovery needs reconciliation.'}</p><button type="button" disabled={busy||disabled} onClick={()=>void action(inspect)}>Inspect recovery again</button></>}
  {review?.available&&!pending&&!blocked&&<>
   <p><strong>{review.plan?.classification==='tested_version'?'Source matches the tested version':'Source matches the recorded baseline'}</strong></p><p><code>{review.plan?.path}</code></p>
   <p>{review.plan?.journal_available?'The journal and original backup match this approved attempt.':'No verified journal or backup is available; selected source files match the baseline.'}</p>
   <p>The original attempt remains recorded as {review.plan?.attempt_state.replaceAll('_',' ')}. Recording this observation does not write, restore or retry project files.</p>
   <label><input type="checkbox" disabled={busy||disabled} checked={ack} onChange={e=>setAck(e.target.checked)}/> Record this verified recovery observation</label>
   <button type="button" disabled={busy||disabled||!ack} onClick={()=>void action(confirm)}>Confirm recovery observation</button>
  </>}
  {pending&&<><p>Recovery confirmation is pending. No source write was requested by this observation.</p>
   <button type="button" disabled={busy||disabled} onClick={()=>void action(()=>recover())}>Check saved recovery</button>
   <button type="button" disabled={busy||disabled} onClick={()=>void action(async()=>{if(pending)accept(await client.confirm(pending,receipt));})}>Retry same recovery observation</button>
   <button type="button" disabled={busy||disabled} onClick={()=>void action(()=>recover(true))}>Withdraw recovery intent</button>
  </>}
  {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
 </section>;
}

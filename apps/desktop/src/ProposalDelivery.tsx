import {useEffect,useLayoutEffect,useRef,useState} from 'react';
import {ProposalDeliveryClient,checkedDeliveryIntent,type DeliveryIntent,type DeliveryReceipt,type DeliveryReview} from '../../../packages/client/src/proposalDelivery.ts';
import {transport} from './transport';
import DeliveryRecovery from './DeliveryRecovery';
import {checkedRecoveryIntent} from '../../../packages/client/src/deliveryRecovery.ts';
const client=new ProposalDeliveryClient(transport);
export default function ProposalDelivery({project,chat,proposal,path,run,requested,disabled,layout,changed}:{project:string;chat:string;proposal:string;path:string;run:string;requested:boolean;disabled:boolean;layout:()=>void;changed:()=>void}){
 const key=`skyra.code.source-intent.v1.${chat}.${proposal}`;
 const [review,setReview]=useState<DeliveryReview|null>(null),[receipt,setReceipt]=useState<DeliveryReceipt|null>(null),[pending,setPending]=useState<DeliveryIntent|null>(null);
 const [busy,setBusy]=useState(false),[consent,setConsent]=useState(false),[blocked,setBlocked]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const gate=useRef(false),alive=useRef(true),current=useRef<DeliveryReceipt|null>(null);
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 useLayoutEffect(()=>layout(),[layout,review,receipt,pending,busy,error,notice]);
 function observe(value:DeliveryReceipt){
  if(value.run_id!==run||value.written.some(p=>p!==path)||current.current&&(current.current.task_id!==value.task_id||current.current.request_id!==value.request_id))throw new Error('Delivery target changed.');
  const previous=current.current;current.current=value;setReceipt(value);setReview(null);setPending(null);setBlocked(false);localStorage.removeItem(key);
  if(value.recovery){
   const recoveryKey=`skyra.code.recovery-intent.v1.${chat}.${proposal}`;
   try{const raw=localStorage.getItem(recoveryKey);if(raw){const intent=checkedRecoveryIntent(JSON.parse(raw),chat,proposal);if(intent.request_id===value.recovery.request_id)localStorage.removeItem(recoveryKey);}}catch{/* Preserve unreadable recovery data. */}
  }
  if(!previous||previous.state!==value.state||previous.source_current!==value.source_current)changed();
 }
 async function action(operation:()=>Promise<void>){if(disabled||gate.current)return;gate.current=true;setBusy(true);setError('');setNotice('');try{await operation();}catch{if(alive.current)setError('Source delivery was not confirmed. Check its saved status before trying again.');}finally{gate.current=false;if(alive.current)setBusy(false);}}
 async function refresh(){const result=await client.review(project,chat,proposal);if(!alive.current)return;if(result.receipt)observe(result.receipt);else{if(result.plan?.path!==path||result.plan.run_id!==run)throw new Error('Delivery review target changed.');setReview(result);setConsent(false);}}
 useEffect(()=>{
  try{const raw=localStorage.getItem(key);if(raw)setPending(checkedDeliveryIntent(JSON.parse(raw),chat,proposal));}
  catch{setBlocked(true);setError('The saved source approval is unreadable and was preserved. Check existing delivery before creating another.');}
  if(requested)void action(refresh);
 },[key,requested]);
 useEffect(()=>{
  const sync=(event:StorageEvent)=>{if(event.key!==key&&event.key!==null)return;try{const raw=localStorage.getItem(key);setPending(raw?checkedDeliveryIntent(JSON.parse(raw),chat,proposal):null);setReview(null);setConsent(false);}catch{setBlocked(true);setError('Another window changed the saved source approval. It was preserved.');}};
  addEventListener('storage',sync);return()=>removeEventListener('storage',sync);
 },[key,chat,proposal]);
 useEffect(()=>{
  if(!receipt||receipt.outcome!=='pending'||busy)return;
  let active=true;const timer=setTimeout(()=>{if(gate.current)return;void client.review(project,chat,proposal).then(result=>{if(!active||!alive.current)return;if(!result.receipt)throw new Error('Delivery receipt missing.');observe(result.receipt);}).catch(()=>{if(active&&alive.current)setError('Delivery status is unavailable. The host may still be working; refresh to reconnect.');});},2000);
  return()=>{active=false;clearTimeout(timer);};
 },[receipt,busy,project,chat,proposal]);
 async function confirm(){
  if(!review?.sha256||!review.available||!consent||pending||blocked)return;
  const raw=localStorage.getItem(key);
  if(raw!==null){try{setPending(checkedDeliveryIntent(JSON.parse(raw),chat,proposal));setReview(null);setConsent(false);}catch{setBlocked(true);setError('The existing saved source approval was preserved for recovery.');}return;}
  const intent:DeliveryIntent={version:1,chat,proposal,request_id:crypto.randomUUID().replaceAll('-',''),review_sha256:review.sha256};
  checkedDeliveryIntent(intent,chat,proposal);localStorage.setItem(key,JSON.stringify(intent));setPending(intent);
  const result=await client.confirm(intent);if(alive.current)observe(result);
 }
 async function recover(withdraw=false){if(!pending)return;const result=await client.intent(pending,withdraw);if(!alive.current)return;if(result.receipt)observe(result.receipt);else if(result.withdrawn){localStorage.removeItem(key);setPending(null);setReview(null);setConsent(false);setNotice('Source approval withdrawn before admission.');}else setNotice('No accepted source approval was found. Retry the same saved approval or withdraw it.');}
 return <section aria-label="Project-file delivery" className="proposal-verification">
  {!receipt&&!review&&!pending&&!blocked&&<button type="button" disabled={busy||disabled} onClick={()=>void action(refresh)}>Review project-file delivery</button>}
  {blocked&&!receipt&&<button type="button" disabled={busy||disabled} onClick={()=>void action(refresh)}>Check existing delivery</button>}
  {review?.available&&!pending&&!receipt&&!blocked&&<>
   <p><strong>Deliver the verified change to your project</strong></p><p><code>{review.plan?.path}</code></p>
   <p>This writes the exact tested file to the selected project folder. Current source must still match the reviewed baseline. An original-file backup and delivery receipt are retained.</p>
   {review.plan?.grants_source_write&&<p>This approval also grants write access to the registered project-source target. Your permission mode stays unchanged.</p>}
   <p>{review.plan?.permission_mode==='ask'?'Ask mode requires a separate approval for the queued source-write action.':'The background worker can deliver after this approval.'}</p>
   <label><input type="checkbox" checked={consent} disabled={busy||disabled} onChange={e=>setConsent(e.target.checked)}/> Allow this verified change to update my project file</label>
   <button type="button" disabled={busy||disabled||!consent} onClick={()=>void action(confirm)}>Approve project-file delivery</button>
  </>}
  {pending&&!receipt&&<><p>Source approval confirmation is pending. Do not create another delivery.</p>
   <button type="button" disabled={busy||disabled} onClick={()=>void action(()=>recover())}>Check saved source approval</button>
   <button type="button" disabled={busy||disabled} onClick={()=>void action(async()=>{const value=await client.confirm(pending);if(alive.current)observe(value);})}>Retry same source approval</button>
   <button type="button" disabled={busy||disabled} onClick={()=>void action(()=>recover(true))}>Withdraw source approval</button>
  </>}
  {receipt&&<>
   <p><strong>{receipt.recovery?(receipt.recovery.classification==='tested_version'?'Tested source verified during recovery':'Baseline source verified during recovery'):receipt.outcome==='delivered'?'Project-file delivery recorded':receipt.outcome==='reconciliation_required'?'Source delivery needs reconciliation':receipt.outcome==='cancelled'?'Source delivery cancelled':receipt.state==='cancellation_requested'?'Source cancellation requested':`Source delivery: ${receipt.state.replaceAll('_',' ')}`}</strong></p>
   {receipt.outcome==='delivered'&&<><p><code>{receipt.written[0]}</code></p><p>{receipt.source_current?'The delivered file still matches the tested version.':'The delivery receipt is retained, but the file has changed since delivery.'}</p></>}
   {receipt.recovery&&<><p>The original attempt remains {receipt.state.replaceAll('_',' ')}. Recovery recorded a verified observation and did not write project files.</p>{!receipt.recovery.current_matches&&<p>Selected source files have changed since that recovery observation.</p>}</>}
   {receipt.outcome==='not_applied'&&<p>The baseline was verified during recovery. This is not a completed delivery.</p>}
   {receipt.outcome==='reconciliation_required'&&<><p>A source effect may be partial or unconfirmed. No automatic retry or rollback will run.</p><DeliveryRecovery project={project} chat={chat} proposal={proposal} path={path} receipt={receipt} disabled={disabled} layout={layout} observed={observe}/></>}
   {receipt.approval_id&&<button type="button" disabled={busy||disabled} onClick={()=>void action(async()=>{const value=await client.control(receipt,true);if(alive.current)observe(value);})}>Approve queued source write</button>}
   {receipt.outcome==='pending'&&receipt.state!=='cancellation_requested'&&<button type="button" disabled={busy||disabled} onClick={()=>void action(async()=>{const value=await client.control(receipt);if(alive.current)observe(value);})}>Cancel source delivery</button>}
   <button type="button" disabled={busy||disabled} onClick={()=>void action(refresh)}>Refresh delivery receipt</button>
   <p>Delivery does not stage, commit, push or deploy. Overall project acceptance remains separate.</p>
  </>}
  {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
 </section>;
}

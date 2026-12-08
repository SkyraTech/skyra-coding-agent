import {useEffect,useLayoutEffect,useRef,useState} from 'react';
import {ProposalVerificationClient,checkedIntent,type VerificationIntent,type VerificationReceipt,type VerificationReview} from '../../../packages/client/src/proposalVerification.ts';
import {transport} from './transport';
import ProposalDelivery from './ProposalDelivery';
const client=new ProposalVerificationClient(transport);
const terminal=new Set(['completed','failed','cancelled','budget_limited','paused','blocked']);

/** Observation belongs to the view; an accepted snapshot workflow belongs to the host. */
export default function ProposalVerification({project,chat,proposal,path,approved,disabled,layout}:{project:string;chat:string;proposal:string;path:string;approved:boolean;disabled:boolean;layout:()=>void}){
 const key=`skyra.code.change-intent.v1.${chat}.${proposal}`;
 const [review,setReview]=useState<VerificationReview|null>(null),[receipt,setReceipt]=useState<VerificationReceipt|null>(null);
 const [pending,setPending]=useState<VerificationIntent|null>(null),[error,setError]=useState(''),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false),[consent,setConsent]=useState(false);
 const [blocked,setBlocked]=useState(false);
 const alive=useRef(true),gate=useRef(false),current=useRef<VerificationReceipt|null>(null);
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 useLayoutEffect(()=>layout(),[layout,review,receipt,pending,error,notice,busy]);
 function observe(next:VerificationReceipt){
  const prior=current.current;
  if(prior&&(prior.run_id!==next.run_id||prior.assignment_id!==next.assignment_id||prior.request_id!==next.request_id))throw new Error('Verification identity changed.');
  current.current=next;setReceipt(next);setReview(null);setPending(null);setBlocked(false);localStorage.removeItem(key);
 }
 async function action(operation:()=>Promise<void>){
  if(gate.current||disabled)return;gate.current=true;setBusy(true);setError('');setNotice('');
  try{await operation();}catch{if(alive.current)setError('The operation was not confirmed. Refresh status or recover the saved approval before trying again.');}
  finally{gate.current=false;if(alive.current)setBusy(false);}
 }
 async function refresh(){
  const value=await client.review(project,chat,proposal);if(!alive.current)return;
  if(value.plan&&value.plan.path!==path)throw new Error('Reviewed path changed.');
  if(value.receipt)observe(value.receipt);else{setReview(value);setConsent(false);}
 }
 useEffect(()=>{
  let raw:string|null=null;
  try{raw=localStorage.getItem(key);if(raw)setPending(checkedIntent(JSON.parse(raw),chat,proposal));}
  catch{setBlocked(true);setError('Saved approval is unreadable. It was preserved; do not create another approval until it is recovered.');return;}
  if(approved)void action(refresh);
 },[key,approved]);
 useEffect(()=>{
  const sync=(event:StorageEvent)=>{
   if(event.key!==key&&event.key!==null)return;
   try{const raw=localStorage.getItem(key);setPending(raw?checkedIntent(JSON.parse(raw),chat,proposal):null);setReview(null);setConsent(false);}
   catch{setBlocked(true);setError('Another window changed the saved approval. It was preserved for recovery.');}
  };
  addEventListener('storage',sync);return()=>removeEventListener('storage',sync);
 },[key,chat,proposal]);
 useEffect(()=>{
  if(!receipt||terminal.has(receipt.state)||busy)return;
  let active=true;const timer=setTimeout(()=>{
   if(gate.current||!active)return;
   void client.review(project,chat,proposal).then(value=>{if(active&&alive.current){if(!value.receipt)throw new Error('Verification receipt disappeared.');observe(value.receipt);setError('');}}).catch(()=>{if(active&&alive.current)setError('Live status is unavailable. The host may still be working; refresh to reconnect.');});
  },2000);
  return()=>{active=false;clearTimeout(timer);};
 },[receipt,chat,proposal,project,busy]);
 async function confirm(){
  if(!review?.available||!review.sha256||!consent||pending||blocked)return;
  const stored=localStorage.getItem(key);
  if(stored!==null){
   try{setPending(checkedIntent(JSON.parse(stored),chat,proposal));setReview(null);setConsent(false);setNotice('An approval is already pending. Check its status.');}
   catch{setBlocked(true);setError('The existing saved approval is unreadable and was preserved.');}
   return;
  }
  const intent:VerificationIntent={version:1,chat,proposal,request_id:crypto.randomUUID().replaceAll('-',''),review_sha256:review.sha256};
  checkedIntent(intent,chat,proposal);localStorage.setItem(key,JSON.stringify(intent));setPending(intent);
  const result=await client.confirm(intent);if(alive.current)observe(result);
 }
 async function recover(){if(!pending)return;const result=await client.request(pending);if(!alive.current)return;if(result.receipt)observe(result.receipt);else if(result.withdrawn){localStorage.removeItem(key);setPending(null);setReview(null);setNotice('The saved approval was withdrawn. No verification was queued by it.');}else setNotice('No accepted approval was found. Retry the same saved approval or withdraw it.');}
 async function withdraw(){if(!pending)return;const result=await client.withdraw(pending);if(!alive.current)return;if(result.receipt)observe(result.receipt);else if(result.withdrawn){localStorage.removeItem(key);setPending(null);setReview(null);setConsent(false);setNotice('Approval withdrawn before admission.');}}
 async function retry(){if(!pending)return;const result=await client.confirm(pending);if(alive.current)observe(result);}
 async function control(value:'pause'|'resume'|'cancel'){if(!receipt)return;const result=await client.control(receipt,value);if(alive.current)observe(result);}
 const unavailable:Record<string,string>={execution_unavailable:'A trusted execution runtime and background worker must be configured for this project.',project_read_only:'This project is read-only. Review its execution permissions in Settings.',workspace_selection_required:'This change needs one matching registered workspace with protected tests. Review project execution in Settings.'};
 const success=!!receipt&&receipt.state==='completed'&&receipt.integrity_confirmed;
 return <section aria-label="Change verification" className="proposal-verification">
  {!review&&!receipt&&!pending&&<button type="button" disabled={busy||disabled||blocked} onClick={()=>void action(refresh)}>Review verification</button>}
  {blocked&&!receipt&&<button type="button" disabled={busy||disabled} onClick={()=>void action(async()=>{const value=await client.review(project,chat,proposal);if(!alive.current)return;if(value.receipt)observe(value.receipt);else setNotice('No accepted verification was found. The unreadable approval was preserved for recovery.');})}>Check existing verification</button>}
  {review&&!review.available&&<p>{Object.hasOwn(unavailable,review.reason)?unavailable[review.reason]:'Verification needs reconciliation.'}</p>}
  {review?.available&&!pending&&!receipt&&!blocked&&<>
   <p><strong>Verify this change in the registered snapshot</strong></p>
   <p><code>{review.plan?.path}</code></p>
   <p>Run the existing tests, apply the reviewed replacement in the private snapshot, rerun the protected tests and record its diff. Your project files will stay unchanged.</p>
   {review.plan?.snapshot_kind==='private_revision'&&<p>This revision starts from a fresh copy of the unchanged project source. Earlier snapshots and their results will be preserved.</p>}
   <p>{review.plan?.protected_test_count} protected test {review.plan?.protected_test_count===1?'file':'files'} · {review.plan?.permission_mode==='ask'?'Ask for step approvals':'Full project execution permissions'}</p>
   <p>Time limit: {Math.ceil((review.plan?.deadline_seconds||60)/60)} minutes.</p>
   <label><input type="checkbox" checked={consent} disabled={busy||disabled} onChange={e=>setConsent(e.target.checked)}/> Allow native verification using this Windows account’s access</label>
   <button type="button" disabled={!consent||busy||disabled} onClick={()=>void action(confirm)}>Approve and queue verification</button>
  </>}
  {pending&&!receipt&&<>
   <p>Approval confirmation is pending. Do not submit another approval.</p>
   <button type="button" disabled={busy||disabled} onClick={()=>void action(recover)}>Check saved approval</button>
   <button type="button" disabled={busy||disabled} onClick={()=>void action(retry)}>Retry same approval</button>
   <button type="button" disabled={busy||disabled} onClick={()=>void action(withdraw)}>Withdraw pending approval</button>
  </>}
  {receipt&&<>
   <p><strong>{success?'Snapshot verification passed':!receipt.integrity_confirmed?'Verification needs reconciliation':receipt.control==='cancel'?'Cancellation requested':receipt.control==='pause'?'Pause requested':`Verification: ${receipt.state.replaceAll('_',' ')}`}</strong></p>
   <p>{receipt.position} of 4 steps recorded. {receipt.source_delivery==='not_requested'?'Project files have not been updated by this workflow.':receipt.source_delivery==='delivered'?'Project-file delivery is recorded separately below.':'Project-file delivery has a separate status below.'}</p>
   {receipt.checks.map(check=><p key={check.phase}>{check.phase==='before'?'Before change':'After change'}: {check.passed?'passed':'not passed'}{check.exit_code!==null?` · exit ${check.exit_code}`:''}{!check.cleanup_confirmed?' · cleanup unconfirmed':''}</p>)}
   {receipt.checks.some(check=>check.diagnostics?.available&&!check.passed)&&<details><summary>Reported test diagnostics</summary>
    <p>Bounded locations reported by test output. These are not a confirmed root cause; assertion values and raw logs are withheld.</p>
    {receipt.checks.filter(check=>check.diagnostics?.available&&!check.passed).map(check=><div key={check.phase}>
     <p>{check.phase==='before'?'Before change':'After change'}{check.diagnostics!.categories.length?` · ${check.diagnostics!.categories.join(', ').replaceAll('_',' ')}`:''}</p>
     {check.diagnostics!.locations.map((location,index)=><p key={index}><code>{location.path}:{location.line}{location.code?` · ${location.code}`:''}</code></p>)}
     {!check.diagnostics!.locations.length&&<p>No supported source locations were extracted.</p>}
     {check.diagnostics!.limited&&<p>Diagnostic coverage is limited.</p>}
    </div>)}
   </details>}
   {receipt.approval&&receipt.integrity_confirmed&&<button type="button" disabled={busy||disabled} onClick={()=>void action(async()=>{const result=await client.approve(receipt);if(alive.current)observe(result);})}>{receipt.approval.action==='write'?'Approve snapshot edit':receipt.approval.action==='execute'?'Approve test step':'Approve verification step'}</button>}
   {!['completed','failed','cancelled','budget_limited'].includes(receipt.state)&&<>
    <button type="button" disabled={busy||disabled||!!receipt.control} onClick={()=>void action(()=>control(receipt.state==='paused'?'resume':'pause'))}>{receipt.state==='paused'?'Resume verification':'Pause verification'}</button>
    <button type="button" disabled={busy||disabled||receipt.control==='cancel'} onClick={()=>void action(()=>control('cancel'))}>Stop verification</button>
   </>}
   <button type="button" disabled={busy||disabled} onClick={()=>void action(refresh)}>Refresh verification</button>
   {success&&<p>{receipt.source_delivery==='not_requested'?'Source delivery requires a separate review. ':''}This result does not confirm the overall project goal.</p>}
   {(success||receipt.source_delivery!=='not_requested')&&<>
    <ProposalDelivery project={project} chat={chat} proposal={proposal} path={path} run={receipt.run_id} requested={receipt.source_delivery!=='not_requested'} disabled={disabled} layout={layout} changed={()=>void action(refresh)}/>
   </>}
  </>}
  {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
 </section>;
}

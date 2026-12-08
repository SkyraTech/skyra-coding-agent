import {useEffect,useRef,useState} from 'react';
import {GoalClient,checkedGoalIntent,type GoalIntent,type GoalPlan,type GoalRun} from '../../../packages/client/src/goals.ts';
import {transport} from './transport';
const client=new GoalClient(transport);
const labels:Record<string,string>={ready_to_continue:'Ready to continue',running:'Investigating',paused:'Paused',blocked:'Needs review',stopped:'Stopped',budget_limited:'Allowance reached',findings_ready:'Findings ready',waiting_change_review:'Change review needed',waiting_plan_review:'Plan review needed',owner_accepted:'Owner accepted'};
const proofLabels:Record<string,string>={unavailable:'Verification unavailable',not_requested:'Verification not requested',pending:'Verification pending',passed:'Snapshot checks passed',failed:'Verification did not complete successfully',unconfirmed:'Verification integrity unconfirmed'};
const deliveryLabels:Record<string,string>={not_requested:'Project files not delivered',pending:'Source delivery pending',delivered:'Source delivery recorded',cancelled:'Source delivery cancelled',reconciliation_required:'Source effect needs reconciliation',not_applied:'Baseline recovery recorded; change not delivered'};
export default function GoalWorkspace({project,chat,stamp,modelKey,prepareProvider,changed,activity}:{project:string;chat:string;stamp:number;modelKey:string;prepareProvider:()=>Promise<string>;changed:()=>void;activity:(active:boolean)=>void}){
 const key=`skyra.code.goal-intent.v1.${project}.${chat}`;
 const [plans,setPlans]=useState<GoalPlan[]>([]),[runs,setRuns]=useState<GoalRun[]>([]),[limited,setLimited]=useState(false);
 const [review,setReview]=useState<{goal:string;provider:string;sha256:string;objective:string;model:string}|null>(null);
 const [failure,setFailure]=useState<{run:string;sha256:string;maximum_model_calls:number}|null>(null);
 const [nativeReview,setNativeReview]=useState<{run:string;sha256:string;profile:string;maximum_proposals:number;deadline:number}|null>(null);
 const [policyReview,setPolicyReview]=useState<{run:string;sha256:string;maximum_model_calls:number;model:string;deadline:number}|null>(null);
 const [outcome,setOutcome]=useState<{run:string;sha256:string;criteria:{id:string;description:string}[]}|null>(null),[criteria,setCriteria]=useState<string[]>([]);
 const [pending,setPending]=useState<GoalIntent|null>(null),[consent,setConsent]=useState(false),[busy,setBusy]=useState(false),[blocked,setBlocked]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const alive=useRef(true),gate=useRef(false),signature=useRef(''),changeRef=useRef(changed),modelRef=useRef(modelKey);
 changeRef.current=changed;modelRef.current=modelKey;
 const activityRef=useRef(activity);activityRef.current=activity;
 useEffect(()=>{activityRef.current(blocked||!!pending||runs.some(run=>['running','ready_to_continue'].includes(run.state)||run.reason==='dispatch_unobserved'));},[runs,pending,blocked]);
 useEffect(()=>()=>activityRef.current(false),[]);
 const ticket=useRef(0),known=useRef<GoalRun[]>([]);
 const section=useRef<HTMLElement>(null);
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 function readIntent(){const raw=localStorage.getItem(key);return raw===null?null:checkedGoalIntent(JSON.parse(raw),project,chat);}
 async function refresh(){
  const request=++ticket.current,result=await client.list(project,chat,known.current);if(!alive.current||request!==ticket.current)return;
  const next=JSON.stringify(result.runs);
  if(signature.current&&signature.current!==next)changeRef.current();
  signature.current=next;known.current=result.runs;setPlans(result.plans);setRuns(result.runs);setLimited(result.limited);
 }
 async function action(operation:()=>Promise<void>){if(gate.current)return;gate.current=true;setBusy(true);setError('');setNotice('');try{await operation();}catch{if(alive.current)setError('Goal operation was not confirmed. Check saved status; work may still be running.');}finally{gate.current=false;if(alive.current)setBusy(false);}}
 useEffect(()=>{
  const sync=()=>{try{setPending(readIntent());setBlocked(false);setReview(null);setPolicyReview(null);setNativeReview(null);setFailure(null);setOutcome(null);setCriteria([]);setConsent(false);}catch{setBlocked(true);setError('Saved goal request is unreadable and was preserved. Resolve it before starting another goal.');}};
  sync();const storage=(event:StorageEvent)=>{if(event.key===key||event.key===null)sync();};
  addEventListener('storage',storage);return()=>removeEventListener('storage',storage);
 },[key]);
 useEffect(()=>{setReview(null);setPolicyReview(null);setNativeReview(null);setFailure(null);setOutcome(null);setCriteria([]);setConsent(false);},[modelKey]);
 useEffect(()=>{void refresh().catch(()=>{if(alive.current&&(signature.current||pending))setError('Goal status is unavailable. The host may still be working.');});},[stamp,key]);
 useEffect(()=>{
  if(!runs.some(run=>['running','ready_to_continue'].includes(run.state)||run.state==='waiting_change_review'&&(run.failure_policy?.state==='enabled'||run.verification_policy?.state==='enabled')||run.verification.some(proof=>proof.state==='pending'||proof.source_delivery==='pending'))||busy)return;
  let active=true;const timer=setTimeout(()=>{if(!gate.current&&active)void refresh().catch(()=>{if(active&&alive.current)setError('Goal status is unavailable. Refresh to reconnect.');});},2000);
  return()=>{active=false;clearTimeout(timer);};
 },[runs,busy]);
 function accept(run:GoalRun,intent:GoalIntent){
  if(!alive.current)return;
  const raw=localStorage.getItem(key);
  if(raw!==JSON.stringify(intent))throw new Error('Saved goal request changed in another window.');
  const prior=known.current.find(value=>value.run_id===run.run_id);
  if(prior&&(prior.goal_id!==run.goal_id||prior.request_id!==run.request_id||prior.deadline!==run.deadline))throw new Error('Goal target changed.');
  ticket.current++;known.current=[run,...known.current.filter(value=>value.run_id!==run.run_id)].slice(0,3);
  localStorage.removeItem(key);setPending(null);setReview(null);setPolicyReview(null);setNativeReview(null);setFailure(null);setOutcome(null);setCriteria([]);setConsent(false);
  setRuns(known.current);changeRef.current();
  queueMicrotask(()=>{if(!alive.current)return;const details=section.current?.querySelector('details');if(details)details.scrollTop=0;section.current?.querySelector('summary')?.focus({preventScroll:true});});
 }
 async function send(intent:GoalIntent,overrideStop=false){
  const existing=readIntent();
  if(existing&&!overrideStop&&JSON.stringify(existing)!==JSON.stringify(intent)){setPending(existing);setReview(null);setPolicyReview(null);setNativeReview(null);throw new Error('Resolve the existing goal request first.');}
  if(existing&&overrideStop&&(intent.kind!=='control'||intent.action!=='stop'||existing.kind==='start'||existing.run!==intent.run))throw new Error('Stop target changed.');
  localStorage.setItem(key,JSON.stringify(intent));setPending(intent);
  const run=await client.send(intent);accept(run,intent);
 }
 async function prepare(goal:string){
  if(pending||blocked)return;
  setFailure(null);setPolicyReview(null);setNativeReview(null);setOutcome(null);setCriteria([]);setConsent(false);
  const chosen=modelKey,provider=await prepareProvider();if(!alive.current||chosen!==modelRef.current)return;
  const result=await client.review(project,chat,goal,provider);if(!alive.current||chosen!==modelRef.current)return;
  if(result.receipt){setRuns(old=>[result.receipt!,...old.filter(r=>r.run_id!==result.receipt!.run_id)].slice(0,3));return;}
  setReview({goal,provider,sha256:result.sha256!,objective:result.objective,model:result.model});setConsent(false);
 }
 async function resolve(withdraw=false){
  if(!pending||pending.kind==='control')return;
  const intent=pending,result=await client.resolve(intent,withdraw);if(!alive.current)return;
  if(result.receipt)accept(result.receipt,intent);
  else if(result.state==='withdrawn'){
   if(localStorage.getItem(key)!==JSON.stringify(intent))throw new Error('Goal intent changed.');
   localStorage.removeItem(key);setPending(null);setReview(null);setPolicyReview(null);setNativeReview(null);setFailure(null);setOutcome(null);setCriteria([]);setConsent(false);setNotice('Goal request withdrawn before admission.');
  }else setNotice('Admission was not observed. No request was resent. Check again or withdraw this saved request.');
 }
 const active=runs.some(r=>['running','paused','ready_to_continue','blocked'].includes(r.state));
 if(!plans.length&&!runs.length&&!pending&&!blocked)return null;
 return <section ref={section} className="goal-workspace" aria-label="Project goals">
  <details><summary>Project goals{runs[0]?` · ${labels[runs[0].state]}`:''}</summary>
   <p className="muted">Investigate a saved plan in the background. Changes and acceptance checks need separate review.</p>
   {runs.map(run=><div key={run.run_id} className="goal-progress" aria-label={`Goal: ${run.objective}`}>
    <strong>{run.objective}</strong><p role="status">{labels[run.state]} · {run.rounds_reserved}/3 rounds · {run.model_calls_reserved}/12 calls reserved</p>
    <p className="muted">{run.model} · {run.outcome?'Owner accepted outcome':'Acceptance unverified'} · Dispatch deadline {new Date(run.deadline*1000).toLocaleTimeString()}</p>
    {run.outcome&&<p>{run.outcome.criteria_count} criteria accepted by the owner. This is a human review, not independent proof of the entire goal.{!run.outcome.evidence_current&&' Source or verification evidence has changed since acceptance. The historical decision is retained.'}</p>}
    {run.failure_policy&&<p className="muted">Automatic failure investigation: {run.failure_policy.state}. Uses only the remaining goal allowance; test execution and project writes require separate approval.</p>}
    {run.verification_policy&&<p className="muted">Automatic correction checks: {run.verification_policy.state}. Up to {run.verification_policy.maximum_proposals} correction proposals in the private snapshot; project files are not delivered.</p>}
    {run.reason==='dispatch_unobserved'&&<p>Previous dispatch is unobserved. It will not be replayed. Stop this phase to resolve it.</p>}
    {run.reason==='automatic_policy_revoked'&&<p>Automatic investigation was turned off. Review any proposed changes or start a new goal.</p>}
    {run.state==='waiting_change_review'&&(!run.verification.length||run.verification.some(proof=>proof.state!=='passed'))&&<p>Use the file-change review in this conversation. Goal approval does not start verification or delivery.</p>}
    {!!run.verification.length&&<><ul aria-label="Change verification">{run.verification.map((proof,index)=><li key={proof.proposal_id}>Change {index+1}: {proofLabels[proof.state]}.{proof.source_delivery&&<> {deliveryLabels[proof.source_delivery]}.{proof.source_delivery==='delivered'&&proof.source_current===false&&' Source has changed since delivery.'}</>}</li>)}</ul><p className="muted">Snapshot checks do not verify the entire goal. Stopping this goal stops policy-authorized checks; separately approved verification or delivery keeps its own controls.</p></>}
    <div className="goal-actions">
     {!run.verification_policy&&['running','ready_to_continue','waiting_change_review'].includes(run.state)&&(run.verification.some(p=>p.state==='failed')||run.correction_round===true)&&<button disabled={busy||!!pending||blocked} onClick={()=>void action(async()=>{const result=await client.nativePolicy(project,chat,run.run_id);if(alive.current){setReview(null);setPolicyReview(null);setFailure(null);setOutcome(null);setCriteria([]);setConsent(false);setNativeReview({run:run.run_id,...result});}})}>Review automatic checks</button>}
     {run.verification_policy?.state==='enabled'&&run.state!=='owner_accepted'&&<button disabled={busy||!!pending||blocked} onClick={()=>void action(()=>send({version:1,kind:'verification-revoke',project,chat,run:run.run_id,request_id:crypto.randomUUID().replaceAll('-','')}))}>Turn off automatic checks</button>}
     {!run.failure_policy&&['running','ready_to_continue','waiting_change_review'].includes(run.state)&&run.rounds_reserved<3&&<button disabled={busy||!!pending||blocked} onClick={()=>void action(async()=>{const result=await client.policy(project,chat,run.run_id);if(alive.current){setReview(null);setNativeReview(null);setFailure(null);setOutcome(null);setCriteria([]);setConsent(false);setPolicyReview({run:run.run_id,...result});}})}>Review automatic investigation</button>}
     {run.failure_policy?.state==='enabled'&&run.state!=='owner_accepted'&&<button disabled={busy||!!pending||blocked} onClick={()=>void action(()=>send({version:1,kind:'policy-revoke',project,chat,run:run.run_id,request_id:crypto.randomUUID().replaceAll('-','')}))}>Turn off automatic investigation</button>}
     {!run.outcome&&['waiting_change_review','budget_limited','stopped','blocked'].includes(run.state)&&!!run.verification.length&&run.verification.every(proof=>proof.state==='passed'&&proof.source_delivery==='delivered'&&proof.source_current===true)&&<button disabled={busy||!!pending||blocked} onClick={()=>void action(async()=>{const result=await client.outcome(project,chat,run.run_id);if(alive.current){setOutcome({run:run.run_id,...result});setCriteria([]);setFailure(null);setReview(null);setPolicyReview(null);setNativeReview(null);setConsent(false);}})}>Review goal outcome</button>}
     {run.failure_policy?.state!=='enabled'&&run.state==='waiting_change_review'&&run.rounds_reserved<3&&run.verification.length===1&&run.verification[0].state==='failed'&&run.verification[0].source_delivery==='not_requested'&&<button disabled={busy||!!pending||blocked} onClick={()=>void action(async()=>{const result=await client.failure(project,chat,run.run_id);if(alive.current){setFailure({run:run.run_id,...result});setOutcome(null);setCriteria([]);setReview(null);setPolicyReview(null);setNativeReview(null);setConsent(false);}})}>Review failure investigation</button>}
     {run.state==='running'&&<button disabled={busy||!!pending||blocked} onClick={()=>void action(()=>send({version:1,kind:'control',project,chat,run:run.run_id,action:'pause',request_id:crypto.randomUUID().replaceAll('-','')}))}>Pause goal</button>}
     {['paused','ready_to_continue','blocked'].includes(run.state)&&(run.rounds_reserved<3||run.state==='ready_to_continue')&&!['dispatch_unobserved','approved_context_changed','automatic_policy_revoked'].includes(run.reason)&&<button disabled={busy||!!pending||blocked} onClick={()=>void action(()=>send({version:1,kind:'control',project,chat,run:run.run_id,action:'resume',request_id:crypto.randomUUID().replaceAll('-','')}))}>Resume goal</button>}
     {!['stopped','owner_accepted'].includes(run.state)&&<button disabled={busy||blocked||!!pending} onClick={()=>void action(()=>send({version:1,kind:'control',project,chat,run:run.run_id,action:'stop',request_id:crypto.randomUUID().replaceAll('-','')}))}>Stop goal</button>}
    </div>
   </div>)}
   {nativeReview&&!pending&&!blocked&&<div className="goal-review" aria-label="Automatic checks review"><strong>Check correction proposals automatically</strong><p>{nativeReview.profile} · Up to {nativeReview.maximum_proposals} proposals · Until {new Date(nativeReview.deadline*1000).toLocaleTimeString()}</p><p>Queues baseline tests, a private patch, protected tests and a diff for the registered worker. Requires Full access for this test workspace. Runs with your Windows account, not an OS security sandbox. No project delivery or additional model calls. Turning this off is final for this goal.</p><label><input type="checkbox" checked={consent} onChange={e=>setConsent(e.target.checked)}/>Allow these registered native checks on correction proposals</label><div className="goal-actions"><button disabled={busy||!consent} onClick={()=>void action(()=>send({version:1,kind:'verification-policy',project,chat,run:nativeReview.run,sha256:nativeReview.sha256,request_id:crypto.randomUUID().replaceAll('-','')}))}>Enable automatic checks</button><button disabled={busy} onClick={()=>{setNativeReview(null);setConsent(false);}}>Cancel automatic checks review</button></div></div>}
   {policyReview&&!pending&&!blocked&&<div className="goal-review" aria-label="Automatic investigation review"><strong>Investigate failed checks automatically</strong><p>{policyReview.model} · At most {policyReview.maximum_model_calls} remaining calls · Until {new Date(policyReview.deadline*1000).toLocaleTimeString()}</p><p>After a confirmed verification failure, the host may investigate and propose a correction. No additional calls, test execution or project writes are granted. Turning this off is final for this goal; requests already sent may finish.</p><label><input type="checkbox" checked={consent} onChange={e=>setConsent(e.target.checked)}/>Allow automatic investigation within the remaining goal allowance</label><div className="goal-actions"><button disabled={busy||!consent} onClick={()=>void action(()=>send({version:1,kind:'failure-policy',project,chat,run:policyReview.run,sha256:policyReview.sha256,request_id:crypto.randomUUID().replaceAll('-','')}))}>Enable automatic investigation</button><button disabled={busy} onClick={()=>{setPolicyReview(null);setNativeReview(null);setConsent(false);}}>Cancel automatic investigation review</button></div></div>}
   {outcome&&!pending&&!blocked&&<div className="goal-review" aria-label="Review goal outcome"><strong>Accept the reviewed outcome</strong><p>Review each original criterion against the delivered changes. Acceptance closes this goal; it does not run tools, call a model or change project files.</p>{outcome.criteria.map(c=><label key={c.id}><input type="checkbox" checked={criteria.includes(c.id)} onChange={e=>setCriteria(old=>e.target.checked?[...old,c.id]:old.filter(id=>id!==c.id))}/>{c.description}</label>)}<label><input type="checkbox" checked={consent} onChange={e=>setConsent(e.target.checked)}/>I accept this outcome based on my review</label><div className="goal-actions"><button disabled={busy||!consent||criteria.length!==outcome.criteria.length} onClick={()=>void action(()=>send({version:1,kind:'outcome',project,chat,run:outcome.run,sha256:outcome.sha256,criterion_ids:outcome.criteria.map(c=>c.id),request_id:crypto.randomUUID().replaceAll('-','')}))}>Accept reviewed outcome</button><button disabled={busy} onClick={()=>{setOutcome(null);setCriteria([]);setConsent(false);}}>Cancel outcome review</button></div></div>}
   {failure&&!pending&&!blocked&&<div className="goal-review"><strong>Investigate the failed verification</strong><p>Uses the original goal model and up to {failure.maximum_model_calls} remaining calls. No new allowance, test execution or project writes are approved.</p><label><input type="checkbox" checked={consent} onChange={e=>setConsent(e.target.checked)}/>Allow remaining goal calls for this investigation</label><div className="goal-actions"><button disabled={busy||!consent} onClick={()=>void action(()=>send({version:1,kind:'followup',project,chat,run:failure.run,sha256:failure.sha256,request_id:crypto.randomUUID().replaceAll('-','')}))}>Investigate failure</button><button disabled={busy} onClick={()=>{setFailure(null);setConsent(false);}}>Cancel investigation review</button></div></div>}
   {plans.filter(plan=>!runs.some(run=>run.goal_id===plan.goal_id)).map(plan=><div className="goal-plan" key={plan.goal_id}><span>{plan.objective}</span><button disabled={busy||active||!!pending||blocked||!modelKey} onClick={()=>void action(()=>prepare(plan.goal_id))}>Review goal</button></div>)}
   {review&&!pending&&!blocked&&<div className="goal-review">
    <strong>{review.objective}</strong><p>{review.model} · {review.provider.startsWith('catalogue_auto_')?'Uses approved project models':'Up to 3 rounds and 12 calls'} · 10-minute dispatch deadline</p>
    <p>No project-file writes or command execution. An in-flight request may finish after Stop. Your provider's charges or limits may apply.</p>
    <label><input type="checkbox" checked={consent} onChange={e=>setConsent(e.target.checked)}/>Allow these bounded model calls</label>
    <div className="goal-actions"><button disabled={!consent||busy} onClick={()=>void action(()=>send({version:1,kind:'start',project,chat,goal:review.goal,provider:review.provider,sha256:review.sha256,request_id:crypto.randomUUID().replaceAll('-','')}))}>Start investigation</button><button disabled={busy} onClick={()=>{setReview(null);setPolicyReview(null);setNativeReview(null);setFailure(null);setConsent(false);}}>Cancel review</button></div>
   </div>}
   {pending&&<div role="status"><p>Saved {pending.kind==='start'?'goal approval':pending.kind==='outcome'?'outcome acceptance':pending.kind==='verification-policy'?'automatic check approval':pending.kind==='verification-revoke'?'check revocation':pending.kind==='failure-policy'?'automatic investigation approval':pending.kind==='policy-revoke'?'policy revocation':pending.kind==='followup'?'failure investigation':'goal control'} needs confirmation. No automatic resend is performed.</p><div className="goal-actions">
    <button disabled={busy} onClick={()=>void action(refresh)}>Check goal status</button>
    {pending.kind!=='control'?<><button disabled={busy} onClick={()=>void action(()=>resolve())}>Check saved approval</button><button disabled={busy} onClick={()=>void action(()=>resolve(true))}>Withdraw saved approval</button>{pending.kind!=='start'&&<button disabled={busy} onClick={()=>void action(()=>send({version:1,kind:'control',project,chat,run:pending.run,action:'stop',request_id:crypto.randomUUID().replaceAll('-','')},true))}>Stop this goal</button>}</>:<><button disabled={busy} onClick={()=>void action(()=>send(pending))}>Retry saved control</button>{pending.action!=='stop'&&<button disabled={busy} onClick={()=>void action(()=>send({...pending,action:'stop',request_id:crypto.randomUUID().replaceAll('-','')},true))}>Stop this goal</button>}</>}
   </div></div>}
   {limited&&<p className="muted">Recent goals only. Earlier plans remain in chat history.</p>}
   {(error||notice)&&<p role="status">{error||notice}</p>}
   <button disabled={busy} onClick={()=>void action(refresh)}>Refresh goals</button>
  </details>
 </section>;
}

import {useEffect,useRef,useState} from 'react';
import {RevisionClient,revisionIntent,type RevisionIntent,type RevisionOptions} from '../../../packages/client/src/revisions';
import type {CodingTask} from '../../../packages/client/src/tasks';
import type {ProposalReview} from '../../../packages/client/src/proposal';
import {transport,ServiceError} from './transport';
const client=new RevisionClient(transport);
const reasons:Record<string,string>={budget_exhausted:'No correction allowance remains for this task. Start a new task with an explicitly reviewed allowance.',not_reviewable:'Only the current unaccepted proposal can be corrected.',control_pending:'Resolve the pending task control first.',deadline_expired:'The original task deadline has expired.',connection_unavailable:'The original connection is no longer approved. Review access before starting new work.'};

export default function RequestChanges({task,proposal,changed,chooseAttempt,readOnly=false,recoveryOnly=false,onPendingChange}:{task:CodingTask;proposal?:ProposalReview;changed:()=>Promise<void>;chooseAttempt?:(id:string)=>void;readOnly?:boolean;recoveryOnly?:boolean;onPendingChange?:(pending:boolean)=>void}){
  const key=`skyra.code.revision-intent.v1.${task.project_id}.${task.session_id}.${task.task_id}`;
  const draftKey=`${key}.draft.${task.proposal_id}`;
  const [options,setOptions]=useState<RevisionOptions|null>(null),[intent,setIntent]=useState<RevisionIntent|null>(null),[feedback,setFeedback]=useState(''),[expanded,setExpanded]=useState(false),[consent,setConsent]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(''),[corrupt,setCorrupt]=useState(false);
  const gate=useRef(false),draftRaw=useRef<string|null>(null),intentRaw=useRef<string|null>(null);
  const [rejected,setRejected]=useState(false);
  useEffect(()=>{onPendingChange?.(busy||!!intent||corrupt);},[busy,intent,corrupt,onPendingChange]);
  useEffect(()=>{let live=true;
    try{if(!readOnly){const raw=localStorage.getItem(key);intentRaw.current=raw;if(raw)setIntent(revisionIntent(JSON.parse(raw),task));const draft=localStorage.getItem(draftKey);if(draft&&draft.length>8000)throw new Error();draftRaw.current=draft;setFeedback(draft||'');}}catch{setCorrupt(true);setError('Saved correction data is invalid. Preserve it for inspection before continuing.');}
    if(!recoveryOnly)void client.options(task).then(value=>{if(live)setOptions(value);}).catch(()=>{if(live)setError('Correction options are unavailable. Refresh task details before proceeding.');});
    return()=>{live=false;};
  },[key,draftKey,task.proposal_id,task.state,recoveryOnly,readOnly]);
  async function send(saved?:RevisionIntent){
    if(gate.current||corrupt)return;gate.current=true;setBusy(true);setError('');
    try{
      let input=saved;
      if(!input){
        if(!options?.eligible||!consent||!proposal||!feedback.trim())throw new Error('Review the exact proposal, feedback and correction allowance first.');
        input=revisionIntent({project_id:task.project_id,session_id:task.session_id,proposal_id:task.proposal_id,context_sha256:proposal.context_sha256,response_sha256:proposal.response_sha256,feedback,allow_model_call:true},task);
        if(localStorage.getItem(key)!==null)throw new Error('Another saved correction exists. Reopen task details to recover it.');
        const raw=JSON.stringify(input);localStorage.setItem(key,raw);intentRaw.current=raw;setIntent(input);
      }else if(localStorage.getItem(key)!==intentRaw.current)throw new Error('The saved correction changed in another window. Reopen task details.');
      await client.request(task,input);
      if(localStorage.getItem(key)===intentRaw.current)localStorage.removeItem(key);
      const sentDraftKey=`${key}.draft.${input.proposal_id}`;
      if(localStorage.getItem(sentDraftKey)===input.feedback)localStorage.removeItem(sentDraftKey);
      intentRaw.current=null;setIntent(null);setConsent(false);setExpanded(false);await changed();
    }catch(e){setRejected(e instanceof ServiceError&&!e.uncertain&&['conflict','invalid_input','forbidden'].includes(e.code));setError(e instanceof Error?e.message:'Correction outcome unavailable. Recover the same saved request before continuing.');}
    finally{gate.current=false;setBusy(false);}
  }
  if(recoveryOnly&&!intent&&!corrupt)return null;
  const earlier=options?.attempts.filter(attempt=>attempt.proposal_id!==task.proposal_id)||[];
  return <section className="revision-controls" aria-label="Proposal corrections">
    {!!earlier.length&&<details><summary>Earlier proposals ({earlier.length})</summary>{earlier.map(attempt=><button key={attempt.proposal_id} onClick={()=>chooseAttempt?.(attempt.proposal_id)} disabled={!chooseAttempt||busy}>View proposal {attempt.cycle} · {attempt.state==='rejected_review'?'changes requested':attempt.state.replaceAll('_',' ')}</button>)}</details>}
    {error&&<p role="alert">{error}</p>}
    {!readOnly&&intent?<div role="status"><p>A correction request is saved. Recover this exact request before submitting another; recovery does not increase its budget.</p><details><summary>Saved feedback</summary><pre>{intent.feedback}</pre></details><button disabled={busy||corrupt} onClick={()=>void send(intent)}>Recover saved correction</button>{rejected&&<button disabled={busy} onClick={()=>{if(localStorage.getItem(key)!==intentRaw.current){setError('Saved correction changed elsewhere. Reopen task details.');return;}localStorage.removeItem(key);intentRaw.current=null;setIntent(null);setRejected(false);setError('The rejected request was discarded. Your feedback draft is retained.');}}>Discard rejected correction request</button>}</div>:!readOnly&&!recoveryOnly&&<>
      {options?.eligible?<><button disabled={busy} onClick={()=>setExpanded(value=>!value)}>Request changes</button>{expanded&&<>
        <label>Review feedback<textarea aria-label="Review feedback" maxLength={8000} value={feedback} disabled={busy||corrupt} onChange={event=>{const value=event.target.value;setFeedback(value);setConsent(false);try{if(localStorage.getItem(draftKey)!==draftRaw.current)throw new Error();localStorage.setItem(draftKey,value);draftRaw.current=value;}catch{setCorrupt(true);setError('Feedback draft could not be saved or changed elsewhere. Copy it before reopening this review.');}}}/></label>
        <p>{options.remaining_calls} reserved model calls and {options.remaining_cycles} correction cycles remain. Sending feedback queues a new proposal within the original files, provider and deadline. It does not accept or apply code.</p>
        <label className="review-check"><input type="checkbox" checked={consent} disabled={busy||corrupt} onChange={event=>setConsent(event.target.checked)}/>I approve sending this feedback and reviewed context to the same model within the existing task allowance.</label>
        <button disabled={busy||corrupt||!consent||!feedback.trim()} onClick={()=>void send()}>Send feedback and request correction</button>
      </>}</>:options&&<p className="muted">{reasons[options.reason||'']||'Correction is unavailable. Refresh task details.'}</p>}
    </>}
  </section>;
}

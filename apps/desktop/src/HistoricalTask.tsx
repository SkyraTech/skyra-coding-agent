import {useEffect,useState,useRef} from 'react';
import useTaskEvidence from './useTaskEvidence';
import OutcomeSummary,{type EvidenceSection} from './OutcomeSummary';
import {stateLabel} from './taskPresentation';

import Review from './Review';

export default function HistoricalTask({id,project,session,goal,back,initialSection}:{id:string;project:string;session:string;goal?:string;back:()=>void;initialSection?:EvidenceSection}) {
  const heading=useRef<HTMLHeadingElement>(null),opener=useRef(document.activeElement);
  const review=useTaskEvidence(id,project,session);
  const task=review.data?.task;
  const run=review.data?.run.status==='available'?review.data.run.value:null;
  const deliveries=review.data?.deliveries.status==='available'?review.data.deliveries.value:null;
  const [section,setSection]=useState<EvidenceSection>(initialSection||'overview');
  const [selectedFile,setSelectedFile]=useState<string|undefined>(undefined);
  const openSection=(next:EvidenceSection,file?:string)=>{setSection(next);setSelectedFile(file);};
  const title=goal?.replace(/\s+/g,' ').trim();
  const labels:Record<EvidenceSection,string>={overview:'Overview',changes:'Changes',execution:'Checks',delivery:'Application'};
  useEffect(()=>{
    heading.current?.closest('.inspector-content')?.scrollTo({top:0});
    heading.current?.focus({preventScroll:true});
    return ()=>{queueMicrotask(()=>{if(document.activeElement===document.body&&opener.current instanceof HTMLElement&&opener.current.isConnected)opener.current.focus();});};
  },[]);
  return <section className="historical-task" aria-label="Historical task review">
    <div className="historical-toolbar"><button onClick={back}>← Back to chat</button><span className="read-only-badge">Read only</span><button className="icon-action" aria-label="Refresh task records" title="Refresh task records" disabled={review.loading} onClick={()=>void review.refresh()}>↻</button></div>
    <div className="history-title"><h2 ref={heading} tabIndex={-1}>{title?(title.length>90?title.slice(0,90)+'…':title):'Saved task'}</h2>{task&&<span className={`status status-${task.state}`}>{task.state.replaceAll('_',' ')}</span>}</div>
    {review.error&&<p role="alert">{review.error}</p>}
    {review.loading&&<p className="muted" aria-live="polite">Loading saved task…</p>}
    {task&&<>
      <div className="tabs" role="tablist" aria-label="Historical task sections">{(['overview','changes','execution','delivery'] as const).map(value=><button key={value} role="tab" aria-selected={section===value} onClick={()=>setSection(value)}>{labels[value]}</button>)}</div>
      {section==='overview'&&review.data&&<>
        <OutcomeSummary data={review.data} open={openSection}/>
        {goal&&<details className="original-request"><summary>Original request</summary><p className="historical-goal" tabIndex={0} aria-label="Recorded task instruction">{goal}</p></details>}
        <details className="task-metadata"><summary>Task information</summary><dl>
          <dt>Status</dt><dd>{stateLabel(task)}</dd>
          <dt>Model</dt><dd>{review.data.proposal.status==='available'?review.data.proposal.value.model||'Not recorded':'Unavailable'}</dd>
          <dt>Phase</dt><dd>{task.phase}</dd><dt>Model-call reservations</dt><dd>{task.calls}</dd><dt>Recorded actions</dt><dd>{task.steps}</dd><dt>Task identity</dt><dd><code>{task.task_id}</code></dd>
        </dl></details>
      </>}
      {section==='changes'&&(review.data?.proposal.status==='available'?<Review key={task.proposal_id!} task={task} changed={async()=>{}} readOnly verifiedProposal={review.data.proposal.value} initialPath={selectedFile}/>:<p>{review.data?.proposal.status==='pending'?'Proposal generation is pending. Refresh task records to check again.':review.data?.proposal.status==='unavailable'?'Proposal content or its execution binding could not be verified.':'No proposal is attached to this task.'}</p>)}
      {section==='execution'&&<>
        {!task.run_id?<p>No execution run is attached.</p>:review.data?.run.status==='unavailable'?<p role="alert">{review.data.run.message}</p>:!run?<p>Loading execution records…</p>:<>
          <p className="muted checks-caption">Verification workflow · {run.steps.length} recorded actions. Individual test counts and coverage are not available here.</p>
          <ol className="execution-evidence">{run.steps.map((step,index)=><li className={step.matched===true?'step-matched':step.matched===false?'step-unmatched':'step-pending'} key={index}>
            <span className="step-index" aria-hidden="true">{index+1}</span><div><strong>{step.label}</strong>
            <p>{step.matched===true?(step.expected==='failure'?'Failed as expected':'Passed'):step.matched===false?'Needs attention':'Not confirmed'}</p>
            <details><summary>Step details</summary><p>{step.state} · expected {step.expected}{step.matched===null?'':step.matched?' · expectation met':' · expectation not met'}</p>{step.evidence.map((ref,n)=><code key={n}>{ref}</code>)}</details>
            </div></li>)}</ol>
        </>}
      </>}
      {section==='delivery'&&(!task.run_id?<p>No run is attached, so no source-delivery catalogue is loaded.</p>:review.data?.deliveries.status==='unavailable'?<p role="alert">{review.data.deliveries.message}</p>:deliveries===null?<p>Loading recorded deliveries…</p>:!deliveries.length?<p>No source deliveries are recorded for this task.</p>:<><p className="muted">Application to project files</p><ul className="historical-deliveries">{deliveries.map(d=><li key={d.id}><span className={`application-state application-${d.state}`}>{d.state==='succeeded'?'Applied':d.state==='running'?'Applying':d.state.replaceAll('_',' ')}</span><p><code>{d.target}</code></p><details><summary>Application record</summary><dl><dt>State</dt><dd>{d.state}</dd><dt>Receipt</dt><dd><code>{d.id}</code></dd><dt>SHA-256</dt><dd><code>{d.sha256}</code></dd></dl></details></li>)}</ul></>)}
    </>}
  </section>;
}

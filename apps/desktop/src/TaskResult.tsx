import {useLayoutEffect} from 'react';
import type {CodingTask} from '../../../packages/client/src/tasks.ts';
import useTaskEvidence from './useTaskEvidence';
import type {EvidenceSection} from './OutcomeSummary';
import {chatOutcome} from '../../../packages/client/src/taskOutcome';
import {stateLabel} from './taskPresentation';
type ReviewState=ReturnType<typeof useTaskEvidence>;
export function ResultContent({review,open,layout,historical=false}:{review:ReviewState;open:(section:EvidenceSection)=>void;layout:()=>void;historical?:boolean}) {
  const result=review.data?chatOutcome(review.data):null;
  useLayoutEffect(()=>{layout();},[review.data,review.loading,review.error,layout]);
  return <section className="task-result" aria-label={historical?'Saved task result':'Task result details'}>
    <header><div className="message-label"><span className="avatar" aria-hidden="true">S</span>Skyra Code</div><button className="result-refresh" aria-label="Refresh result" title="Refresh result" disabled={review.loading} onClick={()=>void review.refresh()}>↻</button></header>
    {historical&&review.data&&<div className="task-status-caption">{stateLabel(review.data.task)}</div>}
    {review.loading?<p className="compact-result-summary">Loading result…</p>:review.error?<p role="alert">{review.error}</p>:result&&<>
      {result.hasProposal&&<div className="task-status-caption">Recorded proposal summary</div>}
      <p className="compact-result-summary">{result.summary}</p>
      <div className="compact-result-status"><span className={result.verified?'outcome-confirmed':''}>{result.checks}</span>{result.application&&<span>{result.application}</span>}</div>
    </>}
    <div className="compact-result-actions">
      {result?.hasProposal&&<button onClick={()=>open('changes')}>View changes{result.files>0?` (${result.files} ${result.files===1?'file':'files'})`:''}</button>}
      <button onClick={()=>open('overview')}>Task details</button>
    </div>
  </section>;
}
export default function TaskResult({task,open,layout}:{task:CodingTask;open:(section:EvidenceSection)=>void;layout:()=>void}) {
  const review=useTaskEvidence(task.task_id,task.project_id,task.session_id,task);
  return <ResultContent review={review} open={open} layout={layout}/>;
}

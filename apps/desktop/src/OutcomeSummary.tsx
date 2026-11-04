import {outcomeFacts,chatOutcome,type TaskEvidence} from '../../../packages/client/src/taskOutcome.ts';
export type EvidenceSection='overview'|'changes'|'execution'|'delivery';
export default function OutcomeSummary({data,open}:{data:TaskEvidence;open:(section:EvidenceSection,file?:string)=>void}) {
  const facts=outcomeFacts(data);
  const compact=chatOutcome(data);
  return <div className="outcome-summary">
    <div className="task-facts"><span>{compact.files} {compact.files===1?'file':'files'}</span><span className={compact.verified?'outcome-confirmed':''}>{compact.checks}</span>{compact.application&&<span>{compact.application}</span>}</div>
    <section><h3>Change summary</h3>{facts.proposal?<>
      <p className="recorded-proposal-summary">{compact.summary}</p>
      {facts.proposal.summary.length>360&&<details><summary>Full change summary</summary><p>{facts.proposal.summary}</p></details>}
      <ul className="outcome-files">{facts.proposal.files.map(file=><li key={file.path}><button onClick={()=>open('changes',file.path)} aria-label={`Review ${file.path}`}><span className="file-kind">{file.kind==='added'?'A':'M'}</span><span><strong>{file.path.split('/').at(-1)}</strong><small>{file.path.includes('/')?file.path.slice(0,file.path.lastIndexOf('/')):''}</small></span></button></li>)}</ul>
      <button onClick={()=>open('changes')}>View proposed file changes</button>
    </>:<p>{data.proposal.status==='pending'?'Proposal generation is still pending. Refresh to check again.':data.proposal.status==='unavailable'?compact.summary:'No proposal is attached.'}</p>}</section>
    <section><h3>Verification</h3><p className={facts.verified?'outcome-confirmed':''}>{facts.verification}</p>
      {data.task.run_id&&<button onClick={()=>open('execution')}>View execution records</button>}
    </section>
    <section><h3>Application</h3><p>{compact.application||'No application status is attached.'}</p>
      {data.task.run_id&&<button onClick={()=>open('delivery')}>View delivery receipts</button>}
    </section>
  </div>;
}

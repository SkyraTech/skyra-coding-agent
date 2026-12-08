import {recordedTaskId} from "../../../packages/client/src/taskReview.ts";
import { savedActivity, documentActivity, documentToolActivity, protocolActivity,verificationActivity,goalInstructionIds } from "./conversationPresentation";
import MessageBody from "./MessageBody";
import type { Message } from "../../../packages/client/src/catalog.ts";
import SavedTaskResult from './SavedTaskResult';
import type {EvidenceSection} from './OutcomeSummary';
import {Fragment,useLayoutEffect,lazy,Suspense} from 'react';
import {useResponseHistory} from './useResponseHistory';
import ResponseOutcome from './ResponseOutcome';
import DocumentOutputs from './DocumentOutputs';
const ProposalVerification=lazy(()=>import('./ProposalVerification'));
function investigation(content:string){
  try{
    const value=JSON.parse(content);
    if(!Number.isSafeInteger(value?.round)||value.round<1||value.round>4)return null;
    if(value.kind==='coding.investigation_call'&&Number.isSafeInteger(value.context_bytes)&&value.context_bytes>=0&&value.context_bytes<=24000&&/^[a-f0-9]{64}$/.test(value.context_sha256))
      return {title:`Model round ${value.round}`,detail:`Prepared ${value.context_bytes} context bytes. This reservation does not confirm provider receipt or completion.`};
    if(value.kind==='coding.investigation_result'&&['read','list','search','history'].includes(value.action)&&typeof value.path==='string'&&value.path.length<=512&&!/[\x00-\x1f]/.test(value.path)&&value.result&&typeof value.result==='object'&&!Array.isArray(value.result)){
      const labels:Record<string,string>={read:'Read file',list:'Listed folder',search:'Searched text',history:'Checked local Git history'};
      const attachment=value.path.startsWith('attachment:')&&typeof value.name==='string'&&value.name.length<=160&&!/[\x00-\x1f]/.test(value.name);
      let detail=typeof value.result.content==='string'?[value.result.line_basis==='extracted units, not original source lines'?'File text extraction - cite the returned document or OCR locators.':'',value.result.content,...(Array.isArray(value.result.warnings)?value.result.warnings.filter((warning:unknown)=>typeof warning==='string').slice(0,101):[]),value.result.truncated?'Partial evidence; additional ranges may be available.':''].filter(Boolean).join('\n\n'):JSON.stringify(value.result,null,2);
      if(value.action==='search'&&value.result.line_basis==='extracted units, not original source lines'&&Array.isArray(value.result.matches)){
        const matches=value.result.matches.filter((match:any)=>match&&typeof match.locator==='string'&&typeof match.text==='string').slice(0,100);
        detail=[matches.length?`${matches.length} matching extracted ${matches.length===1?'region':'regions'}`:'No match in the extracted evidence.',...matches.map((match:any)=>`${match.locator}: ${match.text}`),...(Array.isArray(value.result.warnings)?value.result.warnings.filter((warning:unknown)=>typeof warning==='string').slice(0,101):[]),value.result.truncated?'Partial search; a missing match does not establish absence.':'Search covers bounded extracted text, not all visual content.'].join('\n\n');
      }
      return {title:`${attachment&&value.action==='read'?'Read attachment':attachment&&value.action==='search'?'Searched attachment':labels[value.action]} · ${attachment?value.name:value.path||'Project folder'}`,detail};
    }
  }catch{/* Unrecognized records retain the existing escaped evidence view. */}
  return null;
}
function attachments(content:string){
 try{const value=JSON.parse(content);if(value?.kind!=='coding.attachments'||!Array.isArray(value.files)||!value.files.length||value.files.length>5)return null;
 if(value.files.some((file:any)=>typeof file.name!=='string'||file.name.length>160||/[\x00-\x1f]/.test(file.name)||!Number.isSafeInteger(file.size_bytes)||file.size_bytes<1||file.size_bytes>1048576))return null;
 return value.files as {name:string;size_bytes:number}[];
 }catch{return null;}
}
function inspection(content:string){
  try{
    const value=JSON.parse(content);
    if(value?.kind!=='coding.project_inspected'||!Number.isSafeInteger(value.files_searched)||value.files_searched<0||!Array.isArray(value.source_files)||value.source_files.length>24)return null;
    if(!Number.isSafeInteger(value.git_repositories)||value.git_repositories<0||!Number.isSafeInteger(value.commits)||value.commits<0||typeof value.truncated!=='boolean')return null;
    if(value.source_files.some((row:any)=>typeof row?.path!=='string'||row.path.length>512||/[\x00-\x1f]/.test(row.path)||row.start_line!==undefined&&(!Number.isSafeInteger(row.start_line)||row.start_line<1)||row.end_line!==undefined&&(!Number.isSafeInteger(row.end_line)||row.end_line<1)))return null;
    return value as {files_searched:number;source_files:{path:string;start_line?:number;end_line?:number}[];git_repositories:number;commits:number;truncated:boolean};
  }catch{return null;}
}
export default function Transcript({
  messages,
  focused,
  project, session, openTask, busy, currentTask, layout,
}: {
  messages: Message[];
  focused?: number;
  project:string;session:string;openTask:(id:string,section?:EvidenceSection)=>void;busy:boolean;currentTask?:string;layout:()=>void;
}) {
  const {rows:outcomes,refresh}=useResponseHistory(project,session,messages);
  const goalInstructions=goalInstructionIds(messages,project,session);
  const documentJobs=new Set<string>();
  const approvedChanges=new Set<string>();
  for(const message of messages){
    if(message.role!=='tool')continue;
    try{const value=JSON.parse(message.content);if(value?.kind==='coding.change_approved'&&typeof value.proposal_id==='string'&&/^[a-f0-9]{32}$/.test(value.proposal_id))approvedChanges.add(value.proposal_id);}catch{/* Unrecognized approval data grants nothing. */}
    try{const value=JSON.parse(message.content);if((documentActivity(message.content)||documentToolActivity(message.content))&&typeof (value.job_id||value.result?.job_id)==='string'){const job=value.job_id||value.result.job_id;documentJobs.delete(job);documentJobs.add(job);}}catch{/* No output controls for unrecognized records. */}
  }
  useLayoutEffect(()=>{layout();},[outcomes,layout]);
  const groups:Message[][]=[];
  for(const message of messages){
    const last=groups.at(-1);
    if(message.role==='tool'&&last?.[0].role==='tool')last.push(message);
    else groups.push([message]);
  }
  const lastTaskRecord=new Map<string,number>();
  for(const message of messages){
    if(message.role!=='tool')continue;
    const id=recordedTaskId(message.content,project,session);
    if(id&&id!==currentTask)lastTaskRecord.set(id,message.id);
  }
  const renderMessage=(message:Message)=>{
        const automated=message.role==='user'&&goalInstructions.has(message.id);
        if (message.role !== "tool")
          return (
            <article
              className={`message ${automated?'assistant':message.role} ${focused === message.id ? "search-match" : ""}`}
              key={message.id}
              data-message-id={message.id}
              tabIndex={-1}
            >
              <div className="message-label">
                <span className="avatar">
                  {message.role === "user"&&!automated ? "Y" : "S"}
                </span>
                {automated?'Goal instruction':message.role === "user" ? "You" : "Skyra Code"}
              </div>
              <MessageBody content={message.content} />
            </article>
          );
        const progress=documentActivity(message.content)||documentToolActivity(message.content)||protocolActivity(message.content)||verificationActivity(message.content);
        if(progress)return <article key={message.id} className="inspection-activity" data-message-id={message.id} tabIndex={-1}><details open={focused===message.id||undefined} onToggle={layout}><summary><span className="activity-group-orb" aria-hidden="true"/>{progress.title}</summary><p>{progress.description}</p></details></article>;
        const checked=inspection(message.content);
        const attached=attachments(message.content);
        if(attached)return <article key={message.id} className="inspection-activity" data-message-id={message.id} tabIndex={-1}><details onToggle={layout}><summary>Attached files · {attached.length}</summary><ul>{attached.map((file,index)=><li key={index}>{file.name} · {Math.ceil(file.size_bytes/1024)} KB</li>)}</ul></details></article>;
        const investigated=investigation(message.content);
        if(investigated)return <article key={message.id} className="inspection-activity" data-message-id={message.id} tabIndex={-1}><details open={focused===message.id||undefined} onToggle={layout}><summary><span className="activity-group-orb" aria-hidden="true"/>{investigated.title}</summary><pre>{investigated.detail}</pre></details></article>;
        if(checked)return <article key={message.id} className="inspection-activity" data-message-id={message.id} tabIndex={-1}><details open={focused===message.id||undefined} onToggle={layout}><summary><span className="activity-group-orb" aria-hidden="true"/>Inspected project · {checked.files_searched} text files searched</summary><p>{checked.git_repositories||0} local Git repositories checked · {checked.commits||0} matching commits.{checked.truncated?' Inspection limits reached; some evidence was omitted.':''}</p><ul>{checked.source_files.map((file,index)=><li key={index}><code>{file.path}</code>{Number.isSafeInteger(file.start_line)&&Number.isSafeInteger(file.end_line)?` · lines ${file.start_line}–${file.end_line}`:''}</li>)}</ul></details></article>;
        const activity = savedActivity(message.content);
        const taskId=recordedTaskId(message.content,project,session);
        return (
          <article
            className={`tool-event activity-${activity.tone} ${focused === message.id ? "search-match" : ""}`}
            key={message.id}
            data-message-id={message.id}
            tabIndex={-1}
          >
            <span className="tool-mark" aria-hidden="true">◇</span>
            <div>
              <div className="saved-activity-heading"><strong>{activity.title}</strong><span>Saved update</span></div>
              <p className="activity-description">{activity.description}</p>
              {activity.goal && <blockquote>{activity.goal}</blockquote>}
              {taskId&&<button className="history-task-link" disabled={busy} onClick={()=>openTask(taskId)}>View task and changes</button>}
              {activity.plan?<details open={focused===message.id||undefined} onToggle={layout}>
                <summary>Plan details</summary>
                <p><strong>Proposed steps</strong></p><ol>{activity.plan.steps.map((text,index)=><li key={index}>{text}</li>)}</ol>
                <p><strong>Acceptance checks · unverified</strong></p><ul>{activity.plan.acceptance.map((text,index)=><li key={index}>{text}</li>)}</ul>
                {!!activity.plan.assumptions.length&&<><p><strong>Assumptions</strong></p><ul>{activity.plan.assumptions.map((text,index)=><li key={index}>{text}</li>)}</ul></>}
                {!!activity.plan.questions.length&&<><p><strong>Open questions</strong></p><ul>{activity.plan.questions.map((text,index)=><li key={index}>{text}</li>)}</ul></>}
              </details>:activity.change?<details open={focused===message.id||undefined} onToggle={layout}>
                <summary>Proposed change · {activity.change.path}</summary>
                <p><strong>Before</strong></p><pre>{activity.change.before}</pre>
                <p><strong>Proposed replacement</strong></p><pre>{activity.change.after||'(empty replacement)'}</pre>
                <Suspense fallback={<p>Loading verification controls…</p>}><ProposalVerification key={`${project}:${session}:${activity.change.id}`} project={project} chat={session} proposal={activity.change.id} path={activity.change.path} approved={approvedChanges.has(activity.change.id)} disabled={busy} layout={layout}/></Suspense>
              </details>:activity.technical_details!==false?<details open={focused === message.id || undefined}>
                <summary>Technical details · record #{message.id}</summary>
                <pre>
                  {message.content}
                </pre>
              </details>:null}
            </div>
          </article>
        );
  };
  let activeUser:number|undefined;
  return <div className="transcript" aria-label="Session transcript">
    {groups.map((group,index)=>{
      if(group[0].role==='user')activeUser=group[0].id;
      else if(group[0].role==='assistant')activeUser=undefined;
      const outcome=activeUser&&group[0].role!=='assistant'&&groups[index+1]?.[0].role!=='tool'?outcomes.get(activeUser):undefined;
      const status=outcome?<ResponseOutcome key={`${project}:${session}:${outcome.turn_id}`} value={outcome} scope={{project,session}} refresh={refresh}/>:null;
      const renderGroup=()=>{
      if(group[0].role!=='tool'||group.length===1&&(inspection(group[0].content)||investigation(group[0].content)))return renderMessage(group[0]);
      const taskId=group.map(message=>recordedTaskId(message.content,project,session)).filter(Boolean).at(-1);
      const results=group.filter(message=>{
        const id=recordedTaskId(message.content,project,session);
        return id&&lastTaskRecord.get(id)===message.id;
      }).map(message=>recordedTaskId(message.content,project,session)!);
      return <div className="activity-turn" key={group[0].id}><div className="activity-row">
        <details className="activity-group" open={group.some(message=>message.id===focused)||undefined}>
          <summary><span className="activity-group-orb" aria-hidden="true" /><small>Activity</small>{investigation(group.at(-1)!.content)?.title||(attachments(group.at(-1)!.content)?'Attached files':savedActivity(group.at(-1)!.content).title)}</summary>
          {group.map(renderMessage)}
        </details>
        {taskId&&<button className="activity-task-link" aria-label="View task and changes" disabled={busy} onClick={()=>openTask(taskId)}>View task</button>}
      </div>{results.map(id=><SavedTaskResult key={`${project}:${session}:${id}`} id={id} project={project} session={session} open={openTask} layout={layout}/>)}</div>;
      };
      return <Fragment key={group[0].id}>{renderGroup()}{status}</Fragment>;
    })}

  {Array.from(documentJobs).slice(-20).map(job=><DocumentOutputs key={`${project}:${session}:${job}`} chat={session} job={job} layout={layout}/>)}
  </div>;
}

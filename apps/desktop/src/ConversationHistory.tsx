import type { CodingTask } from "../../../packages/client/src/tasks.ts";
import Activity from "./Activity";
import { taskExplanation, hasRecordedTask } from "./conversationPresentation";
import { useLayoutEffect, useEffect, useRef, useState, useCallback } from "react";
import TaskResult from './TaskResult';
import type {EvidenceSection} from './OutcomeSummary';
import type { Message } from "../../../packages/client/src/catalog.ts";
import Transcript from "./Transcript";
import ConversationRail from "./ConversationRail";

function visibleAnchor(view:HTMLDivElement){
  const top=view.getBoundingClientRect().top,bottom=top+view.clientHeight;
  const row=Array.from(view.querySelectorAll<HTMLElement>('[data-message-id]')).find(el=>{const box=el.getBoundingClientRect();return box.height>0&&box.bottom>top&&box.top<bottom;});
  return row?{id:row.dataset.messageId!,offset:row.getBoundingClientRect().top-top}:null;
}

/** One scroll surface; prepending history preserves the reader's position. */
export default function ConversationHistory({
  session,
  messages,
  more,
  busy,
  older,
  focus,
  task,
  inspect,
  project,
  openTask,
  working,
  pendingMessage,
  retryPending,
}: {
  working?: string;
  pendingMessage?:string;
  retryPending?:()=>void;
  session: string;
  messages: Message[];
  more: boolean;
  busy: boolean;
  older: () => Promise<unknown>;
  focus?: { message: number; ticket: number };
  task: CodingTask | null;
  inspect: () => void;
  project:string;
  openTask:(id:string,section?:EvidenceSection)=>void;
}) {
  const node = useRef<HTMLDivElement>(null);
  const viewSize=useRef({width:0,height:0});
  const readingAnchor=useRef<ReturnType<typeof visibleAnchor>>(null);
  const focusState=useRef(focus);focusState.current=focus;
  const [atLatest, setAtLatest] = useState(true);
  const [newResponse,setNewResponse]=useState(false);
  const latestSeen=useRef({session:'',id:0});
  const [loadingOlder, setLoadingOlder] = useState(false);
  const olderLock = useRef(false);
  const [activeMessage, setActiveMessage] = useState<number | null>(null);
  const requestOlder = async () => {
    const view=node.current;
    if(!view || !more || busy || olderLock.current || focus) return;
    olderLock.current=true;setLoadingOlder(true);
    previous.current.height=view.scrollHeight;
    const top=view.getBoundingClientRect().top;
    const retained=Array.from(view.querySelectorAll<HTMLElement>('[data-message-id]')).find(el=>el.getBoundingClientRect().bottom>top);
    const id=retained?.getAttribute('data-message-id');
    prependAnchor.current=id&&/^\d+$/.test(id)?{session,id,offset:retained!.getBoundingClientRect().top-top}:null;
    try { await older(); } finally {olderLock.current=false;setLoadingOlder(false);}
  };
  const jumpToMessage = (id:number) => {
    const view=node.current,target=view?.querySelector<HTMLElement>(`[data-message-id="${id}"]`);
    if(!view||!target)return;
    view.scrollTop+=target.getBoundingClientRect().top-view.getBoundingClientRect().top-16;
    target.focus({preventScroll:true});setActiveMessage(id);
  };
  const resultVisible=!focus&&task?.session_id===session&&!!task.proposal_id&&['completed','failed','cancelled','blocked','budget_limited'].includes(task.state);
  const recorded=task ? hasRecordedTask(messages,task) : false;
  const handledFocus = useRef(0);
  const prependAnchor=useRef<{session:string;id:string;offset:number}|null>(null);
  const previous = useRef({
    session: "",
    first: 0,
    height: 0,
    nearBottom: true,
  });
  const resultLayout=useCallback(()=>{
    const view=node.current;if(!view)return;
    const prior=previous.current;
    if(!focus&&prior.nearBottom&&prior.height-view.scrollTop-view.clientHeight<48)view.scrollTop=view.scrollHeight;
    else if(!prior.nearBottom){
      const anchor=readingAnchor.current,retained=anchor?view.querySelector<HTMLElement>(`[data-message-id="${anchor.id}"]`):null;
      if(retained&&anchor)view.scrollTop+=retained.getBoundingClientRect().top-view.getBoundingClientRect().top-anchor.offset;
    }
    prior.height=view.scrollHeight;
    prior.nearBottom=view.scrollHeight-view.scrollTop-view.clientHeight<48;
    readingAnchor.current=visibleAnchor(view);
    setAtLatest(prior.nearBottom);
  },[focus]);
  useLayoutEffect(() => {
    const view = node.current;
    if (!view) return;
    const latest=messages.at(-1)?.id||0;
    if(latestSeen.current.session!==session)setNewResponse(false);
    else if(latest>latestSeen.current.id&&!previous.current.nearBottom)setNewResponse(true);
    latestSeen.current={session,id:latest};
    const prior = previous.current,
      first = messages[0]?.id || 0;
    const target = focus
      ? view.querySelector<HTMLElement>(`[data-message-id="${focus.message}"]`)
      : null;
    if (focus && target && handledFocus.current !== focus.ticket) {
      view.scrollTop +=
        target.getBoundingClientRect().top -
        view.getBoundingClientRect().top -
        Math.max(0, (view.clientHeight - target.offsetHeight) / 2);
      target.focus({ preventScroll: true });
      handledFocus.current = focus.ticket;
    } else if (prior.session !== session || !prior.first)
      view.scrollTop = view.scrollHeight;
    else if (first && first < prior.first) {
      const anchor=prependAnchor.current;
      const retained=anchor?.session===session ? view.querySelector<HTMLElement>(`[data-message-id="${anchor.id}"]`) : null;
      if(retained&&anchor)view.scrollTop+=retained.getBoundingClientRect().top-view.getBoundingClientRect().top-anchor.offset;
      else view.scrollTop += view.scrollHeight - prior.height;
      prependAnchor.current=null;
    }
    else if (prior.nearBottom) view.scrollTop = view.scrollHeight;
    const resized=!!viewSize.current.width&&(viewSize.current.width!==view.clientWidth||viewSize.current.height!==view.clientHeight);
    previous.current = {
      session,
      first,
      height: view.scrollHeight,
      nearBottom: resized?prior.nearBottom:view.scrollHeight - view.scrollTop - view.clientHeight < 48,
    };
    if(!viewSize.current.width)viewSize.current={width:view.clientWidth,height:view.clientHeight};
    if(!resized)readingAnchor.current=visibleAnchor(view);
    setAtLatest(previous.current.nearBottom);
    if (!focus) handledFocus.current = 0;
  }, [session, messages, more, focus, task, working, pendingMessage]);
  useEffect(()=>{
    const view=node.current;if(!view)return;
    const observer=new ResizeObserver(()=>{
      if(viewSize.current.width===view.clientWidth&&viewSize.current.height===view.clientHeight)return;
      const focus=focusState.current;
      const target=focus?view.querySelector<HTMLElement>(`[data-message-id="${focus.message}"]`):null;
      const anchor=readingAnchor.current,retained=anchor?view.querySelector<HTMLElement>(`[data-message-id="${anchor.id}"]`):null;
      viewSize.current={width:view.clientWidth,height:view.clientHeight};
      if(target)view.scrollTop+=target.getBoundingClientRect().top-view.getBoundingClientRect().top-Math.max(0,(view.clientHeight-target.offsetHeight)/2);
      else if(previous.current.nearBottom)view.scrollTop=view.scrollHeight;
      else if(retained&&anchor)view.scrollTop+=retained.getBoundingClientRect().top-view.getBoundingClientRect().top-anchor.offset;
      previous.current.height=view.scrollHeight;
      previous.current.nearBottom=view.scrollHeight-view.scrollTop-view.clientHeight<48;
      readingAnchor.current=visibleAnchor(view);setAtLatest(previous.current.nearBottom);
    });
    observer.observe(view);return()=>observer.disconnect();
  },[session]);
  return (
    <div className="conversation-container">
    <div
      ref={node}
      className="conversation-scroll"
      aria-label="Conversation messages"
      aria-busy={busy||loadingOlder}
      tabIndex={0}
      onWheel={event=>{if(event.deltaY<0&&(node.current?.scrollTop??100)<64)void requestOlder();}}
      onKeyDown={event=>{if(event.target===event.currentTarget&&['ArrowUp','PageUp','Home'].includes(event.key)&&(node.current?.scrollTop??100)<64)void requestOlder();}}
      onScroll={() => {
        const view = node.current;
        if (view) {
          if(viewSize.current.width!==view.clientWidth||viewSize.current.height!==view.clientHeight)return;
          readingAnchor.current=visibleAnchor(view);
          previous.current.nearBottom =
            view.scrollHeight - view.scrollTop - view.clientHeight < 48;
          setAtLatest(previous.current.nearBottom);
          if(previous.current.nearBottom)setNewResponse(false);
          const top=view.getBoundingClientRect().top;
          const visible=Array.from(view.querySelectorAll<HTMLElement>('.message.user[data-message-id]')).filter(el=>el.getBoundingClientRect().top<=top+view.clientHeight/2).at(-1);
          setActiveMessage(visible?Number(visible.dataset.messageId):null);
          if(view.scrollTop<64)void requestOlder();
        }
      }}
    >
      <div className="history-boundary" aria-live="polite" aria-atomic="true">
        {loadingOlder ? 'Loading earlier messages…' : more ? 'Scroll up for earlier messages' : messages.length ? 'Beginning of conversation' : ''}
      </div>
      <Transcript messages={messages} focused={focus?.message} project={project} session={session} openTask={openTask} busy={busy} currentTask={task?.session_id===session?task.task_id:undefined} layout={resultLayout}/>
      {!focus && !resultVisible && task?.session_id === session && (recorded ? <div className="conversation-task-recorded"><button onClick={inspect}>View task details</button></div> : <section className="conversation-task" aria-label="Latest task status">
        <div className="task-status-caption">Current task · latest service update</div>
        <Activity task={task} onReview={inspect} />
        <p>{taskExplanation(task.state,task.control)}</p>
        {!['waiting_review','waiting_approval'].includes(task.state) && <button onClick={inspect}>View task details</button>}
      </section>)}
      {pendingMessage&&<article className="message user pending-user-message" aria-label="Pending user message"><div className="message-content"><p style={{whiteSpace:'pre-wrap'}}>{pendingMessage}</p><small>Saved on this device · checking acceptance</small>{!working&&<button disabled={busy} onClick={retryPending}>Retry saved message</button>}</div></article>}
      {working&&<div className="chat-live-activity" role="status" aria-live="polite"><span className="activity-group-orb" aria-hidden="true"/>{working}</div>}
      {resultVisible&&task&&<TaskResult key={`${project}:${session}:${task.task_id}:${task.proposal_id}:${task.run_id}`} task={task} open={section=>openTask(task.task_id,section)} layout={resultLayout}/>}
    </div>
    <ConversationRail key={session} messages={messages} active={activeMessage} jump={jumpToMessage} more={more} />
    {!atLatest && !focus && <button className="jump-latest" onClick={()=>{
      const view=node.current;
      if(view){view.scrollTop=view.scrollHeight;previous.current.nearBottom=true;setAtLatest(true);setNewResponse(false);}
    }}>{newResponse?'↓ New response':'↓ Jump to latest'}</button>}
    </div>
  );
}

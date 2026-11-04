import type {EvidenceSection} from "./OutcomeSummary";
import HistoricalTask from "./HistoricalTask";
import InspectorPane from "./InspectorPane";
import ThemeControl from "./ThemeControl";
import * as catalog from "../../../packages/client/src/catalog.ts";
import { identifier } from "../../../packages/client/src/index.ts";
import { transport } from "./transport";
import { commands } from "./workbenchService";
import useWorkbench from "./useWorkbench";
import { stateLabel, taskProgress } from "./taskPresentation";
import Approval from "./Approval";
import ConversationHistory from "./ConversationHistory";
import Review from "./Review";
import RequestChanges from './RequestChanges';
import { useState,useRef } from "react";
import ChatFiles from './ChatFiles';
import ConnectionStatus from './ConnectionStatus';
import AttachmentInput,{type AttachmentHandle} from './AttachmentInput';
import WorkspaceOnboarding, { WorkspaceLocation } from "./WorkspaceOnboarding";
import OwnerSetup from "./OwnerSetup";
import SourceSetup from "./SourceSetup";
import RuntimeSetup from "./RuntimeSetup";
import SourceDelivery from "./SourceDelivery";
import Settings from "./Settings";
import ProviderCatalogue from "./ProviderCatalogue";
import CredentialStatus from "./CredentialStatus";
import ModelBrowser from "./ModelBrowser";
import ModelPicker, {type ModelChoice} from "./ModelPicker";
import {prepareModel} from "./modelPreparation";
import ModelBindingSetup from "./ModelBindingSetup";
import ChatSidebar from "./ChatSidebar";
import ProjectSwitcher from "./ProjectSwitcher";
import MessageSearch from "./MessageSearch";
export default function App() {
  const [historyView,setHistoryView]=useState<{id:string;project:string;session:string;section:EvidenceSection;ticket:number}|null>(null);
  const [chatListReset, setChatListReset] = useState(0);
  const [chatTitle, setChatTitle] = useState({
    project: "",
    session: "",
    title: "",
  });
  const [taskMode,setTaskMode]=useState<'chat'|'build'>(()=>{try{return localStorage.getItem('skyra-code.task-mode.v1')==='build'?'build':'chat';}catch{return 'chat';}});
  const [chatSending,setChatSending]=useState<{project:string;session:string}|null>(null);
  const attachmentInput=useRef<AttachmentHandle>(null);
  const [attachmentHost,setAttachmentHost]=useState<HTMLDivElement|null>(null);
  const [attached,setAttached]=useState<{project:string;session:string;ids:string[];blocked:boolean}|null>(null);
  const [settings, setSettings] = useState(false);
  const [settingsSection,setSettingsSection]=useState<'appearance'|'models'|'project'>('appearance');
  const [ownerSetup, setOwnerSetup] = useState(false);
  const [preferredProvider,setPreferredProvider]=useState<string|undefined>(undefined);
  const [approvedModel,setApprovedModel]=useState<{project:string;session:string;id:string}|null>(null);
  const [modelChoice,setModelChoice]=useState<{project:string;session:string;choice:ModelChoice|null}|null>(null);
  const [sourceSetup, setSourceSetup] = useState(false);
  const [runtimeSetup, setRuntimeSetup] = useState(false);
  const [onboarding, setOnboarding] = useState(() => {
    try {
      return !!localStorage.getItem("skyra-code.workspace-intent.v1");
    } catch {
      return false;
    }
  });
  const {
    openRegisteredProject,
    ready,
    loading,
    error,
    notice,
    projects,
    project,
    data,
    session,
    connection,
    messages,
    messageFocus,
    openMessage,
    latestMessages,
    more,
    jobs,
    task,
    draft,
    draftIssue,
    draftBlocked,
    draftReady,
    discardDraft,
    reloadDraft,
    pending,
    busy,
    tab,
    inspector,
    pendingCorrupt,
    preview,
    selected,
    eligible,
    current,
    setProject,
    setSession,
    setConnection,
    setDraft,
    setTab,
    setInspector,
    action,
    projectData,
    loadMessages,
    refreshTask,
    showTask,
    send,
    sendChat,
    retryChat,
    stopChat,
    pendingChat,
    chatActivity,
    withdrawPending,
  } = useWorkbench();
  const activeAttachments=attached?.project===project&&attached.session===session?attached:null;
  const draftSnapshot=useRef(draft);draftSnapshot.current=draft;
  const newChat = () =>
    void action(async () => {
      const p = project;
      const raw = catalog.object(
        await transport.post(`/v1/projects/${p}/conversations`),
      );
      const id = identifier(catalog.text(raw.conversation_id, 64));
      await projectData(p);
      if (current.current.project === p) {
        setSession(id);
        setChatListReset((value) => value + 1);
      }
    });
  const activeModel=modelChoice?.project===project&&modelChoice.session===session?modelChoice.choice:null;
  const activeHistory=historyView?.project===project&&historyView.session===session?historyView:null;
  function openTaskHistory(id:string,section:EvidenceSection='overview'){setHistoryView(old=>({id,project,session,section,ticket:(old?.ticket||0)+1}));setInspector(true);}
  return (
    <div className={`workbench ${inspector ? "" : "inspector-hidden"}`}>
      <aside className="sidebar">
        <a className="brand" href="#">
          <span className="brand-symbol" aria-hidden="true">
            &lt;/&gt;
          </span>
          <span>
            skyra<span className="brand-product">CODE</span>
          </span>
        </a>
        <button
          className="new-chat"
          disabled={!project || busy}
          onClick={newChat}
        >
          ＋ New chat
        </button>
        <button
          className="open-folder"
          disabled={!ready || busy}
          onClick={() => setOnboarding(true)}
        >
          ＋ Open project folder
        </button>
        <ProjectSwitcher
          projects={projects}
          project={project}
          busy={busy}
          select={setProject}
          openFolder={()=>setOnboarding(true)}
        />
        <MessageSearch
          key={`search-${project}`}
          project={project}
          name={
            projects.find((row) => row.id === project)?.name ||
            "Selected project"
          }
          busy={busy}
          choose={(result) => {
            setChatTitle({
              project,
              session: result.conversation_id,
              title: result.title,
            });
            openMessage(result.conversation_id, result.message_id);
          }}
        />
        <ChatSidebar
          key={project}
          project={project}
          session={session}
          busy={busy}
          refreshKey={String(messages.at(-1)?.id || 0)}
          resetKey={chatListReset}
          select={setSession}
          titleChanged={(title) => setChatTitle({ project, session, title })}
        />
        <div className="sidebar-bottom">
          <button className="settings-button" onClick={() => setSettings(true)}>
            ⚙ Settings
          </button>
          <small>
            <span className="connection-dot" />
            {ready ? "Connected locally" : "Connection required"}
          </small>
        </div>
      </aside>
      <main className="main">
        <header className="topbar">
          <span className="breadcrumb">
            {data?.project.name || "Your workspace"}
            <span>/</span>
            {session
              ? chatTitle.project === project && chatTitle.session === session
                ? chatTitle.title
                : "Chat"
              : "Get started"}
          </span>
          <button
            className="inspector-toggle"
            aria-label="Inspector details"
            aria-pressed={inspector}
            onClick={() => setInspector(!inspector)}
          >
            ▥ Details
          </button>
        </header>
        {preview && (
          <div className="preview-banner">
            Design preview · fixture data · no live model or project changes
          </div>
        )}
        <div className="conversation-heading">
          <h1>{session ? "Conversation" : "Your coding workspace"}</h1>
          <span className="mode-badge">
            {data?.project.mode === "full"
              ? "Full access"
              : data?.project.mode === "ask"
                ? "Ask for approval"
                : "Read only"}
          </span>
        </div>
        {error && (
          <div className="alert" role="alert">
            {error}
            {project&&data?.project.mode==='read_only'&&<button onClick={()=>{setSettingsSection('project');setSettings(true);}}>Project settings</button>}
          </div>
        )}
        {notice && (
          <div className="notice" role="status">
            {notice}
          </div>
        )}
        {!ready && !loading && (
          <section className="empty">
            <h2>Connect the native workbench</h2>
            <p>
              Open the Windows application and configure its private connection
              to the coding service. Credentials stay in the native host.
            </p>
            <code>%LOCALAPPDATA%\SkyraTech\CodingAgent\connection.json</code>
            <p>This app does not start a runner or grant filesystem access.</p>
          </section>
        )}
        {loading && <p className="empty">Connecting to your workspace…</p>}
        {ready && !session && !loading && (
          <section className="empty">
            <h2>
              {projects.length
                ? "Start a project session"
                : "No registered projects yet"}
            </h2>
            <p>
              {projects.length
                ? "Choose New chat to start a conversation."
                : "Choose Open project folder to start a chat."}
            </p>
          </section>
        )}
        {session && (
          <>
            {messageFocus?.session === session &&
              messageFocus.project === project && (
                <div className="search-context">
                  <span>Viewing a search result</span>
                  <button
                    disabled={busy}
                    onClick={() => void action(latestMessages)}
                  >
                    Back to latest
                  </button>
                </div>
              )}
            <ChatFiles key={'files:'+project+':'+session} project={project} chat={session}/>
            <ConversationHistory
              key={`${project}:${session}`}
              session={session}
              messages={messages}
              focus={
                messageFocus?.session === session &&
                messageFocus.project === project
                  ? messageFocus
                  : undefined
              }
              more={more}
              busy={busy}
              pendingMessage={pendingChat?.content}
              retryPending={()=>void action(retryChat)}
              working={chatActivity?.label||(chatSending?.project===project&&chatSending.session===session?'Preparing request…':undefined)}
              older={() => action(() => loadMessages(session, true), {preserveFeedback:true})}
              task={task}
              project={project}
              openTask={openTaskHistory}
              inspect={() => {
                setHistoryView(null);
                setInspector(true);
                setTab(task?.state === 'waiting_approval' ? 'approvals' : task?.state === 'waiting_review' ? 'changes' : 'overview');
              }}
            />
            <section className="composer"
              onDragOver={event=>{if(event.dataTransfer.types.includes('Files')){event.preventDefault();event.dataTransfer.dropEffect=taskMode==='chat'&&!busy&&!pending&&draftReady?'copy':'none';}}}
              onDrop={event=>{
                if(!event.dataTransfer.types.includes('Files'))return;
                event.preventDefault();const files=Array.from(event.dataTransfer.files),target=attachmentInput.current;
                void action(async()=>{if(taskMode!=='chat'||!target||busy||pending||!draftReady)throw new Error('Files can be attached to an available chat.');await target.files(files);});
              }}>
              <div className="attachment-preview-host" ref={setAttachmentHost}/>
              <label className="sr-only" htmlFor="goal">
                Coding task
              </label>
              <textarea
                id="goal"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onPaste={event=>{
                  if(taskMode!=='chat'||!attachmentInput.current)return;
                  const files=Array.from(event.clipboardData.files);
                  if(files.length){event.preventDefault();const target=attachmentInput.current;void action(()=>target.files(files));return;}
                  const text=event.clipboardData.getData('text/plain'),input=event.currentTarget;
                  const combined=draft.slice(0,input.selectionStart)+text+draft.slice(input.selectionEnd);
                  if(combined.length<=8000&&new TextEncoder().encode(combined).length<=12000)return;
                  event.preventDefault();const snapshot=draft,p=project,s=session;
                  void action(async()=>{await attachmentInput.current!.paste(combined);if(current.current.project===p&&current.current.session===s&&draftSnapshot.current===snapshot)setDraft('');});
                }}
                onKeyDown={e=>{if(e.key==='Enter'&&!e.nativeEvent.isComposing&&!e.shiftKey&&(taskMode==='chat'||e.ctrlKey||e.metaKey)){const button=e.currentTarget.closest('.composer')?.querySelector<HTMLButtonElement>('button.submit-message:not(:disabled)');if(button){e.preventDefault();button.click();}}}}
                disabled={busy&&(taskMode==='build'||!pendingChat&&chatActivity?.phase!=='generating') || !!pending || !draftReady}
                readOnly={draftBlocked}
                maxLength={8000}
                placeholder={taskMode==='chat'?"Ask about your project or describe an idea…":"Describe what to build…"}
              />
              <div className="composer-toolbar">
                {taskMode==='chat'&&!!session&&<AttachmentInput ref={attachmentInput} key={`attachments:${project}:${session}`} project={project} chat={session} previewHost={attachmentHost} disabled={busy||!!pending||!draftReady} changed={(ids,blocked)=>setAttached({project,session,ids,blocked})}/>}
                <label className="composer-mode"><span className="sr-only">Task mode</span><select aria-label="Task mode" value={taskMode} disabled={busy||!!pending} onChange={e=>{const value=e.target.value==='build'?'build':'chat';setTaskMode(value);localStorage.setItem('skyra-code.task-mode.v1',value);}}><option value="chat">Chat</option><option value="build">Build · advanced</option></select></label>
                <ModelPicker key={`model:${project}:${session}`} project={project} session={session} connections={eligible} bindings={data?.models||[]} connection={connection} approved={approvedModel?.project===project&&approvedModel.session===session?approvedModel.id:undefined} disabled={busy||!!pending}
                  changed={(choice,explicit)=>{setModelChoice({project,session,choice});if(explicit)setConnection(choice?.connectionId||'');}} />
                {chatActivity&&chatActivity.phase!=='inspecting'&&<button type="button" className="stop-response" aria-label="Stop response" disabled={busy} onClick={()=>void action(stopChat)}>■</button>}
                <button
                  className="primary submit-message"
                  aria-label={busy||chatActivity?'Working…':pending?'Reconcile / retry same request':taskMode==='chat'?'Send message':'Start task'}
                  title={pending?'Retry the same pending request':'Send message'}
                  disabled={
                    busy ||
                    !!chatActivity ||
                    pendingCorrupt ||
                    (!pending && (draftBlocked || !draftReady)) ||
                    (!draft.trim()&&!activeAttachments?.ids.length) ||
                    (taskMode==='chat'&&(!activeAttachments||activeAttachments.blocked)) ||
                    (!pending && !activeModel)
                  }
                  onClick={() => void action(async()=>{
                    if(pending){await send();return;}
                    if(!activeModel)throw new Error('Select a model first.');
                    if(taskMode==='chat'){
                      const p=project,id=session;
                      setChatSending({project:p,session:id});
                      try{
                        const provider=activeModel.model?await prepareModel(p,activeModel.model):selected?.template.provider;
                        if(!provider||!provider.startsWith('catalogue_'))throw new Error('Choose a catalogue model connected to your saved provider key.');
                        if(current.current.project!==p||current.current.session!==id)return;
                        await sendChat(provider,activeAttachments?.ids||[]);
                      }finally{setChatSending(null);}
                      return;
                    }
                    if(data?.project.mode==='read_only')throw new Error('This project is open, but coding execution is not configured yet. The current engine needs a supported test runtime before it can build or edit files. Review Project access in Settings.');
                    if(activeModel.connectionId){
                      if(activeModel.connectionId!==connection)throw new Error('Model access changed. Select the model again.');
                      await send();return;
                    }
                    if(!activeModel.model)throw new Error('Model configuration unavailable. Open Settings.');
                    const p=project,id=session;
                    const alias=await prepareModel(p,activeModel.model);
                    await projectData(p);
                    if(current.current.project!==p||current.current.session!==id)return;
                    setPreferredProvider(alias);setOwnerSetup(true);
                  })}
                >
                  <span aria-hidden="true">↑</span>
                </button>
              </div>
              <div className="draft-status">
                {draftIssue ? (
                  <p role="alert">{draftIssue}</p>
                ) : draft.length > 0 && !pending ? (
                  <small>Draft saved on this device</small>
                ) : null}
                {(draft.length > 0 || draftIssue) && !pending && (
                  <div>
                    <button disabled={busy} onClick={reloadDraft}>
                      Load saved draft
                    </button>
                    <button disabled={busy} onClick={discardDraft}>
                      Discard draft
                    </button>
                  </div>
                )}
              </div>
              {selected && taskMode==='build' && (
                <details className="composer-access">
                  <summary>Approved access details</summary>
                  <dl>
                    <dt>Model</dt>
                    <dd>
                      {data?.models.find(
                        (model) => model.binding === selected.template.provider,
                      )?.model || "Model metadata unavailable"}
                    </dd>
                    <dt>Work mode</dt>
                    <dd>
                      {selected.template.mode === "feature"
                        ? "Build"
                        : selected.template.mode === "repair"
                          ? "Repair"
                          : selected.template.mode}
                    </dd>
                    <dt>Execution</dt>
                    <dd>
                      {data?.project.mode === "full"
                        ? "Full access within approved scope"
                        : data?.project.mode === "ask"
                          ? "Ask for execution approval"
                          : "Read only"}
                    </dd>
                    <dt>Changes</dt>
                    <dd>
                      {selected.template.auto_accept
                        ? "Owner-approved automatic acceptance"
                        : "Review proposed changes before testing"}
                    </dd>
                    <dt>Budget</dt>
                    <dd>
                      {selected.template.max_calls} calls per task ·{" "}
                      {selected.remaining_calls} remaining
                    </dd>
                    <dt>Provider binding</dt>
                    <dd>{selected.template.provider}</dd>
                  </dl>
                  <button
                    disabled={busy || !!pending}
                    onClick={() => setSettings(true)}
                  >
                    Manage project access
                  </button>
                </details>
              )}
              {pending && (
                <p className="pending-note">
                  A durable request is pending. Reconcile it before creating
                  another intent. Request {pending.requestId}.
                  <button
                    disabled={busy}
                    onClick={() => void action(withdrawPending)}
                  >
                    Withdraw unsent request / recover existing task
                  </button>
                </p>
              )}
            </section>
            {taskMode==='build'&&<p className="composer-footnote">
              Work runs in the approved workspace. Snapshot completion does not
              promote source, commit or deploy.
            </p>}
          </>
        )}
      </main>
      {inspector && (
        <InspectorPane title={activeHistory?'Task details':'Task workspace'} close={()=>setInspector(false)}>
          {activeHistory?<HistoricalTask key={`${project}:${session}:${activeHistory.id}:${activeHistory.ticket}`} initialSection={activeHistory.section} id={activeHistory.id} project={project} session={session} goal={jobs.find(job=>job.id===activeHistory.id)?.goal} back={()=>setHistoryView(null)}/>:<>
          <div className="tabs" role="tablist" aria-label="Inspector">
            {(["overview", "changes", "approvals"] as const).map((t) => (
              <button
                role="tab"
                aria-selected={tab === t}
                key={t}
                onClick={() => setTab(t)}
              >
                {t[0].toUpperCase() + t.slice(1)}
                {t === "approvals" && !!data?.approvals.length && (
                  <span className="count">{data.approvals.length}</span>
                )}
              </button>
            ))}
          </div>
          {tab === "overview" && (
            <>
              <div className="section-caption">LATEST ENGINE SNAPSHOT</div>
              {task ? (
                <section className="task-card">
                  <span className={`status status-${task.state}`}>
                    {stateLabel(task)}
                  </span>
                  <h2>{task.phase.replaceAll("_", " ")}</h2>
                  <small>
                    Task {task.task_id.slice(0, 8)} · {task.origin}
                  </small>
                  <div
                    className="task-observation"
                    aria-label="Task progress observation"
                  >
                    {taskProgress(task).map((message) => (
                      <p key={message}>{message}</p>
                    ))}
                  </div>
                  <div className="metrics">
                    <div>
                      <strong>{task.calls}</strong>
                      <span>call reservations</span>
                    </div>
                    <div>
                      <strong>{task.steps}</strong>
                      <span>engine steps</span>
                    </div>
                  </div>
                  <RequestChanges key={task.task_id} task={task} recoveryOnly changed={async()=>{await refreshTask();await loadMessages(session);}}/>
                  <div className="button-row">
                    <button
                      disabled={busy}
                      onClick={() => void action(refreshTask)}
                    >
                      Refresh
                    </button>
                    <button
                      disabled={
                        busy ||
                        ["completed", "failed", "cancelled"].includes(
                          task.state,
                        ) ||
                        task.control === "cancel"
                      }
                      onClick={() =>
                        void action(async () => {
                          const id = session;
                          const result = await commands.cancel(
                            id,
                            task.task_id,
                          );
                          if (current.current.session === id)
                            showTask(result.task);
                          await loadMessages(id);
                        })
                      }
                    >
                      Cancel task
                    </button>
                  </div>
                  <button
                    disabled={busy}
                    onClick={() =>
                      void action(async () => {
                        await commands.observe(session, task.task_id);
                        await loadMessages(session);
                      })
                    }
                  >
                    Record status in history
                  </button>
                  {task.state === "completed" && task.run_id && (
                    <SourceDelivery
                      key={task.task_id}
                      task={task}
                      changed={refreshTask}
                    />
                  )}
                  {task.state === "waiting_review" && (
                    <button
                      className="primary"
                      onClick={() => setTab("changes")}
                    >
                      Review proposed changes →
                    </button>
                  )}
                </section>
              ) : (
                <div className="quiet-card">
                  <p>No task selected</p>
                  <small>
                    Submit a goal or select a task from this session.
                  </small>
                </div>
              )}
              <div className="section-caption">APPROVED CONTEXT</div>
              {selected ? (
                <section className="context-card">
                  <dl>
                    <dt>Workspace</dt>
                    <dd>{selected.template.resource}</dd>
                    <dt>Provider binding</dt>
                    <dd>{selected.template.provider}</dd>
                    <dt>Protected tests</dt>
                    <dd>{selected.template.profile}</dd>
                    <dt>Proposal review</dt>
                    <dd>
                      {selected.template.auto_accept
                        ? "Owner-enabled automatic"
                        : "Owner review required"}
                    </dd>
                    <dt>Reservation</dt>
                    <dd>
                      {selected.template.max_calls} calls / task ·{" "}
                      {selected.remaining_calls} remaining
                    </dd>
                  </dl>
                  {selected.template.skills.map((s) => (
                    <span className="skill" key={s}>
                      {s}
                    </span>
                  ))}
                </section>
              ) : (
                <p className="muted">
                  Select an approved connection to see its scope.
                </p>
              )}
              <div className="section-caption">
                SELECTED FILES{" "}
                <span>{selected?.template.files.length || 0}</span>
              </div>
              <div className="file-list">
                {selected?.template.files.map((path) => (
                  <div key={path}>
                    <span>⌑</span>
                    <code>{path}</code>
                  </div>
                ))}
              </div>
              <div className="section-caption">SESSION TASKS</div>
              <div className="task-list">
                {jobs.map((j) => (
                  <button
                    key={j.id}
                    onClick={() => openTaskHistory(j.id)}
                  >
                    <span className="task-list-dot" />
                    <span>
                      {j.goal}
                      <small>
                        {j.state} · {j.calls} calls
                      </small>
                    </span>
                  </button>
                ))}
              </div>
            </>
          )}
          {tab === "changes" &&
            (task?.proposal_id ? (
              <Review key={`${task.task_id}:${task.proposal_id}:${task.state}:${task.phase}`} task={task} changed={async()=>{await refreshTask();await loadMessages(session);}} />
            ) : (
              <div className="quiet-card">
                <p>No proposal yet</p>
                <small>Generated changes will appear here for review.</small>
              </div>
            ))}
          {tab === "approvals" && (
            <>
              <p className="approval-note">
                Project-wide pending actions. Inspect each exact action before
                approving; approval does not widen project policy.
              </p>
              {data?.approvals.length ? (
                data.approvals.map((a) => (
                  <Approval key={a.id} approval={a} changed={refreshTask} />
                ))
              ) : (
                <div className="quiet-card">
                  <p>No pending action approvals</p>
                </div>
              )}
            </>
          )}
          <footer className="inspector-footer">
            LOCAL WORKSPACE<span>Native secrets · scoped execution</span>
          </footer>
          </>}
        </InspectorPane>
      )}
      <footer className="statusbar">
        <span>
          <i />
          <ConnectionStatus configured={ready}/>
          <span className="separator">/</span>
          {data?.project.name || "No project selected"}
        </span>
        <span>
          {task ? stateLabel(task) : "Ready when you are"}
          <span className="separator">/</span>Skyra Tech
        </span>
      </footer>
      {settings && (
        <Settings initialSection={settingsSection} close={() => {setSettings(false);setSettingsSection('appearance');}}
          appearance={<ThemeControl/>}
          providers={<><ProviderCatalogue/><CredentialStatus/></>}
          models={<><ModelBrowser runtimeModels={data?.models}/>{project&&<ModelBindingSetup key={project} project={project} changed={()=>projectData(project)} reviewAccess={alias=>{setPreferredProvider(alias);setSettings(false);setOwnerSetup(true);}}/>}</>}
          project={<>
          <h3>Project & execution</h3>
          <p className="muted">
            Prepare source, verify tools and approve access for the selected
            project.
          </p>
          <WorkspaceLocation project={project} />
          <button
            className="open-folder"
            disabled={!ready || !project || busy}
            onClick={() => {
              setSettings(false);
              setRuntimeSetup(true);
            }}
          >
            Activate runtime and tests
          </button>
          <button
            className="open-folder"
            disabled={!ready || !project || busy}
            onClick={() => {
              setSettings(false);
              setSourceSetup(true);
            }}
          >
            Prepare source and tests
          </button>
          <button
            className="open-folder"
            disabled={!ready || !project || busy}
            onClick={() => {
              setSettings(false);
              setPreferredProvider(undefined);
              setOwnerSetup(true);
            }}
          >
            Configure coding access
          </button>
        </>}/>
      )}
      {onboarding && (
        <WorkspaceOnboarding
          close={() => setOnboarding(false)}
          registered={openRegisteredProject}
        />
      )}
      {ownerSetup && (
        <OwnerSetup
          initialProvider={preferredProvider}
          project={project}
          close={() => setOwnerSetup(false)}
          approved={async (id) => {
            await projectData(project);
            setConnection(id);
            setApprovedModel({project,session,id});
          }}
        />
      )}
      {sourceSetup && (
        <SourceSetup project={project} close={() => setSourceSetup(false)} />
      )}
      {runtimeSetup && (
        <RuntimeSetup
          project={project}
          close={() => setRuntimeSetup(false)}
          activated={async () => {
            await projectData(project);
          }}
        />
      )}
    </div>
  );
}

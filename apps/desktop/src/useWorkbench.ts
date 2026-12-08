import { useEffect, useRef, useState } from "react";
import * as catalog from "../../../packages/client/src/catalog.ts";
import type { CodingTask } from "../../../packages/client/src/tasks.ts";
import { identifier } from "../../../packages/client/src/index.ts";
import { readiness, ServiceError, transport, preview } from "./transport";
import { commands, tasks } from "./workbenchService";
import {execution,executionNotice,stoppedNotice} from './chatExecution';
import {chatKey,parseIntent,saveIntent,type ChatIntent} from './chatJournal';
import {clearSelectedAttachments} from './attachments';
import { pendingKey, saved, type Pending } from "./sessionJournal";
import {
  readDraft,
  writeDraft,
  draftKey,
  draftFingerprint,
  clearSubmittedDraft,
} from "./draftStore";

type MessageFocus = {
  project: string;
  session: string;
  message: number;
  ticket: number;
};

export default function useWorkbench() {
  const [ready, setReady] = useState(false),
    [loading, setLoading] = useState(true),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const [projects, setProjects] = useState<catalog.Project[]>([]),
    [project, setProject] = useState("");
  const [data, setData] = useState<ReturnType<typeof catalog.dashboard> | null>(
      null,
    ),
    [connections, setConnections] = useState<catalog.Connection[]>([]);
  const [session, setSession] = useState(""),
    [connection, setConnection] = useState(""),
    [messages, setMessages] = useState<catalog.Message[]>([]),
    [more, setMore] = useState(false);
  const [jobs, setJobs] = useState<catalog.Job[]>([]),
    [task, setTask] = useState<CodingTask | null>(null);
  const [draft, setDraft] = useState(""),
    [pending, setPending] = useState<Pending | null>(null),
    [busy, setBusy] = useState(false),
    [tab, setTab] = useState<"overview" | "changes" | "approvals">("overview");
  const [draftIssue, setDraftIssue] = useState("");
  const [draftBlocked, setDraftBlocked] = useState(false);
  const draftScope = useRef({
    project: "",
    session: "",
    raw: null as string | null,
  });
  type ChatWork={project:string;session:string;phase:'inspecting'|'generating'|'checking';label:string};
  const [chatRuns,setChatRuns]=useState<Map<string,ChatWork>>(()=>new Map());
  const chatActivity=chatRuns.get(chatKey(project||'none',session||'none'))||null;
  const chatRunsRef=useRef(chatRuns);chatRunsRef.current=chatRuns;
  function setChatWork(value:ChatWork){setChatRuns(previous=>new Map(previous).set(chatKey(value.project,value.session),value));}
  const [localSubmission,setLocalSubmission]=useState<{project:string;session:string;content:string;request_id:string}|null>(null);
  const pendingChat=localSubmission?.project===project&&localSubmission.session===session?localSubmission:null;
  function endChatWork(scope:{project:string;session:string}){setChatRuns(previous=>{const next=new Map(previous);next.delete(chatKey(scope.project,scope.session));return next;});}
  const [pendingCorrupt, setPendingCorrupt] = useState(false);
  const [inspector, setInspector] = useState(false);
  const current = useRef({ project: "", session: "" }),
    gate = useRef(false),
    epoch = useRef(0);
  const [messageFocus, setMessageFocus] = useState<MessageFocus | null>(null);
  const focusRef = useRef<MessageFocus | null>(null),
    focusTicket = useRef(0),
    messageGeneration = useRef(0),
    loadedWindow = useRef(0);
  const selectedTask = useRef<string | null>(null);
  const selection = useRef<{ project?: string; session?: string }>((() => {
    try {
      const raw = localStorage.getItem("skyra-code.selection.v1");
      if (raw) return JSON.parse(raw);
    } catch {}
    return {};
  })());
  current.current = { project, session };
  function restoreLocalDraft(p: string, id: string) {
    draftScope.current = { project: p, session: id, raw: null };
    try {
      const stored = readDraft(p, id);
      draftScope.current.raw = stored.raw;
      setDraft(stored.value?.text || "");
      setDraftBlocked(false);
      setDraftIssue("");
    } catch {
      setDraft("");
      setDraftBlocked(true);
      setDraftIssue(
        "Saved local draft is invalid or unavailable. Existing data was preserved.",
      );
    }
  }
  function editDraft(value: string) {
    const scope = draftScope.current;
    if (
      pending ||
      draftBlocked ||
      scope.project !== current.current.project ||
      scope.session !== current.current.session ||
      !scope.session
    )
      return;
    setDraft(value);
    try {
      scope.raw = writeDraft(scope.project, scope.session, value, scope.raw);
      setDraftIssue("");
    } catch {
      setDraftBlocked(true);
      setDraftIssue(
        "Local draft could not be saved. Load the saved draft or discard it before continuing; copy your current text first.",
      );
    }
  }
  function discardDraft() {
    if (pending) return;
    const { project: p, session: id } = current.current;
    try {
      localStorage.removeItem(draftKey(p, id));
      draftScope.current = { project: p, session: id, raw: null };
      setDraft("");
      setDraftIssue("");
      setDraftBlocked(false);
    } catch {
      setDraftIssue(
        "Local draft could not be cleared. Existing data was preserved.",
      );
    }
  }
  function reloadDraft() {
    if (!pending && current.current.session)
      restoreLocalDraft(current.current.project, current.current.session);
  }
  useEffect(() => {
    if (!session || !project) return;
    const changed = (event: StorageEvent) => {
      if (
        event.key === draftKey(project, session) &&
        event.newValue !== draftScope.current.raw
      ) {
        setDraftBlocked(true);
        setDraftIssue(
          "Another window changed the saved draft. Copy your current text before loading the saved version.",
        );
      }
    };
    window.addEventListener("storage", changed);
    return () => window.removeEventListener("storage", changed);
  }, [project, session]);
  function showTask(value: CodingTask | null) {
    selectedTask.current = value?.task_id || null;
    setTask(value);
  }
  const selected = connections.find((c) => c.id === connection);
  const eligible = connections.filter(
    (c) =>
      c.credential_matches &&
      c.state === "active" &&
      c.remaining_calls >= c.template.max_calls &&
      c.expires > Date.now() / 1000 + 60,
  );
  useEffect(() => {
    const compact = () => {
      if (window.innerWidth < 980) setInspector(false);
    };
    compact();
    window.addEventListener("resize", compact);
    return () => window.removeEventListener("resize", compact);
  }, []);
  const refreshReadiness = async () => {
    try {
      const r = await readiness();
      setReady(r.configured);
      if (r.configured) {
        try {
          const p = catalog.projects(await transport.get("/v1/projects"));
          setProjects(p);
          setProject((prev) => {
            if (prev && p.some((item) => item.id === prev)) return prev;
            return p.find((item) => item.id === selection.current.project)?.id || p[0]?.id || "";
          });
        } catch {}
      }
    } catch {
      setReady(false);
    }
  };

  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const probe = async () => {
      try {
        const r = await readiness();
        if (!live) return;
        setReady(r.configured);
        if (r.configured) {
          try {
            const p = catalog.projects(await transport.get("/v1/projects"));
            if (live) {
              setProjects(p);
              setProject((prev) => {
                if (prev && p.some((item) => item.id === prev)) return prev;
                return p.find((item) => item.id === selection.current.project)?.id || p[0]?.id || "";
              });
            }
          } catch {}
        }
      } catch (e) {
        if (live) setReady(false);
      } finally {
        if (live) {
          setLoading(false);
          timer = setTimeout(probe, 4000);
        }
      }
    };
    void probe();
    return () => {
      live = false;
      if (timer) clearTimeout(timer);
    };
  }, []);

  async function projectData(id: string) {
    const [d, c] = await Promise.all([
      transport.get(`/v1/projects/${identifier(id)}/dashboard`),
      transport.get(`/v1/projects/${identifier(id)}/coding-connections`),
    ]);
    const parsed = catalog.dashboard(d);
    if (parsed.project.id !== id) throw new Error("Project response mismatch");
    if (current.current.project === id) {
      setData(parsed);
      setConnections(catalog.connections(c));
      setError("");
    }
    return parsed;
  }
  useEffect(() => {
    const sequence = ++epoch.current;
    setData(null);
    setConnections([]);
    setSession("");
    setConnection("");
    showTask(null);
    setMessages([]);
    setJobs([]);
    setError("");
    setNotice("");
    if (!project) return;
    void projectData(project)
      .then(async (d) => {
        let candidate =
          selection.current.project === project
            ? selection.current.session
            : undefined;
        if (candidate && !d.sessions.some((row) => row.id === candidate)) {
          try {
            catalog.chatInfo(
              await transport.get(
                `/v1/projects/${identifier(project)}/chats/${identifier(candidate)}`,
              ),
              project,
              candidate,
            );
          } catch {
            candidate = undefined;
          }
        }
        if (epoch.current === sequence)
          setSession(candidate || d.sessions[0]?.id || "");
      })
      .catch((e) => {
        if (epoch.current === sequence) setError(String(e));
      });
  }, [project]);
  useEffect(() => {
    if (
      data?.project.id === project &&
      data.sessions.some((s) => s.id === session)
    ) {
      selection.current = { project, session };
      try {
        localStorage.setItem(
          "skyra-code.selection.v1",
          JSON.stringify(selection.current),
        );
      } catch {
        /* Non-authoritative display preference only. */
      }
    }
  }, [project, session, data]);
  const connectionChoice=useRef({scope:'',explicit:false,value:''});
  useEffect(() => {
    if(!project||!session||pending)return;
    const scope=`skyra.code.chat-model-choice.v1.${project}.${session}`;
    if(connectionChoice.current.scope!==scope){
      let value='';let explicit=false;
      try{const raw=localStorage.getItem(scope);if(raw!==null){explicit=true;const saved=JSON.parse(raw);if(typeof saved.connection_id==='string'&&saved.connection_id.length<=64)value=saved.connection_id;}}
      catch{explicit=true;}
      connectionChoice.current={scope,explicit,value};
    }
    const choice=connectionChoice.current;
    // A missing/expired saved grant must not silently select a different model.
    setConnection(choice.explicit?(eligible.find(c=>c.id===choice.value)?.id||''):
      (eligible.find(c=>c.id===connection)?.id||eligible[0]?.id||''));
  }, [project,session,connections,pending]);
  function chooseConnection(id:string){
    if(pending||!project||!session||current.current.project!==project||current.current.session!==session)return;
    const scope=`skyra.code.chat-model-choice.v1.${project}.${session}`;
    connectionChoice.current={scope,explicit:true,value:id};setConnection(id);
    try{localStorage.setItem(scope,JSON.stringify({connection_id:id}));}catch{setNotice('Model choice is active but could not be saved on this device.');}
  }

  const messageCursor = useRef({ session: "", before: 0, oldest: 0 });
  async function loadMessages(id: string, append = false) {
    const generation = messageGeneration.current,
      scopeProject = current.current.project;
    const focus = focusRef.current;
    if (!append && focus?.session === id && focus.project === scopeProject) {
      if (loadedWindow.current === focus.ticket) return;
      let raw: unknown;
      try {
        raw = await transport.get(
          `/v1/conversations/${identifier(id)}/message-window?message=${focus.message}&limit=20`,
        );
      } catch (e) {
        if (!(e instanceof ServiceError) || e.code !== "response_too_large")
          throw e;
        raw = await transport.get(
          `/v1/conversations/${identifier(id)}/message-window?message=${focus.message}&limit=1`,
        );
      }
      const page = catalog.messageWindow(raw, scopeProject, id, focus.message);
      if (
        current.current.session === id &&
        current.current.project === scopeProject &&
        messageGeneration.current === generation &&
        focusRef.current?.ticket === focus.ticket
      ) {
        setMessages(page.messages);
        setMore(page.more);
        messageCursor.current = {
          session: id,
          before: page.before,
          oldest: page.messages[0]?.id || 0,
        };
        loadedWindow.current = focus.ticket;
        selection.current = { project: scopeProject, session: id };
        try {
          localStorage.setItem(
            "skyra-code.selection.v1",
            JSON.stringify(selection.current),
          );
        } catch {
          /* Display selection never authorizes work. */
        }
      }
      return;
    }
    const cursor = messageCursor.current;
    const before = append && cursor.session === id ? cursor.before : 0;
    if (append && !before) return;
    let raw: unknown;
    try {
      raw = await transport.get(
        `/v1/conversations/${identifier(id)}/message-page?before=${before}&limit=20`,
      );
    } catch (e) {
      if (!(e instanceof ServiceError) || e.code !== "response_too_large")
        throw e;
      raw = await transport.get(
        `/v1/conversations/${identifier(id)}/message-page?before=${before}&limit=1`,
      );
    }
    const page = catalog.messagePage(raw);
    if (before && page.messages.some((row) => row.id >= before))
      throw new Error("Message cursor mismatch");
    if (
      current.current.session === id &&
      current.current.project === scopeProject &&
      messageGeneration.current === generation
    ) {
      setMessages((old) =>
        [
          ...old,
          ...page.messages.filter((m) => !old.some((p) => p.id === m.id)),
        ].sort((a, b) => a.id - b.id),
      );
      const currentPage = messageCursor.current;
      const oldest = page.messages[0]?.id || 0;
      // Refreshes retain older loaded pages and their cursor; late responses cannot regress it.
      if (
        currentPage.session !== id ||
        !currentPage.oldest ||
        (oldest && oldest <= currentPage.oldest)
      ) {
        messageCursor.current = { session: id, before: page.before, oldest };
        setMore(page.more);
      }
    }
  }
  function openMessage(id: string, message: number) {
    void action(async () => {
      identifier(id);
      if (!Number.isSafeInteger(message) || message < 1)
        throw new Error("Invalid message selection");
      const focus = {
        project: current.current.project,
        session: id,
        message,
        ticket: ++focusTicket.current,
      };
      messageGeneration.current++;
      loadedWindow.current = 0;
      focusRef.current = focus;
      setMessageFocus(focus);
      if (current.current.session === id) await loadMessages(id);
      else setSession(id);
    });
  }
  async function latestMessages() {
    const id = current.current.session;
    if (!id) return;
    messageGeneration.current++;
    loadedWindow.current = 0;
    focusRef.current = null;
    setMessageFocus(null);
    messageCursor.current = { session: id, before: 0, oldest: 0 };
    setMessages([]);
    setMore(false);
    await loadMessages(id);
  }
  async function loadHistory(id: string) {
    const rows = catalog.history(
      await transport.get(`/v1/conversations/${identifier(id)}/coding-history`),
    );
    if (current.current.session === id) setJobs(rows);
    return rows;
  }
  useEffect(() => {
    let live = true;
    messageGeneration.current++;
    loadedWindow.current = 0;
    if (
      focusRef.current?.session !== session ||
      focusRef.current?.project !== project
    ) {
      focusRef.current = null;
      setMessageFocus(null);
    }
    setMore(false);
    messageCursor.current = { session: "", before: 0, oldest: 0 };
    setMessages([]);
    setJobs([]);
    showTask(null);
    setDraft("");
    setDraftIssue("");
    setDraftBlocked(false);
    draftScope.current = { project: "", session: "", raw: null };
    setPending(null);
    setPendingCorrupt(false);
    setError("");
    setNotice("");
    if (!session) return;
    restoreLocalDraft(project, session);
    try {
      const record = saved(session);
      if (record) {
        setPending(record);
        setDraft(record.goal);
        setConnection(record.connection);
      }
    } catch {
      setPendingCorrupt(true);
      setError(
        "The saved request cannot be read. Inspect local session storage before submitting another task.",
      );
    }
    void Promise.all([loadMessages(session), loadHistory(session)])
      .then(async ([, rows]) => {
        if (rows[0]) {
          try {
            const t = await tasks.task(rows[0].id);
            if (
              live &&
              !selectedTask.current &&
              current.current.session === session &&
              t.session_id === session
            )
              showTask(t);
          } catch {
            /* Legacy history remains readable; it is not a delegated command. */
          }
        }
      })
      .catch((e) => {
        if (live) setError(String(e));
      });
    return () => {
      live = false;
    };
  }, [session]);

  async function refreshTask() {
    const id = current.current.session,
      p = current.current.project,
      taskId = task?.task_id;
    if (taskId) {
      const next = await tasks.task(taskId);
      if (
        selectedTask.current === taskId &&
        current.current.session === id &&
        next.session_id === id
      )
        showTask(next);
    }
    await Promise.all([loadHistory(id), projectData(p)]);
  }
  useEffect(() => {
    if (!task || ["completed", "failed", "cancelled"].includes(task.state))
      return;
    let live = true,
      timer: ReturnType<typeof setTimeout>;
    const id = task.task_id,
      s = session;
    async function poll() {
      try {
        const next = await tasks.task(id);
        if (
          !live ||
          selectedTask.current !== id ||
          current.current.session !== s
        )
          return;
        showTask(next);
        await Promise.all([
          loadHistory(s),
          projectData(current.current.project),
        ]);
      } catch (e) {
        if (live)
          setError(
            e instanceof Error
              ? e.message
              : "Status unavailable; last snapshot retained.",
          );
      }
      if (live) timer = setTimeout(poll, 3000);
    }
    timer = setTimeout(poll, 1500);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [task?.task_id, task?.state, session]);

  async function action(operation: () => Promise<void>, options: {preserveFeedback?: boolean} = {}) {
    if (gate.current) return;
    gate.current = true;
    setBusy(true);
    if(!options.preserveFeedback) {
      setError("");
      setNotice("");
    }
    try {
      await operation();
    } catch (e) {
      setError(
        e instanceof Error
          ? e.message
          : "Operation failed; reconcile before retrying.",
      );
    } finally {
      gate.current = false;
      setBusy(false);
    }
  }
  async function adopt(
    receipt: { task: CodingTask },
    id: string,
    snapshot?: string,
  ) {
    localStorage.removeItem(pendingKey(id));
    try {
      await clearSubmittedDraft(receipt.task.project_id, id, snapshot);
    } catch {
      /* Optional draft cleanup cannot invalidate admitted work. */
    }
    if (
      current.current.session !== id ||
      current.current.project !== receipt.task.project_id
    )
      return;
    setPending(null);
    restoreLocalDraft(receipt.task.project_id, id);
    if (focusRef.current) {
      messageGeneration.current++;
      loadedWindow.current = 0;
      focusRef.current = null;
      setMessageFocus(null);
      messageCursor.current = { session: id, before: 0, oldest: 0 };
      setMessages([]);
      setMore(false);
    }
    showTask(receipt.task);
    setNotice(
      "Task submitted. The configured background runner executes it; closing this window does not cancel work.",
    );
    await Promise.all([
      loadMessages(id),
      loadHistory(id),
      projectData(current.current.project),
    ]);
  }
  async function withdrawPending() {
    if (!pending) return;
    const id = session;
    const result = await commands.withdraw(
      pending.connection,
      id,
      pending.requestId,
    );
    if (result.command) {
      await adopt(result.command, id, pending.draft_sha256);
      return;
    }
    localStorage.removeItem(pendingKey(id));
    if (current.current.session !== id) return;
    setPending(null);
    try {
      const stored = readDraft(current.current.project, id);
      if (stored.value && stored.value.text !== pending.goal) {
        setDraftBlocked(true);
        setDraftIssue(
          "A different saved draft exists. Copy this request text before loading or discarding the saved draft.",
        );
      } else {
        draftScope.current.raw = writeDraft(
          current.current.project,
          id,
          pending.goal,
          stored.raw,
        );
        setDraftBlocked(false);
        setDraftIssue("");
      }
    } catch {
      setDraftBlocked(true);
      setDraftIssue(
        "The request was withdrawn, but local draft recovery needs attention.",
      );
    }
    setNotice(
      "The unsent intent is sealed in the service. Delayed retries cannot create a task. You can edit this draft and submit a new request.",
    );
    await loadMessages(id);
  }
  async function finishChat(scope:{project:string;session:string},key:string,intent:{content:string;request_id:string;draft_sha256?:string},state:string,failure?:string){
    if(!['completed','failed','interrupted'].includes(state))throw new Error('Unknown chat response state.');
    endChatWork(scope);
    const saved=localStorage.getItem(key);
    if(!saved||parseIntent(saved).request_id!==intent.request_id)return;
    if(state==='completed')await clearSubmittedDraft(scope.project,scope.session,intent.draft_sha256);
    if(state!=='completed'&&(current.current.project!==scope.project||current.current.session!==scope.session))return;
    if(localStorage.getItem(key)===saved)localStorage.removeItem(key);
    if(current.current.project===scope.project&&current.current.session===scope.session){
      await loadMessages(scope.session);
      if(state==='completed'&&draftScope.current.project===scope.project&&draftScope.current.session===scope.session&&readDraft(scope.project,scope.session).raw===null){
        draftScope.current={...scope,raw:null};setDraft('');setDraftIssue('');setDraftBlocked(false);
      }
      setNotice(executionNotice(state,failure));
    }
  }
  useEffect(()=>{
    let live=true,timer:ReturnType<typeof setTimeout>;
    async function observeOtherChats(){
      for(const scope of chatRunsRef.current.values()){
        if(!live)return;
        if(scope.phase==='inspecting'||current.current.project===scope.project&&current.current.session===scope.session)continue;
        try{
          const key=chatKey(scope.project,scope.session),raw=localStorage.getItem(key);if(!raw)continue;
          const intent=parseIntent(raw);if(!intent.turn_id)continue;
          const result=await execution(transport,scope,intent.turn_id,'status');if(!live)return;
          if(['completed','failed','interrupted'].includes(result.state))await finishChat(scope,key,intent,result.state,result.failure);
        }catch{/* Observation never resubmits, switches chats or overwrites another chat's feedback. */}
      }
      if(live)timer=setTimeout(observeOtherChats,2000);
    }
    timer=setTimeout(observeOtherChats,2000);return()=>{live=false;clearTimeout(timer);};
  },[]);
  useEffect(()=>{
    if(!chatActivity||chatActivity.phase!=='generating')return;
    const scope={project:chatActivity.project,session:chatActivity.session};
    let live=true,timer:ReturnType<typeof setTimeout>;
    async function pollActivity(){
      try{if(live&&current.current.project===scope.project&&current.current.session===scope.session)await loadMessages(scope.session);}catch{/* Recovery reports connection failures; keep the last evidence visible. */}
      if(live)timer=setTimeout(pollActivity,900);
    }
    timer=setTimeout(pollActivity,500);
    return()=>{live=false;clearTimeout(timer);};
  },[chatActivity?.project,chatActivity?.session,chatActivity?.phase]);
  useEffect(()=>{
    if(!project||!session||busy)return;
    const scope={project,session},key=chatKey(project,session);
    let live=true,timer:ReturnType<typeof setTimeout>,lookups=0;
    async function recover(){
      try{
        const raw=localStorage.getItem(key);if(!raw)return;
        let intent:ChatIntent;try{intent=parseIntent(raw);}catch{if(live){endChatWork(scope);setError('The saved message is invalid. It was preserved without sending anything.');}return;}
        if(!intent||typeof intent.content!=='string'||typeof intent.request_id!=='string')throw new Error('Invalid saved chat');
        if(!intent.turn_id){
          setLocalSubmission({...scope,content:intent.content,request_id:intent.request_id});
          const found=await transport.get(`/v1/conversations/${identifier(session)}/model-turns`) as {turns:{id:string;request_id:string}[]};
          const turn=found.turns.find(row=>row.request_id===intent.request_id);
          if(!live)return;
          if(!turn){if(++lookups<6){setChatWork({...scope,phase:'checking',label:'Checking submitted message…'});timer=setTimeout(recover,1500);}else{endChatWork(scope);setError('The message was not accepted. Its draft and request are preserved; try sending it again.');}return;}
          intent.turn_id=identifier(turn.id);saveIntent(key,intent,raw);
        }
        await loadMessages(session);setLocalSubmission(value=>value?.request_id===intent.request_id?null:value);
        await clearSubmittedDraft(project,session,intent.draft_sha256);
        if(intent.attachment_ids?.length)try{await clearSelectedAttachments(project,session,intent.attachment_ids);}catch{/* Admission remains valid if optional local cleanup is unavailable. */}
        if(current.current.project===project&&current.current.session===session&&readDraft(project,session).raw===null){draftScope.current={...scope,raw:null};setDraft('');}
        setChatWork({...scope,phase:'checking',label:'Checking response…'});
        let result=await execution(transport,scope,intent.turn_id,'status');
        if(!live)return;
        if(result.project!==project||result.conversation!==session)throw new Error('Chat response scope mismatch.');
        setError('');
        if(['planned','generating'].includes(result.state)&&intent.dispatch_authorized===true){result=await execution(transport,scope,intent.turn_id,'start');if(!live)return;if(result.project!==project||result.conversation!==session)throw new Error('Chat response scope mismatch.');}
        if(['completed','failed','interrupted'].includes(result.state)){await finishChat(scope,key,intent,result.state,result.failure);return;}
        if(result.state==='planned'&&['queued','running'].includes(result.scheduling)){setChatWork({...scope,phase:'generating',label:'Queued for execution…'});timer=setTimeout(recover,1500);}
        else if(result.state==='generating'){const uncertain=result.scheduling==='unobserved';setChatWork({...scope,phase:uncertain?'checking':'generating',label:uncertain?'Checking a response from a previous host session…':'Preparing response…'});if(uncertain)setError('The current host cannot confirm this earlier execution. It will not replay it. Use Stop before starting a replacement request.');else setNotice('');timer=setTimeout(recover,uncertain?5000:1500);}
        else if(result.state==='planned'){endChatWork(scope);setNotice('Your saved message is ready. Restore it and send again to continue the same request.');}
      }catch{if(live){setChatWork({...scope,phase:'checking',label:'Reconnecting to response…'});setError('Response status is temporarily unavailable. The request is preserved.');timer=setTimeout(recover,2500);}}
    }
    void recover();return()=>{live=false;clearTimeout(timer);};
  },[project,session,busy]);
  async function sendChat(provider:string,attachmentIds:string[]=[],retrySaved=false) {
    if(draftBlocked||pending||pendingCorrupt)throw new Error('Resolve the saved draft or pending task first.');
    if(!navigator.locks)throw new Error('Chat requires Windows WebView2 Web Locks support.');
    const scope={...current.current};
    const priorRaw=localStorage.getItem(chatKey(scope.project,scope.session));
    const prior=priorRaw?parseIntent(priorRaw):null;
    const text=retrySaved&&prior?prior.content:draft.trim()?draft:'Please inspect the attached files.';
    const key=chatKey(scope.project,scope.session);
    setChatWork({...scope,phase:'inspecting',label:'Sending message…'});
    try{await navigator.locks.request(key,async()=>{
      const raw=localStorage.getItem(key);
      const intent:ChatIntent=raw?parseIntent(raw):{provider,content:text,mode:'chat',attachment_ids:attachmentIds,request_id:crypto.randomUUID(),dispatch_authorized:true,draft_sha256:await draftFingerprint(draftScope.current.raw)};
      if(!intent||typeof intent.request_id!=='string'||!intent.request_id||intent.provider!==provider||intent.content!==text||intent.mode!=='chat'||intent.dispatch_authorized!==true||JSON.stringify(intent.attachment_ids||[])!==JSON.stringify(attachmentIds))
        throw new Error('An earlier chat send needs recovery. Restore its original message and model before sending again.');
      saveIntent(key,intent,raw);
      setLocalSubmission({...scope,content:intent.content,request_id:intent.request_id});
      await clearSubmittedDraft(scope.project,scope.session,intent.draft_sha256);
      if(current.current.project===scope.project&&current.current.session===scope.session&&readDraft(scope.project,scope.session).raw===null){draftScope.current={...scope,raw:null};setDraft('');}
      const receipt=intent.turn_id?{turn_id:intent.turn_id}:await transport.post(`/v1/conversations/${identifier(scope.session)}/model-turns`,{provider:intent.provider,content:intent.content,mode:intent.mode,request_id:intent.request_id,attachment_ids:intent.attachment_ids||[]}) as {turn_id:string};
      const turn=identifier(receipt.turn_id);
      const saved=localStorage.getItem(key);if(!saved||parseIntent(saved).request_id!==intent.request_id)throw new Error('Saved message changed during admission.');
      saveIntent(key,{...intent,turn_id:turn},saved);
      if(intent.attachment_ids?.length)try{await clearSelectedAttachments(scope.project,scope.session,intent.attachment_ids);}catch{/* Optional cleanup cannot invalidate accepted work. */}
      await clearSubmittedDraft(scope.project,scope.session,intent.draft_sha256);
      if(current.current.project===scope.project&&current.current.session===scope.session&&readDraft(scope.project,scope.session).raw===null){draftScope.current={...scope,raw:null};setDraft('');setDraftIssue('');setDraftBlocked(false);}
      setChatWork({...scope,phase:'generating',label:'Preparing response…'});
      if(current.current.project===scope.project&&current.current.session===scope.session)await loadMessages(scope.session);
      setLocalSubmission(value=>value?.request_id===intent.request_id?null:value);
      let result=await execution(transport,scope,turn,'status');
      if(result.conversation!==scope.session||result.project!==scope.project)throw new Error('Chat response scope mismatch.');
      if(result.state==='planned')result=await execution(transport,scope,turn,'start');
      if(result.conversation!==scope.session||result.project!==scope.project)throw new Error('Chat response scope mismatch.');
      if(result.state==='generating'||result.state==='planned'){setChatWork({...scope,phase:'generating',label:result.state==='planned'?'Queued for execution…':'Preparing response…'});return;}
      await finishChat(scope,key,intent,result.state,result.failure);
    });}catch(error){
      if(error instanceof ServiceError&&['invalid_input','forbidden','conflict','unauthenticated'].includes(error.code))endChatWork(scope);
      else if(!localStorage.getItem(key))endChatWork(scope);
      throw error;
    }
  }

  async function stopChat(){
    const scope={...current.current},key=chatKey(scope.project,scope.session),raw=localStorage.getItem(key);
    if(!raw)throw new Error('No saved response is available to stop.');
    const intent=parseIntent(raw);if(!intent.turn_id)throw new Error('The message is still being admitted; no model execution is confirmed yet.');
    const result=await execution(transport,scope,intent.turn_id,'stop');
    if(result.project!==scope.project||result.conversation!==scope.session)throw new Error('Stop response scope mismatch.');
    if(['completed','failed','interrupted'].includes(result.state)){
      await finishChat(scope,key,intent,result.state,result.failure);
      if(current.current.project===scope.project&&current.current.session===scope.session)setNotice(stoppedNotice(result));
    }
  }

  async function retryChat(){
    const key=chatKey(project,session),raw=localStorage.getItem(key);
    if(!raw)throw new Error('No saved message is available.');
    const intent=parseIntent(raw);await sendChat(intent.provider,intent.attachment_ids,true);
  }

  async function send() {
    if (draftBlocked && !pending)
      throw new Error("Resolve the local draft before submitting.");
    if (pendingCorrupt)
      throw new Error("Repair the stored pending request before submitting.");
    const id = session;
    const intent = pending || {
      connection,
      goal: draft,
      requestId: crypto.randomUUID(),
      draft_sha256: await draftFingerprint(draftScope.current.raw),
    };
    if (pending) {
      const found = await commands.lookup(
        intent.connection,
        id,
        intent.requestId,
      );
      if (found) {
        await adopt(found, id, intent.draft_sha256);
        return;
      }
    }
    // Persist before the first mutation. Never mint another ID following uncertainty.
    localStorage.setItem(pendingKey(id), JSON.stringify(intent));
    setPending(intent);
    await adopt(
      await commands.submit(
        intent.connection,
        intent.goal,
        id,
        intent.requestId,
      ),
      id,
      intent.draft_sha256,
    );
  }

  return {
    async openRegisteredProject(id: string, conversation?:string) {
      const values = catalog.projects(await transport.get("/v1/projects"));
      if (!values.some((p) => p.id === id))
        throw new Error(
          "Registered project not found; reconcile registration.",
        );
      setProjects(values);
      if(conversation){
        selection.current={project:id,session:conversation};
        localStorage.setItem('skyra-code.selection.v1',JSON.stringify(selection.current));
        if(current.current.project===id){await projectData(id);setSession(conversation);}
      }
      setProject(id);
    },
    ready,
    refreshReadiness,
    loading,
    error,
    clearError: () => setError(""),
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
    draftReady:
      !!session &&
      draftScope.current.project === project &&
      draftScope.current.session === session,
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
    setConnection: chooseConnection,
    setDraft: editDraft,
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
  };
}

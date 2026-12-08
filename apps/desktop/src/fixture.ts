import type {Model} from '../../../packages/client/src/models';
import {ServiceError} from "./transport";
/** Browser-only design preview. Native builds always use real IPC, never this fixture. */
const deliveryRequests: Record<string, Record<string, unknown>> = {};
const navigationSource='/* first line\ncontinued comment */\n'+Array.from({length:25},(_,i)=>`// before ${i}\n`).join('')+'export const timeout = 0;\n'+Array.from({length:35},(_,i)=>`// between ${i}\n`).join('')+'export const enabled = false;\n';
const deliveryWithdrawn = new Set<string>();
const providerRows:Record<string,unknown>[]=[];
const modelBindings:Record<string,unknown>[]=JSON.parse(localStorage.getItem('fixture.model-bindings')||'[]');
let bindingResponseLost=false;
function bindingProviders(project:string){return modelBindings.filter(b=>b.project_id===project&&b.is_enabled).map(b=>({name:String(b.runtime_provider),model:String(b.model_code)}));}
const providerReceipts=new Map<string,{provider:Record<string,unknown>;replayed:boolean}>();
let providerResponseLost=false;
let deliveryResponseLost = false;
let pendingProposalSeen = false;
let chatResponseLost = false;
const session = "session",
  project = "project",
  connection = "connection";
let messages: { id: number; role: string; content: string }[] = [
  {
    id: 1,
    role: "user",
    content:
      "Build the reusable Playwright runner for our E2E suite. Keep execution bounded and protect the acceptance tests.",
  },
  {
    id: 2,
    role: "tool",
    content: JSON.stringify({
      kind: "coding.submitted",
      task_id: "previous-task",
      interpretation:
        "Previous fixture task completed in an isolated workspace.",
    }),
  },
];
if (new URLSearchParams(location.search).has("longHistory")) {
  messages = Array.from({length:65},(_,i)=>({id:i+1,role:i%2 ? "assistant" : "user",content:`History message ${i+1}: retained conversation evidence.`}));
}
if(new URLSearchParams(location.search).has('savedResultLazy')){
  messages=Array.from({length:65},(_,i)=>({id:i+1,role:'user',content:`Retained request ${i+1}. Keep this conversation available for reviewing previous work.`}));
  messages[46]={id:47,role:'tool',content:JSON.stringify({kind:'coding.submitted',task_id:'previous-task',project_id:'project',session_id:'session'})};
}
if(new URLSearchParams(location.search).has('savedResultDuplicate'))messages.push({id:3,role:'tool',content:JSON.stringify({kind:'coding.observed',task:{task_id:'previous-task',project_id:'project',session_id:'session',state:'completed',phase:'done',control:null}})});
const olderMessages=new URLSearchParams(location.search).has("olderChat")?Array.from({length:65},(_,i)=>({id:1001+i,role:i%2?"assistant":"user",content:`Older conversation message ${i+1}${i===16?": unique historical needle":""}`})):[];
if(new URLSearchParams(location.search).has("searchSafety"))messages.push({id:3,role:"user",content:'<img src=x onerror="window.searchExecuted=1"> Straße planning'});
if(new URLSearchParams(location.search).has('conversationDesign'))messages=[
  {id:1,role:'user',content:'Add a safe timeout to the browser runner. Keep the protected tests unchanged.'},
  {id:2,role:'assistant',content:'A focused change to the runner.\n## Review approach\nI will keep the browser deadline explicit and preserve the existing test contract.\n\n- Inspect the selected runner\n- Review the proposed change\n- Run protected tests\n\n```ts\nexport const timeout = 30_000;\n```'+(new URLSearchParams(location.search).has('conversationSafety')?'\n<img src=x onerror="window.conversationExecuted=1">':'')},
  {id:3,role:'tool',content:JSON.stringify({kind:'coding.observed',task:{state:'waiting_review',phase:'review'}})},
  {id:4,role:'tool',content:JSON.stringify({kind:'coding.observed',task:{state:'completed',phase:'test'}})},
];
const normalChatMessages=JSON.parse(localStorage.getItem('fixture.normal-messages')||'{}') as Record<string,{id:number;role:string;content:string}[]>;
function fixtureRows(id:string){return normalChatMessages[id]|| (id==="session"?messages:id==="older-session"?olderMessages:[]);}
function fixtureProject(id:string){return ["session","second-session","older-session"].includes(id)?"project":id==="other-session"?"other-project":folderProject?.id||"folder-project";}
function fixtureInfo(projectId:string,id:string){
 if(fixtureProject(id)!==projectId)throw new ServiceError("forbidden");
 const stored=JSON.parse(localStorage.getItem("fixture.chat-metadata")||"{}")[id]||{};
 const rows=fixtureRows(id),automatic=rows.find(row=>row.role==="user")?.content.replace(/\s+/g," ").trim().slice(0,120)||"New chat";
 return {id,title:stored.title||automatic,custom_title:!!stored.title,pinned:!!stored.pinned,archived:!!stored.archived,revision:stored.revision||0,message_count:rows.length};
}
let task: Record<string, unknown> | null = null;
let revisionRequest:string|null=null,revisionResponseLost=false;
let requests: Record<string, unknown> = {};
let folderProject: { id: string; name: string; directory: string } | null =
  JSON.parse(localStorage.getItem("fixture.folder-project")||"null");
let folderSession = !!normalChatMessages["folder-session"];
function folderChatIds(){return Array.from(new Set([...(folderSession?['folder-session']:[]),...Object.keys(normalChatMessages).filter(id=>id.startsWith('folder-session'))]));}
const ownerConnections: Record<string, unknown>[] = [];
const ownerRequests: Record<string, Record<string, unknown>> = {};
const sourcePreparations: Record<string, Record<string, unknown>> = {};
const activatedProjects: Record<
  string,
  {
    request_id: string;
    preparation: string;
    mode: string;
    config: Record<string, unknown>;
  }
> = {};
function receipt() {
  return {
    schema_version: 1,
    conversation_id: session,
    request_message_id: messages.length - 1,
    receipt_message_id: messages.length,
    task: { ...task },
  };
}
export async function dispatch(
  method: string,
  path: string,
  raw?: unknown,
): Promise<unknown> {
  const body = raw as Record<string, string> | undefined;
  if(path==='/v1/health')return {status:'ready',version:'fixture'};
  const policyRoute=path.match(/^\/v1\/conversations\/([^/]+)\/goal-runs\/([a-f0-9]{32})\/(failure-policy|verification-policy)\/(review|confirm|revoke|withdraw|requests\/[a-f0-9]{32})$/);
  if(policyRoute){
    const [,chat,runId,kind,operation]=policyRoute,input=(raw||{}) as Record<string,unknown>,store=JSON.parse(localStorage.getItem('fixture.goal-runs')||'{}'),run=store[chat];
    if(!run||run.run_id!==runId)throw new ServiceError('forbidden');
    const native=kind==='verification-policy',field=native?'verification_policy':'failure_policy';
    const intents=JSON.parse(localStorage.getItem('fixture.goal-policy-intents')||'{}'),request=String(operation.startsWith('requests/')?operation.split('/')[1]:input.request_id),key=kind+':'+chat+':'+runId+':'+request;
    if(operation.startsWith('requests/'))return {state:intents[key]||'not_observed',request_id:request,receipt:intents[key]==='accepted'?run:null};
    if(operation==='withdraw'){if(intents[key]==='accepted')throw new ServiceError('conflict');intents[key]='withdrawn';localStorage.setItem('fixture.goal-policy-intents',JSON.stringify(intents));return {state:'withdrawn',request_id:request,receipt:null};}
    if(operation==='review'){
      if(run[field]||run.rounds_reserved>=3)throw new ServiceError('conflict');
      return {sha256:'d'.repeat(64),plan:{chat,project:fixtureProject(chat),run_id:runId,start_sha256:'e'.repeat(64),model:run.model,deadline:run.deadline,remaining_rounds:3-run.rounds_reserved,maximum_remaining_model_calls:4*(3-run.rounds_reserved),profile:'synthetic-test',maximum_proposals:2,maximum_steps_per_proposal:4,scope:native?'automatic_correction_verification':'automatic_failure_investigation',additional_model_calls:0,source_writes:false,native_execution:native}};
    }
    if(intents[key]==='withdrawn')throw new ServiceError('conflict');
    if(operation==='confirm'){
      if((native?input.allow_native_execution:input.allow_model_calls)!==true||input.expected_sha256!=='d'.repeat(64)||run[field]&&run[field].request_id!==request)throw new ServiceError('conflict');
      run[field] ||= {request_id:request,state:'enabled',revocation_request_id:null,scope:native?'automatic_correction_verification':'automatic_failure_investigation',additional_model_calls:0,source_writes:false,native_execution:native,...(native?{maximum_proposals:2,maximum_steps_per_proposal:4}:{})};
    }else{
      if(!run[field]||run[field].state==='revoked'&&run[field].revocation_request_id!==request)throw new ServiceError('conflict');
      run[field].state='revoked';run[field].revocation_request_id=request;
    }
    intents[key]='accepted';localStorage.setItem('fixture.goal-runs',JSON.stringify(store));localStorage.setItem('fixture.goal-policy-intents',JSON.stringify(intents));
    const events=JSON.parse(localStorage.getItem('fixture.goal-events')||'[]');events.push({path,request_id:request});localStorage.setItem('fixture.goal-events',JSON.stringify(events));
    const lost=native?(operation==='confirm'?'goalNativePolicyLost':'goalNativeRevokeLost'):(operation==='confirm'?'goalPolicyLost':'goalPolicyRevokeLost');
    if(new URLSearchParams(location.search).has(lost)&&!localStorage.getItem('fixture.'+lost)){localStorage.setItem('fixture.'+lost,'1');throw new ServiceError('connection_failed',true);}
    return run;
  }
  const outcomeRoute=path.match(/^\/v1\/conversations\/([^/]+)\/goal-runs\/([a-f0-9]{32})\/outcome(?:\/(confirm|withdraw|requests\/[a-f0-9]{32}))?$/);
  if(outcomeRoute){
    const [,chat,runId,operation]=outcomeRoute,input=(raw||{}) as Record<string,unknown>,store=JSON.parse(localStorage.getItem('fixture.goal-runs')||'{}'),run=store[chat];
    if(!run||run.run_id!==runId)throw new ServiceError('forbidden');
    const intents=JSON.parse(localStorage.getItem('fixture.goal-outcomes')||'{}'),request=String(operation?.startsWith('requests/')?operation.split('/')[1]:input.request_id),key=chat+':'+runId+':'+request;
    if(operation?.startsWith('requests/'))return {state:intents[key]||'not_observed',request_id:request,receipt:intents[key]==='accepted'?run:null};
    if(operation==='withdraw'){if(intents[key]==='accepted')throw new ServiceError('conflict');intents[key]='withdrawn';localStorage.setItem('fixture.goal-outcomes',JSON.stringify(intents));return {state:'withdrawn',request_id:request,receipt:null};}
    if(operation==='confirm'){
      if(intents[key]==='withdrawn'||input.acknowledge_acceptance!==true||JSON.stringify(input.criterion_ids)!=='["1"]')throw new ServiceError('conflict');
      if(!intents[key]){
        if(run.outcome||!run.verification?.every((p:Record<string,unknown>)=>p.state==='passed'&&p.source_delivery==='delivered'&&p.source_current===true))throw new ServiceError('conflict');
        intents[key]='accepted';run.state='owner_accepted';run.reason='owner_reviewed';run.acceptance_state='owner_accepted';run.outcome={request_id:request,scope:'owner_acceptance',criteria_count:1,evidence_current:true};
        localStorage.setItem('fixture.goal-runs',JSON.stringify(store));localStorage.setItem('fixture.goal-outcomes',JSON.stringify(intents));
      }
      const events=JSON.parse(localStorage.getItem('fixture.goal-events')||'[]');events.push({path,request_id:request});localStorage.setItem('fixture.goal-events',JSON.stringify(events));
      if(new URLSearchParams(location.search).has('goalOutcomeLost')&&!localStorage.getItem('fixture.goal-outcome-lost')){localStorage.setItem('fixture.goal-outcome-lost','1');throw new ServiceError('connection_failed',true);}
      return run;
    }
    return {sha256:'d'.repeat(64),plan:{chat,project:fixtureProject(chat),run_id:runId,start_sha256:'b'.repeat(64),evidence_sha256:'e'.repeat(64),criteria:[{id:'1',description:'Required independent checks pass'}],scope:'owner_acceptance',source_writes:false,model_calls_authorized:false}};
  }
  const failureRoute=path.match(/^\/v1\/conversations\/([^/]+)\/goal-runs\/([a-f0-9]{32})\/followup(?:\/(confirm|withdraw|requests\/[a-f0-9]{32}))?$/);
  if(failureRoute){
    const [,chat,runId,operation]=failureRoute,input=(raw||{}) as Record<string,unknown>,store=JSON.parse(localStorage.getItem('fixture.goal-runs')||'{}'),run=store[chat];
    if(!run||run.run_id!==runId)throw new ServiceError('forbidden');
    const intents=JSON.parse(localStorage.getItem('fixture.goal-followups')||'{}'),request=String(operation?.startsWith('requests/')?operation.split('/')[1]:input.request_id),key=chat+':'+runId+':'+request;
    if(operation?.startsWith('requests/'))return {state:intents[key]||'not_observed',request_id:request,receipt:intents[key]==='accepted'?run:null};
    if(operation==='withdraw'){if(intents[key]==='accepted')throw new ServiceError('conflict');intents[key]='withdrawn';localStorage.setItem('fixture.goal-followups',JSON.stringify(intents));return {state:'withdrawn',request_id:request,receipt:null};}
    if(operation==='confirm'){
      if(intents[key]==='withdrawn'||input.allow_model_calls!==true)throw new ServiceError('conflict');
      if(!intents[key]){
        if(run.state!=='waiting_change_review'||run.rounds_reserved>=3)throw new ServiceError('conflict');
        intents[key]='accepted';run.state='running';run.reason='generation_active';run.rounds_reserved++;run.proposal_ids=[];run.verification=[];
        localStorage.setItem('fixture.goal-runs',JSON.stringify(store));localStorage.setItem('fixture.goal-followups',JSON.stringify(intents));
      }
      const events=JSON.parse(localStorage.getItem('fixture.goal-events')||'[]');events.push({path,request_id:request});localStorage.setItem('fixture.goal-events',JSON.stringify(events));
      if(new URLSearchParams(location.search).has('goalFollowupLost')&&!localStorage.getItem('fixture.goal-followup-lost')){localStorage.setItem('fixture.goal-followup-lost','1');throw new ServiceError('connection_failed',true);}
      return run;
    }
    if(run.state!=='waiting_change_review'||run.rounds_reserved>=3)throw new ServiceError('conflict');
    return {sha256:'d'.repeat(64),plan:{chat,project:fixtureProject(chat),run_id:runId,proposal_id:run.proposal_ids[0],evidence_sha256:'e'.repeat(64),next_round:run.rounds_reserved+1,remaining_rounds:3-run.rounds_reserved,maximum_model_calls:4*(3-run.rounds_reserved),source_writes:false,acceptance_state:'unverified'}};
  }
  const goalRoute=path.match(/^\/v1\/conversations\/([^/]+)\/(goals|goal-runs)(?:\/([a-f0-9]{32})(?:\/(review|confirm|withdraw|control|requests\/[a-f0-9]{32}))?)?$/);
  if(goalRoute){
    if(method==='GET'&&localStorage.getItem('fixture.goal-offline')==='1')throw new ServiceError('connection_failed');
    const [,chat,kind,id,operation]=goalRoute,query=new URLSearchParams(location.search),project=fixtureProject(chat),input=(raw||{}) as Record<string,unknown>;
    const store=JSON.parse(localStorage.getItem('fixture.goal-runs')||'{}'),run=store[chat],goal=chat==='session'?'a'.repeat(32):'b'.repeat(32);
    const persist=()=>localStorage.setItem('fixture.goal-runs',JSON.stringify(store));
    if(method==='POST'){
      const events=JSON.parse(localStorage.getItem('fixture.goal-events')||'[]');events.push({path,request_id:input.request_id,action:input.action});localStorage.setItem('fixture.goal-events',JSON.stringify(events));
    }
    if(method==='GET'&&kind==='goals'&&!id)return {chat,plans:{plans:query.has('goalWorkflow')?[{goal_id:goal,objective:'Investigate the reusable test runner'}]:[],discovery_limited:false},runs:run?[run]:[],run_limit:3,limited:false};
    if(kind==='goal-runs'&&run?.run_id===id){
      if(method==='GET')return run;
      if(operation==='control'){
        const controls=JSON.parse(localStorage.getItem('fixture.goal-controls')||'{}'),controlKey=chat+':'+input.request_id;
        if(!controls[controlKey]){
          if(run.state==='stopped')throw new ServiceError('conflict');
          run.state=input.action==='stop'?'stopped':input.action==='pause'?'paused':'running';run.reason=input.action==='stop'?'owner_stopped':input.action==='pause'?'owner_paused':'generation_active';
          controls[controlKey]=input.action;localStorage.setItem('fixture.goal-controls',JSON.stringify(controls));persist();
        }else if(controls[controlKey]!==input.action)throw new ServiceError('conflict');
        if(input.action==='resume'&&query.has('goalControlLost')&&!localStorage.getItem('fixture.goal-control-lost')){localStorage.setItem('fixture.goal-control-lost','1');throw new ServiceError('connection_failed',true);}
        return run;
      }
    }
    if(kind==='goals'&&id===goal){
      const withdrawals=JSON.parse(localStorage.getItem('fixture.goal-withdrawals')||'[]');
      if(operation==='review')return run?{available:false,reason:'already_started',receipt:run}:{available:true,reason:'review_required',sha256:'d'.repeat(64),receipt:null,plan:{chat,project,goal_id:goal,provider:input.provider,model:'openai/gpt-oss-20b',objective:'Investigate the reusable test runner',maximum_rounds:3,calls_per_round:4,maximum_model_calls:12,maximum_output_tokens:4096,duration_seconds:600,source_writes:false,acceptance_state:'unverified'}};
      if(operation==='confirm'){
        if(input.allow_model_calls!==true||withdrawals.includes(input.request_id))throw new ServiceError('conflict');
        if(run&&run.request_id!==input.request_id)throw new ServiceError('conflict');
        store[chat]=run||{chat,project,run_id:crypto.randomUUID().replaceAll('-',''),goal_id:goal,request_id:input.request_id,objective:'Investigate the reusable test runner',model:'openai/gpt-oss-20b',state:'running',reason:'generation_active',rounds_reserved:1,maximum_rounds:3,model_calls_reserved:2,maximum_model_calls:12,deadline:Date.now()/1000+600,turn_id:'e'.repeat(32),proposal_ids:[],source_writes:false,acceptance_state:'unverified',scope:'goal_investigation'};persist();
        if(query.has('goalStartLost')&&!localStorage.getItem('fixture.goal-start-lost')){localStorage.setItem('fixture.goal-start-lost','1');throw new ServiceError('connection_failed',true);}
        return store[chat];
      }
      if(operation==='withdraw'){
        if(run?.request_id===input.request_id)throw new ServiceError('conflict');
        withdrawals.push(input.request_id);localStorage.setItem('fixture.goal-withdrawals',JSON.stringify(withdrawals));return {state:'withdrawn',receipt:null};
      }
      if(operation?.startsWith('requests/')){
        const intent=operation.split('/')[1];return run?.request_id===intent?{state:'accepted',receipt:run}:{state:withdrawals.includes(intent)?'withdrawn':'not_observed',receipt:null};
      }
    }
    throw new ServiceError('forbidden');
  }
  const recoveryRoute=path.match(/^\/v1\/conversations\/([^/]+)\/changes\/([a-f0-9]{32})\/delivery\/recovery(?:\/(confirm|withdraw|requests\/[a-f0-9]{32}))?$/);
  if(recoveryRoute){
    const [,chat,proposal,operation]=recoveryRoute,key=chat+':'+proposal,query=new URLSearchParams(location.search),input=(raw||{}) as Record<string,unknown>;
    const sources=JSON.parse(localStorage.getItem('fixture.source-deliveries')||'{}'),source=sources[key];
    const saved=JSON.parse(localStorage.getItem('fixture.source-recoveries')||'{}'),value=saved[key]||{withdrawn:[]};
    const persist=()=>{saved[key]=value;localStorage.setItem('fixture.source-recoveries',JSON.stringify(saved));localStorage.setItem('fixture.source-deliveries',JSON.stringify(sources));};
    if(!source?.receipt)throw new ServiceError('conflict');
    if(method==='GET'&&operation?.startsWith('requests/')){
      if(source.receipt.recovery&&source.receipt.recovery.request_id!==operation.split('/')[1])throw new ServiceError('conflict');
      return {withdrawn:value.withdrawn.includes(operation.split('/')[1]),receipt:source.receipt.recovery?source.receipt:null};
    }
    if(method==='GET'&&!operation){
      if(source.receipt.recovery)return {available:false,reason:'already_recorded',receipt:source.receipt};
      if(query.has('recoveryBlocked'))return {available:false,reason:'evidence_unavailable',receipt:null};
      const baseline=query.has('recoveryBaseline');
      return {available:true,reason:'review_required',sha256:'a'.repeat(64),receipt:null,plan:{chat,project:fixtureProject(chat),proposal_id:proposal,task_id:source.receipt.task_id,run_id:source.receipt.run_id,path:'src/feature.ts',classification:baseline?'baseline_version':'tested_version',attempt_state:source.receipt.state,source_sha256:'b'.repeat(64),journal_sha256:baseline?null:'c'.repeat(64),backup_sha256:baseline?null:'d'.repeat(64),scope:'delivery_observation',source_writes:false}};
    }
    if(method==='POST'&&operation==='confirm'){
      localStorage.setItem('fixture.recovery-confirms',String(Number(localStorage.getItem('fixture.recovery-confirms')||0)+1));
      if(input.acknowledge_observation!==true||input.expected_sha256!=='a'.repeat(64)||value.withdrawn.includes(input.request_id)||query.has('recoveryBlocked'))throw new ServiceError('conflict');
      if(source.receipt.recovery&&source.receipt.recovery.request_id!==input.request_id)throw new ServiceError('conflict');
      if(!source.receipt.recovery){const baseline=query.has('recoveryBaseline');source.receipt={...source.receipt,outcome:baseline?'not_applied':'delivered',written:baseline?[]:['src/feature.ts'],source_current:baseline?null:true,recovery:{id:crypto.randomUUID().replaceAll('-',''),request_id:input.request_id,classification:baseline?'baseline_version':'tested_version',current_matches:true}};}
      persist();
      if(query.has('recoveryLost')&&!localStorage.getItem('fixture.recovery-lost')){localStorage.setItem('fixture.recovery-lost','1');throw new ServiceError('connection_failed',true);}
      return source.receipt;
    }
    if(method==='POST'&&operation==='withdraw'){if(source.receipt.recovery)return {withdrawn:false,receipt:source.receipt};value.withdrawn.push(input.request_id);persist();return {withdrawn:true,receipt:null};}
    throw new ServiceError('service_error');
  }
  const sourceRoute=path.match(/^\/v1\/conversations\/([^/]+)\/changes\/([a-f0-9]{32})\/delivery(?:\/(confirm|withdraw|cancel|approve|requests\/[a-f0-9]{32}))?$/);
  if(sourceRoute){
    const [,chat,proposal,operation]=sourceRoute,query=new URLSearchParams(location.search),key=chat+':'+proposal,input=(raw||{}) as Record<string,unknown>;
    const saved=JSON.parse(localStorage.getItem('fixture.source-deliveries')||'{}'),value=saved[key]||{receipt:null,withdrawn:[]};
    const verification=JSON.parse(localStorage.getItem('fixture.change-verifications')||'{}')[key]?.receipt;
    const persist=()=>{saved[key]=value;localStorage.setItem('fixture.source-deliveries',JSON.stringify(saved));};
    if(method==='GET'&&operation?.startsWith('requests/'))return {withdrawn:value.withdrawn.includes(operation.split('/')[1]),receipt:value.receipt};
    if(method==='GET'&&!operation){
      if(value.receipt){
        if(value.receipt.state==='queued'&&(query.has('sourceComplete')||query.has('sourcePartial'))){value.receipt={...value.receipt,state:query.has('sourcePartial')?'failed':'succeeded',outcome:query.has('sourcePartial')?'reconciliation_required':'delivered',written:query.has('sourcePartial')?[]:['src/feature.ts'],source_current:query.has('sourcePartial')?null:!query.has('sourceChanged')};persist();}
        return {available:false,reason:'already_requested',receipt:value.receipt};
      }
      if(!verification||verification.state!=='completed')throw new ServiceError('conflict');
      return {available:true,reason:'review_required',sha256:'e'.repeat(64),receipt:null,plan:{chat,project:fixtureProject(chat),proposal_id:proposal,run_id:verification.run_id,path:'src/feature.ts',before:'export const count = 1;',after:'export const count = 2;',grants_source_write:true,permission_mode:query.has('sourceAsk')?'ask':'full',scope:'project_source'}};
    }
    if(method==='POST'&&operation==='confirm'){
      localStorage.setItem('fixture.source-confirms',String(Number(localStorage.getItem('fixture.source-confirms')||0)+1));
      if(!verification||input.allow_source_write!==true||input.expected_sha256!=='e'.repeat(64)||value.withdrawn.includes(input.request_id))throw new ServiceError('conflict');
      if(value.receipt&&value.receipt.request_id!==input.request_id)throw new ServiceError('conflict');
      if(!value.receipt)value.receipt={chat,proposal_id:proposal,request_id:input.request_id,run_id:verification.run_id,task_id:crypto.randomUUID().replaceAll('-',''),state:query.has('sourceAsk')?'waiting_approval':'queued',outcome:'pending',written:[],source_current:null,approval_id:query.has('sourceAsk')?'f'.repeat(32):null,scope:'project_source'};
      persist();
      if(query.has('sourceLost')&&!localStorage.getItem('fixture.source-lost')){localStorage.setItem('fixture.source-lost','1');throw new ServiceError('connection_failed',true);}
      return value.receipt;
    }
    if(method==='POST'&&operation==='withdraw'){if(value.receipt)return {withdrawn:false,receipt:value.receipt};value.withdrawn.push(input.request_id);persist();return {withdrawn:true,receipt:null};}
    if(method==='POST'&&operation==='approve'&&value.receipt?.approval_id===input.approval_id){value.receipt={...value.receipt,state:'queued',approval_id:null};persist();return value.receipt;}
    if(method==='POST'&&operation==='cancel'&&value.receipt){value.receipt={...value.receipt,state:'cancelled',outcome:'cancelled',approval_id:null};persist();return value.receipt;}
    throw new ServiceError('service_error');
  }
  const verificationRoute=path.match(/^\/v1\/conversations\/([^/]+)\/changes\/([a-f0-9]{32})(?:\/(confirm|withdraw|control|approve-step|requests\/[a-f0-9]{32}))?$/);
  if(verificationRoute){
    const [,chat,proposal,operation]=verificationRoute,query=new URLSearchParams(location.search);
    const key=chat+':'+proposal,input=(raw||{}) as Record<string,unknown>;
    const saved=new Map<string,any>(Object.entries(JSON.parse(localStorage.getItem('fixture.change-verifications')||'{}')));
    const value=saved.get(key)||{receipt:null,withdrawn:[]};
    const persist=()=>{saved.set(key,value);localStorage.setItem('fixture.change-verifications',JSON.stringify(Object.fromEntries(saved)));};
    if(method==='GET'&&operation?.startsWith('requests/')){
      const request=operation.split('/')[1];
      if(value.receipt&&value.receipt.request_id!==request)throw new ServiceError('conflict');
      return {withdrawn:value.withdrawn.includes(request),receipt:value.receipt};
    }
    if(method==='GET'&&!operation){
      if(value.receipt){
        if(query.has('verificationFailed')&&value.receipt.state==='queued'){
          const diagnostics={origin:'untrusted_test_output',coverage:'bounded',available:true,limited:true,categories:['compiler'],locations:[{path:'src/feature.ts',line:12,code:'TS2304',message:'PRIVATE_ASSERTION'}],output:'PRIVATE_RAW_OUTPUT'};
          value.receipt={...value.receipt,state:'failed',run_state:'failed',position:2,checks:[{phase:'before',passed:false,exit_code:1,cleanup_confirmed:true},{phase:'after',passed:false,exit_code:1,cleanup_confirmed:true,diagnostics}]};persist();
        }
        if(query.has('verificationComplete')&&value.receipt.state==='queued'){
          value.receipt={...value.receipt,state:'completed',run_state:'ready_for_review',position:4,
            checks:[{phase:'before',passed:false,exit_code:1,cleanup_confirmed:true},{phase:'after',passed:true,exit_code:0,cleanup_confirmed:true}]};persist();
        }
        const delivered=JSON.parse(localStorage.getItem('fixture.source-deliveries')||'{}')[key]?.receipt;
        if(delivered)value.receipt={...value.receipt,source_delivery:delivered.outcome,source_current:delivered.source_current,...(delivered.recovery?{source_recovery:delivered.recovery}:{})};
        return {available:false,reason:'already_queued',receipt:value.receipt};
      }
      if(!query.has('verification'))return {available:false,reason:'execution_unavailable',receipt:null};
      let sourcePath='src/feature.ts';
      for(const row of fixtureRows(chat)){try{const p=JSON.parse(row.content);if(p.action==='change'&&p.result?.proposal_id===proposal)sourcePath=p.result.path;}catch{/* Synthetic unrelated history. */}}
      return {available:true,reason:'review_required',receipt:null,sha256:'c'.repeat(64),plan:{...(query.has('verificationRevision')?{snapshot_kind:'private_revision',prior_run_id:'d'.repeat(32),registered_workspace_sha256:'e'.repeat(64)}:{}),chat,project:fixtureProject(chat),proposal_id:proposal,path:sourcePath,permission_mode:query.has('verificationAsk')?'ask':'full',protected_test_count:1,maximum_steps:4,deadline_seconds:180,execution_scope:'registered_snapshot',source_delivery:'separate_review_required',native_access:'current_windows_account'}};
    }
    if(method==='POST'&&operation==='confirm'){
      localStorage.setItem('fixture.verification-confirms',String(Number(localStorage.getItem('fixture.verification-confirms')||0)+1));
      if(input.allow_native_execution!==true||input.expected_sha256!=='c'.repeat(64)||typeof input.request_id!=='string'||!/^[a-f0-9]{32}$/.test(input.request_id)||value.withdrawn.includes(input.request_id))throw new ServiceError('conflict');
      if(value.receipt&&value.receipt.request_id!==input.request_id)throw new ServiceError('conflict');
      if(!value.receipt)value.receipt={chat,proposal_id:proposal,request_id:input.request_id,run_id:crypto.randomUUID().replaceAll('-',''),assignment_id:crypto.randomUUID().replaceAll('-',''),state:query.has('verificationAsk')?'waiting_approval':'queued',run_state:query.has('verificationAsk')?'waiting_approval':'planned',position:0,maximum_steps:4,integrity_confirmed:true,control:null,checks:[],approval:query.has('verificationAsk')?{id:'f'.repeat(32),action:'execute'}:null,source_delivery:'not_requested',scope:'registered_snapshot'};
      persist();
      if(query.has('verificationLost')&&!localStorage.getItem('fixture.verification-lost')){localStorage.setItem('fixture.verification-lost','1');throw new ServiceError('connection_failed',true);}
      return value.receipt;
    }
    if(method==='POST'&&operation==='withdraw'){
      if(value.receipt)return {withdrawn:false,receipt:value.receipt};
      value.withdrawn.push(input.request_id);persist();return {withdrawn:true,receipt:null};
    }
    if(method==='POST'&&operation==='approve-step'&&value.receipt?.approval?.id===input.approval_id){
      value.receipt={...value.receipt,state:'queued',run_state:'planned',approval:null};persist();return value.receipt;
    }
    if(method==='POST'&&operation==='control'&&value.receipt){
      if(!['pause','resume','cancel'].includes(String(input.action)))throw new ServiceError('invalid_input');
      value.receipt={...value.receipt,state:input.action==='pause'?'paused':input.action==='cancel'?'cancelled':'queued',run_state:input.action==='cancel'?'cancelled':value.receipt.run_state,control:null};persist();return value.receipt;
    }
    throw new ServiceError('service_error');
  }
  const documentRoute=path.match(/^\/v1\/conversations\/([^/]+)\/documents\/([a-f0-9]{32})(?:\/(artifacts|content|stop))?(?:\?.*)?$/);
  if(documentRoute){
    const saved=JSON.parse(localStorage.getItem('fixture.documents')||'{}'),row=saved[documentRoute[2]];
    if(!row||row.chat!==documentRoute[1])throw new ServiceError('service_error');
    if(method==='POST'&&documentRoute[3]==='stop'){row.status={...row.status,state:'cancelled',execution:'running',has_artifacts:false};localStorage.setItem('fixture.documents',JSON.stringify(saved));return row.status;}
    if(method==='GET'&&!documentRoute[3])return row.status;
    if(method==='GET'&&documentRoute[3]==='artifacts'&&row.status.state==='completed')return {job_id:documentRoute[2],files:row.files,render_verified:false};
    if(method==='GET'&&documentRoute[3]==='content'&&row.status.state==='completed'){
      const query=new URL(path,'http://fixture').searchParams,name=query.get('name'),file=row.files.find((f:any)=>f.name===name);
      if(!file||typeof row.content[name!]=='undefined')throw new ServiceError('service_error');
      const offset=Number(query.get('offset')||0),limit=Number(query.get('limit')||32768),binary=atob(row.content[name!]),chunk=binary.slice(offset,offset+limit);
      return {job_id:documentRoute[2],name,offset,next_offset:offset+chunk.length,size_bytes:binary.length,sha256:file.sha256,data:btoa(chunk),complete:offset+chunk.length===binary.length};
    }
    throw new ServiceError('service_error');
  }
  if(method==='GET'&&/^\/v1\/conversations\/[^/]+\/attachments\?/.test(path)){
    const url=new URL(path,'http://fixture'),before=Number(url.searchParams.get('before')||0),limit=Number(url.searchParams.get('limit')||20);
    const chat=path.split('/')[3],all=Object.values(JSON.parse(localStorage.getItem('fixture.attachments')||'{}')) as any[];
    const rows=all.map((row,index)=>({...row,cursor:index+1})).filter(row=>row.conversation===chat&&row.state!=='removed'&&(!before||row.cursor<before)).reverse();
    const items=rows.slice(0,limit).map(({bytes,request_id,conversation,cursor,...row})=>({...row,referenced:Object.values(JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}')).some((turn:any)=>turn.conversation===chat&&turn.attachment_ids?.includes(row.attachment_id))}));
    return {items,has_more:rows.length>limit,next_before:rows.length>limit?rows[limit-1].cursor:0};
  }
  if(method==='GET'&&/^\/v1\/conversations\/[^/]+\/attachments\/[^/]+\/content\?/.test(path)){
    const url=new URL(path,'http://fixture'),id=path.split('/')[5],offset=Number(url.searchParams.get('offset')||0),limit=Number(url.searchParams.get('limit')||32768);
    const row=JSON.parse(localStorage.getItem('fixture.attachments')||'{}')[id];if(!row||row.state!=='ready')throw new ServiceError('not_found');
    const bytes=(row.bytes as number[]).slice(offset,offset+limit);return {attachment_id:id,offset,next_offset:offset+bytes.length,size_bytes:row.size_bytes,sha256:row.sha256,data:btoa(String.fromCharCode(...bytes)),complete:offset+bytes.length===row.size_bytes};
  }
  if(path.includes('/attachments')){
    const parts=path.split('/'),chat=parts[3],data=JSON.parse(localStorage.getItem('fixture.attachments')||'{}');
    const save=()=>localStorage.setItem('fixture.attachments',JSON.stringify(data));
    if(parts[5]==='cleanup-preview'&&method==='POST'){
      const items=(Object.values(data) as any[]).filter(row=>row.conversation===chat&&row.cleanupEligible&&row.state!=='ready'&&row.state!=='removed').map(row=>({attachment_id:row.attachment_id,original_name:row.original_name,state:row.state,stored_bytes:row.bytes.length}));
      const result={before:1000,sha256:'b'.repeat(64),has_more:false,next_after:'',items};localStorage.setItem('fixture.cleanup-review',JSON.stringify(result));return result;
    }
    if(parts[5]==='cleanup'&&method==='POST'){
      const review=JSON.parse(localStorage.getItem('fixture.cleanup-review')||'null');
      if(!review||body!.sha256!==review.sha256||JSON.stringify(body!.ids)!==JSON.stringify(review.items.map((row:any)=>row.attachment_id)))throw new ServiceError('conflict');
      for(const id of body!.ids){if(!data[id]||data[id].conversation!==chat||!data[id].cleanupEligible||data[id].state==='ready')throw new ServiceError('conflict');data[id].state='removed';data[id].bytes=[];}save();return {removed:body!.ids,pending:[]};
    }
    if(parts.length===5&&method==='POST'){
      let row=Object.values(data).find((value:any)=>value.conversation===chat&&value.request_id===body!.request_id) as any;
      if(!row){row={attachment_id:crypto.randomUUID().replaceAll('-',''),conversation:chat,original_name:body!.name,size_bytes:Number(body!.size),sha256:body!.sha256,request_id:body!.request_id,received_bytes:0,state:'uploading',bytes:[]};data[row.attachment_id]=row;save();}
      return {attachment:row};
    }
    const row=data[parts[5]];if(!row||row.conversation!==chat)throw new ServiceError('forbidden');
    if(parts[6]==='remove'&&method==='POST'){row.state='removed';row.bytes=[];save();}
    if(parts[6]==='chunks'&&method==='POST'){
      if(new URLSearchParams(location.search).has('attachmentOffline')&&!localStorage.getItem('fixture.attachment-offline')){localStorage.setItem('fixture.attachment-offline','1');throw new ServiceError('connection_failed');}
      const offset=Number(body!.offset),bytes=Array.from(atob(body!.data),c=>c.charCodeAt(0));
      if(offset===row.received_bytes){row.bytes.push(...bytes);row.received_bytes+=bytes.length;}
      if(row.received_bytes===row.size_bytes)row.state='ready';save();
    }
    return {attachment:row};
  }
  if(path.endsWith('/model-turns')&&method==='GET'){const id=path.split('/')[3];return {turns:Object.values(JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}')).filter((row:any)=>row.conversation===id)};}
  if(path.endsWith('/model-turns')&&method==='POST'){
    const id=path.split('/')[3],turns=JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}');
    if(new URLSearchParams(location.search).has('chatAdmissionSlow'))await new Promise(resolve=>setTimeout(resolve,2200));
    if(new URLSearchParams(location.search).has('chatAdmissionLost')&&!localStorage.getItem('fixture.admission-lost')){localStorage.setItem('fixture.admission-lost','1');throw new ServiceError('transport_unavailable',true);}
    const prior=Object.values(turns).find((t:any)=>t.conversation===id&&t.request_id===body!.request_id) as any;
    if(prior)return {turn_id:prior.id};
    const turn={id:crypto.randomUUID().replaceAll('-',''),conversation:id,project:fixtureProject(id),state:'planned',request_id:body!.request_id,user_message:0,attachment_ids:(raw as {attachment_ids?:string[]}).attachment_ids||[]};
    turns[turn.id]=turn;localStorage.setItem('fixture.normal-turns',JSON.stringify(turns));
    const rows=normalChatMessages[id]||[...fixtureRows(id)];rows.push({id:Math.max(0,...rows.map(r=>r.id))+1,role:'user',content:body!.content});normalChatMessages[id]=rows;
    turn.user_message=rows.at(-1)!.id;localStorage.setItem('fixture.normal-turns',JSON.stringify(turns));
    rows.push({id:Math.max(0,...rows.map(r=>r.id))+1,role:'tool',content:JSON.stringify({kind:'coding.project_inspected',files_searched:4,source_files:[{path:'src/app.ts',start_line:1,end_line:8}],git_repositories:0,commits:0,truncated:false})});
    const attachments=(raw as {attachment_ids?:string[]}).attachment_ids||[];
    if(attachments.length){const stored=JSON.parse(localStorage.getItem('fixture.attachments')||'{}');rows.push({id:Math.max(0,...rows.map(r=>r.id))+1,role:'tool',content:JSON.stringify({kind:'coding.attachments',files:attachments.map(id=>({id,name:stored[id].original_name,size_bytes:stored[id].size_bytes,sha256:stored[id].sha256,path:'attachment:'+id}))})});}
    localStorage.setItem('fixture.normal-messages',JSON.stringify(normalChatMessages));return {turn_id:turn.id};
  }
  if(path.endsWith('/response-status')&&method==='POST'){
    const chat=path.split('/')[3],turns=Object.values(JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}')) as any[];
    return {project:fixtureProject(chat),conversation:chat,items:turns.filter(row=>row.conversation===chat&&body!.message_ids.includes(row.user_message)).map(row=>({turn_id:row.id,message_id:row.user_message,state:row.state,...(['planned','generating'].includes(row.state)?{scheduling:row.unobserved?'unobserved':row.state==='generating'?'running':'not_started'}:{}),...(row.state==='failed'?{failure:row.failure||'generation_failed'}:{})}))};
  }
  if(path.startsWith('/v1/model-turns/')){
    const turns=JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}'),turn=turns[path.split('/')[3]];
    if(!turn)throw new ServiceError('not_found');
    const view=(value:any)=>({...value,turn_id:value.id,scheduling:['completed','failed','interrupted'].includes(value.state)?'terminal':value.state==='generating'?'running':'not_started'});
    if(path.endsWith('/stop')){if(['planned','generating'].includes(turn.state)){turn.state='interrupted';localStorage.setItem('fixture.normal-turns',JSON.stringify(turns));}const docs=localStorage.getItem('fixture.document-cancellation');return {...view(turn),...(docs?{document_cancellation:JSON.parse(docs)}:{})};}
    if(path.endsWith('/start')){
      if(turn.state==='planned')void dispatch('POST',`/v1/model-turns/${turn.id}/generate`,{}).catch(()=>{});
      if(new URLSearchParams(location.search).has('chatResponseLost')&&!localStorage.getItem('fixture.start-lost')){localStorage.setItem('fixture.start-lost','1');throw new ServiceError('transport_unavailable',true);}
      return view(JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}')[turn.id]);
    }
    if(method==='GET'&&turn.state==='completed'&&new URLSearchParams(location.search).has('chatRecoveryOffline')&&!localStorage.getItem('fixture.recovery-offline')){localStorage.setItem('fixture.recovery-offline','1');throw new ServiceError('transport_unavailable');}
    if(path.endsWith('/generate')&&turn.state==='planned'){
      turn.state='generating';localStorage.setItem('fixture.normal-turns',JSON.stringify(turns));
      if(new URLSearchParams(location.search).has('chatInvestigation')){
        const rows=normalChatMessages[turn.conversation];
        const push=(value:unknown)=>{rows.push({id:Math.max(0,...rows.map(r=>r.id))+1,role:'tool',content:JSON.stringify(value)});localStorage.setItem('fixture.normal-messages',JSON.stringify(normalChatMessages));};
        push({kind:'coding.investigation_call',round:1,context_bytes:1024,context_sha256:'0'.repeat(64)});
        await new Promise(resolve=>setTimeout(resolve,600));
        if(new URLSearchParams(location.search).has('chatDocumentSearch'))push({kind:'coding.investigation_result',round:1,action:'search',path:'attachment:'+'a'.repeat(32),name:'invoice.pdf',result:{line_basis:'extracted units, not original source lines',matches:[{locator:'page 1, OCR line 1',text:'Invoice <script>inert</script> 142'}],warnings:['OCR text may contain errors.'],truncated:true}});
        else push({kind:'coding.investigation_result',round:1,action:'read',path:'src/main.ts',result:{content:'export const days = 14;',start_line:1,end_line:1}});
        await new Promise(resolve=>setTimeout(resolve,2400));
      }
      if(new URLSearchParams(location.search).has('chatSlow'))await new Promise(resolve=>setTimeout(resolve,1800));
      if(new URLSearchParams(location.search).has('chatHold'))await new Promise<void>(resolve=>{const timer=setInterval(()=>{if(localStorage.getItem('fixture.release.'+turn.id)){clearInterval(timer);resolve();}},50);});
      const latest=JSON.parse(localStorage.getItem('fixture.normal-turns')||'{}');if(latest[turn.id]?.state!=='generating')return view(latest[turn.id]);
      turn.state='completed';latest[turn.id]=turn;const rows=normalChatMessages[turn.conversation];rows.push({id:Math.max(0,...rows.map(r=>r.id))+1,role:'assistant',content:'The package metadata lists TypeScript and Vite. This is a bounded metadata inspection; source contents were not read.'});
      localStorage.setItem('fixture.normal-turns',JSON.stringify(latest));localStorage.setItem('fixture.normal-messages',JSON.stringify(normalChatMessages));
      if(new URLSearchParams(location.search).has('chatResponseLost')&&!localStorage.getItem('fixture.normal-lost')){localStorage.setItem('fixture.normal-lost','1');throw new ServiceError('transport_unavailable',true);}
    }
    return view(turn);
  }

  if(path.endsWith('/revision')&&path.startsWith('/v1/coding-tasks/')){
    const id=path.split('/')[3],previous=id==='previous-task';
    const current=previous?'previous-proposal':String(task?.proposal_id||'proposal');
    if(method==='GET')return {schema_version:1,task_id:id,project_id:project,session_id:session,current_proposal_id:current,
      eligible:!previous&&new URLSearchParams(location.search).has('revisionBudget')&&task?.state==='waiting_review'&&!revisionRequest,
      reason:previous?'not_reviewable':new URLSearchParams(location.search).has('revisionBudget')&&!revisionRequest?null:'budget_exhausted',remaining_calls:revisionRequest||previous?0:new URLSearchParams(location.search).has('revisionBudget')?1:0,remaining_cycles:revisionRequest||previous?0:1,
      attempts:previous?[]:revisionRequest?[{proposal_id:'proposal',cycle:1,state:'rejected_review'},{proposal_id:'revised-proposal',cycle:2,state:'review'}]:[{proposal_id:'proposal',cycle:1,state:'review'}]};
    if(method==='POST'){
      const identity=JSON.stringify(body);
      if(revisionRequest&&revisionRequest!==identity)throw new ServiceError('conflict');
      if(!revisionRequest){revisionRequest=identity;task={...task,proposal_id:'revised-proposal',state:'waiting_review',phase:'review',calls:2};messages.push({id:messages.length+1,role:'user',content:body!.feedback});messages.push({id:messages.length+1,role:'tool',content:JSON.stringify({kind:'coding.revision_requested',task_id:'task',project_id:project,session_id:session})});}
      if(new URLSearchParams(location.search).has('lostRevision')&&!revisionResponseLost){revisionResponseLost=true;throw new ServiceError('request_failed',true);}
      return {...task};
    }
  }
  if(path==='/v1/repair-proposals/revised-proposal'){
    const original=await dispatch('GET','/v1/repair-proposals/proposal') as Record<string,unknown>;
    return {...original,id:'revised-proposal',response_sha256:'d'.repeat(64),response:{...(original.response as Record<string,unknown>),summary:'Address the requested deadline review.'}};
  }
  if(method==='GET'&&path==='/v1/provider-models'){
    // Synthetic probe freshness follows fixture time; stale evidence is explicit.
    const observedAt=new Date(Date.now()-(new URLSearchParams(location.search).has('staleModelProbe')?8*86400000:1000)).toISOString();
    const reviewedDate=new Date(Date.now()-(new URLSearchParams(location.search).has('staleModelDocs')?8*86400000:1000)).toISOString().slice(0,10);
    const result:{schema_version:number;latency_status:string;account_cost_status:string;models:Model[]}={schema_version:1,latency_status:'not_benchmarked',account_cost_status:'unknown',models:[
    {model_id:'11111111-1111-4111-8111-111111111111',provider_id:'22222222-2222-4222-8222-222222222222',provider_code:'groq',provider_name:'Groq',model_code:'openai/gpt-oss-20b',display_name:'GPT OSS 20B',input_token_limit:131072,output_token_limit:65536,supports_reasoning:true,published_tokens_per_second:1000,documentation_url:'https://console.groq.com/docs/models',documentation_verified_at:reviewedDate,discovered_at:'2026-10-26T12:00:00Z',metadata_source:'provider_api+reviewed_docs',probe_summary:{probe_kind:'status_json_v1',state:'valid_json_response',elapsed_client_ms:2000,observed_at:observedAt,error_code:null}},
    {model_id:'33333333-3333-4333-8333-333333333333',provider_id:'44444444-4444-4444-8444-444444444444',provider_code:'gemini',provider_name:'Google Gemini',model_code:'gemini-3.8-flash',display_name:'Gemini Flash',input_token_limit:1048576,output_token_limit:65536,supports_reasoning:true,published_tokens_per_second:null,documentation_url:'https://ai.google.dev/api/models',documentation_verified_at:null,discovered_at:'2026-10-26T12:00:00Z',metadata_source:'provider_api',probe_summary:{probe_kind:'status_json_v1',state:'request_failed',elapsed_client_ms:1,observed_at:observedAt,error_code:'provider_http_504'}}]};
    if(new URLSearchParams(location.search).has('pickerModels')){
      const base=result.models[0];
      result.models.push({...base,model_id:'55555555-5555-4555-8555-555555555555',model_code:'openai/gpt-oss-120b',display_name:'GPT-OSS 120B',probe_summary:{...base.probe_summary!,elapsed_client_ms:1400}},
        {...base,model_id:'77777777-7777-4777-8777-777777777777',provider_id:'44444444-4444-4444-8444-444444444444',provider_code:'gemini',provider_name:'Google Gemini',model_code:'gemini-3.5-flash-lite',display_name:'Gemini 3.5 Flash-Lite',probe_summary:{...base.probe_summary!,elapsed_client_ms:7500}});
    }
    if(new URLSearchParams(location.search).has('duplicateModels'))result.models.push({...result.models[0],model_id:'88888888-8888-4888-8888-888888888888',provider_id:'99999999-9999-4999-8999-999999999999',provider_code:'nvidia',provider_name:'NVIDIA NIM',documentation_url:'https://docs.api.nvidia.com/nim/reference/llm-apis',published_tokens_per_second:null,probe_summary:null});
    return result;
  }

  if(method==='GET'&&path==='/v1/provider-credentials')return {schema_version:1,credentials:[{provider_id:'22222222-2222-4222-8222-222222222222',provider_code:'groq',key_slot:'GROQ_API_KEY_1',is_enabled:true,protection_scheme:'windows_dpapi_v1'}]};
  if(path.includes('/model-bindings')){
    const projectId=path.split('/')[3];
    if(method==='GET')return {schema_version:1,project_id:projectId,bindings:modelBindings.filter(b=>b.project_id===projectId)};
    if(path.endsWith('/disable')){const id=path.split('/')[5],row=modelBindings.find(b=>b.binding_id===id&&b.project_id===projectId);if(row)row.is_enabled=false;return {binding_id:id,is_enabled:false};}
    const input=raw as Record<string,unknown>;let row=modelBindings.find(b=>b.project_id===projectId&&b.request_id===input.request_id);
    if(!row){const id=crypto.randomUUID();row={...input,binding_id:id,project_id:projectId,provider_code:'groq',model_code:'openai/gpt-oss-20b',runtime_provider:'catalogue_'+id.replaceAll('-',''),is_enabled:true,starts_work:false};modelBindings.push(row);localStorage.setItem('fixture.model-bindings',JSON.stringify(modelBindings));}
    if(new URLSearchParams(location.search).has('binding_lost')&&!bindingResponseLost){bindingResponseLost=true;throw new ServiceError('connection_failed',true);}
    return row;
  }
  if(method==='GET' && path==='/v1/model-providers') return {schema_version:1,scope_id:'a'.repeat(64),
    adapters:[{key:'gemini_generate_content',label:'Gemini GenerateContent'},{key:'openai_chat_completions',label:'OpenAI-compatible Chat Completions'}],providers:providerRows.map(p=>({...p}))};
  if(method==='POST' && path.startsWith('/v1/model-providers/')) {
    const input=raw as Record<string,unknown>;
    const receipt=providerReceipts.get(String(input.request_id));
    if(receipt)return {...receipt,replayed:true};
    const id=path.split('/')[3],existing=providerRows.find(p=>p.provider_id===id);
    if(id!=='create'&&(!existing||existing.revision!==input.expected_revision))throw new ServiceError('conflict');
    const provider={provider_id:existing?.provider_id||crypto.randomUUID(),provider_code:input.provider_code,display_name:input.display_name,
      adapter_key:input.adapter_key,base_url:input.base_url,is_enabled:input.is_enabled,revision:existing?Number(existing.revision)+1:0,
      created_at:existing?.created_at||new Date().toISOString(),updated_at:new Date().toISOString()};
    if(existing)Object.assign(existing,provider);else providerRows.push(provider);
    const result={provider,replayed:false,request_id:String(input.request_id)};providerReceipts.set(String(input.request_id),result);
    if(new URLSearchParams(location.search).get('provider_lost')==='1'&&!providerResponseLost){providerResponseLost=true;throw new ServiceError('connection_failed',true);}
    return result;
  }
  if(method==="GET"&&/^\/v1\/projects\/[^/]+\/chats\/[^/]+$/.test(path)) {
    const parts=path.split("/");return {project_id:parts[3],chat:fixtureInfo(parts[3],parts[5])};
  }
  if(method==="POST"&&path.endsWith("/message-search")) {
    const input=raw as {query:string;include_archived:boolean;include_tools:boolean;before:number;snapshot:number;limit:number};
    const p=path.split("/")[3],source=p==="project"?[...messages.map(row=>({...row,conversation:"session"})),...olderMessages.map(row=>({...row,conversation:"older-session"}))]:[];
    const snapshot=input.snapshot||Math.max(0,...source.map(row=>row.id)),query=input.query.trim();
    const hits=source.filter(row=>row.id<=snapshot&&(!input.before||row.id<input.before)&&(input.include_tools||row.role!=="tool")&&(input.include_archived||!fixtureInfo(p,row.conversation).archived)&&row.content.toLowerCase().includes(query.toLowerCase())).sort((a,b)=>b.id-a.id);
    const results=hits.slice(0,input.limit).map(row=>{const info=fixtureInfo(p,row.conversation);const start=Math.max(0,row.content.toLowerCase().indexOf(query.toLowerCase())-60);return {conversation_id:row.conversation,message_id:row.id,role:row.role,title:info.title,archived:info.archived,snippet:row.content.slice(start,start+240)};});
    return {project_id:p,query,snapshot,results,has_more:hits.length>input.limit,next_before:hits.length>input.limit?results.at(-1)!.message_id:0};
  }
  if(method==="GET"&&path.includes("/message-window")) {
    const url=new URL("http://preview"+path),id=path.split("/")[3],message=Number(url.searchParams.get("message")),limit=Number(url.searchParams.get("limit")||20),source=fixtureRows(id);
    const half=Math.floor(limit/2),newer=source.filter(row=>row.id>message).sort((a,b)=>a.id-b.id),before=newer.length>half?newer[half].id:0;
    const matching=source.filter(row=>!before||row.id<before).slice().sort((a,b)=>b.id-a.id),rows=matching.slice(0,limit).reverse();
    return {project_id:fixtureProject(id),conversation_id:id,anchor_id:message,messages:rows,has_more:matching.length>limit,next_before:matching.length>limit?rows[0].id:0,has_newer:!!before};
  }
  if(method === "POST" && path.endsWith("/chat-catalog")) {
    const input=raw as {search:string;archived:boolean;limit:number};
    const ownerProject=path.split("/")[3];
    const metadata=JSON.parse(localStorage.getItem("fixture.chat-metadata")||"{}");
    const ids=ownerProject==="project"?(new URLSearchParams(location.search).has("extraChat")?["session","second-session"]:["session"]):ownerProject==="other-project"?["other-session"]:folderChatIds();
    const rows=ids.map(id=>{
      const local=fixtureRows(id);
      const value=metadata[id]||{};
      const automatic=local.find(row=>row.role==="user")?.content.replace(/\s+/g," ").trim().slice(0,120)||"New chat";
      return {id,title:value.title||automatic,custom_title:!!value.title,pinned:!!value.pinned,archived:!!value.archived,revision:value.revision||0,message_count:local.length};
    }).filter(row=>row.archived===input.archived && row.title.toLowerCase().includes(input.search.toLowerCase()));
    return {project_id:ownerProject,chats:rows.slice(0,input.limit),has_more:rows.length>input.limit};
  }
  if(method === "POST" && path.endsWith("/chat-metadata")) {
    const id=path.split("/")[3], input=raw as {request_id:string;expected_revision:number;title:string|null;pinned:boolean;archived:boolean};
    const metadata=JSON.parse(localStorage.getItem("fixture.chat-metadata")||"{}");
    const requests=JSON.parse(localStorage.getItem("fixture.chat-requests")||"{}");
    const key=id+":"+input.request_id;
    if(requests[key])return requests[key];
    if((metadata[id]?.revision||0)!==input.expected_revision)throw new ServiceError("conflict");
    const automatic=id==="session"?messages.find(row=>row.role==="user")?.content.replace(/\s+/g," ").trim().slice(0,120)||"New chat":"New chat";
    metadata[id]={title:input.title,pinned:input.pinned,archived:input.archived,revision:input.expected_revision+1};
    const result={...metadata[id],id,title:input.title||automatic,custom_title:input.title!==null,message_count:id==="session"?messages.length:0};
    requests[key]=result;
    localStorage.setItem("fixture.chat-metadata",JSON.stringify(metadata));localStorage.setItem("fixture.chat-requests",JSON.stringify(requests));
    if(new URLSearchParams(location.search).has("lostChatEdit")&&!chatResponseLost){chatResponseLost=true;throw new ServiceError("connection_failed",true);}
    return result;
  }
  if (method === "GET" && path.includes("/message-page")) {
    const url = new URL("http://preview" + path);
    const before = Number(url.searchParams.get("before") || 0);
    const limit = Number(url.searchParams.get("limit") || 20);
    const source = fixtureRows(path.split("/")[3]);
    const matching = source.filter(m => !before || m.id < before).slice().reverse();
    const page = matching.slice(0, limit).reverse();
    return {messages: page, has_more: matching.length > limit, next_before: matching.length > limit ? page[0].id : 0};
  }
  if (path.includes("/source-activation")) {
    const id = path.split("/")[3],
      active = activatedProjects[id];
    if (method === "GET")
      return {
        version: 1,
        project_id: id,
        available: true,
        runtimes: [
          {
            id: "d".repeat(64),
            kind: "python-unittest",
            executable: "C:\\Python\\python.exe",
          },
        ],
        workers: [
          { id: "e".repeat(64), name: "Local owner · background worker" },
        ],
        activations: active
          ? [{ request_id: active.request_id, preparation: active.preparation }]
          : [],
      };
    const input = raw as Record<string, unknown>;
    const selected = sourcePreparations[String(input.preparation)];
    const sourcePlan = selected?.plan as Record<string, unknown> | undefined;
    const config = {
      project: id,
      workspace: "workspace:prepared-demo",
      source: "source:prepared-demo",
      directory: "C:\\State\\prepared",
      selected: sourcePlan?.files || [],
      profile: {
        name: "prepared-tests",
        argv: ["C:\\Python\\python.exe", "-m", "unittest", "test_app.py"],
        protected_paths: sourcePlan?.protected_paths || [],
      },
    };
    if (path.endsWith("/preview"))
      return {
        sha256: "f".repeat(64),
        plan: {
          version: 1,
          project_id: id,
          preparation: input.preparation,
          starts_work: false,
          config,
          mode: input.mode,
        },
      };
    if (path.endsWith("/confirm"))
      activatedProjects[id] = {
        request_id: String(input.request_id),
        preparation: String(input.preparation),
        mode: String(input.mode),
        config,
      };
    if (path.endsWith("/withdraw") && !active)
      return { withdrawn: true, activation: null };
    const value = activatedProjects[id];
    return {
      withdrawn: false,
      activation: value
        ? {
            project_id: id,
            request_id: value.request_id,
            config: value.config,
            active: true,
            reconciliation_required: false,
            starts_work: false,
          }
        : null,
    };
  }
  if (path.includes("/source-setup")) {
    const id = path.split("/")[3];
    if (method === "GET")
      return {
        preparations: Object.entries(sourcePreparations)
          .filter(([, v]) => v.project_id === id)
          .map(([request_id, v]) => ({ request_id, state: v.state })),
      };
    if (path.endsWith("/request"))
      return { preparation: sourcePreparations[body!.request_id] || null };
    const input = raw as {
      files: string[];
      protected_paths: string[];
      request_id: string;
    };
    const plan = {
      version: 1,
      project_id: id,
      request_id: input.request_id,
      files: input.files,
      protected_paths: input.protected_paths,
      input_hashes: Object.fromEntries(
        (input.files || []).map((p) => [p, "a".repeat(64)]),
      ),
      execution_enabled: false,
      provider_calls: false,
      policy_changes: false,
    };
    if (path.endsWith("/preview")) return { sha256: "c".repeat(64), plan };
    if (path.endsWith("/withdraw"))
      sourcePreparations[input.request_id] ||= {
        project_id: id,
        request_id: input.request_id,
        state: "withdrawn",
        execution_enabled: false,
      };
    if (path.endsWith("/prepare"))
      sourcePreparations[input.request_id] ||= {
        project_id: id,
        request_id: input.request_id,
        state: "prepared",
        plan,
        snapshot_intact: true,
        source_current: true,
        reconciliation_required: false,
        execution_enabled: false,
      };
    return { preparation: sourcePreparations[input.request_id] };
  }
  if (path.includes("/coding-setup")) {
    const id = path.split("/")[3];
    const active = activatedProjects[id];
    if (method === "GET" && active) {
      const profile = active.config.profile as {
        name: string;
        protected_paths: string[];
      };
      return {
        schema_version: 1,
        project_id: id,
        policy_version: 2,
        permission_mode: active.mode,
        policy_changes_allowed: false,
        scopes: [
          {
            resource: active.config.workspace,
            files: active.config.selected,
            profiles: [
              { name: profile.name, protected_paths: profile.protected_paths },
            ],
          },
        ],
        providers: [{ name: "fixture-model", model: "fixture" },...bindingProviders(id)],
      };
    }
    if (method === "GET")
      return {
        schema_version: 1,
        project_id: id,
        policy_version: 1,
        permission_mode: id === project ? "full" : "read_only",
        policy_changes_allowed: false,
        scopes:
          id === project
            ? [
                {
                  resource: "workspace:e2e",
                  files: new URLSearchParams(location.search).has('largeContext')
                    ? Array.from({length:32}, (_,index) => `src/file-${index}.ts`)
                    : ["src/runner.ts", "tests/runner.test.ts"],
                  profiles: [
                    {
                      name: "protected-tests",
                      protected_paths: new URLSearchParams(location.search).has('largeContext')
                        ? Array.from({length:31}, (_,index) => `src/file-${index}.ts`)
                        : ["tests/runner.test.ts"],
                    },
                  ],
                },
              ]
            : [],
        providers: [{ name: "fixture-model", model: "fixture" },...bindingProviders(id)],
      };
    if (path.endsWith("/request"))
      return { connection: ownerRequests[body!.request_id] || null };
    if (path.endsWith("/withdraw"))
      return {
        withdrawn: !ownerRequests[body!.request_id],
        connection: ownerRequests[body!.request_id] || null,
      };
    const input = raw as {
      template: Record<string, unknown>;
      total_calls: number;
      expires: number;
      request_id?: string;
    };
    if (path.endsWith("/preview"))
      return {
        sha256: "b".repeat(64),
        plan: {
          schema_version: 1,
          project_id: id,
          permission_mode: "full",
          policy_version: 1,
          template: input.template,
          total_calls: input.total_calls,
          expires: input.expires,
          model: "fixture",
          test_profile: {
            argv: ["python", "-m", "unittest"],
            protected_paths: ["tests/runner.test.ts"],
          },
          selected_hashes: { "src/runner.ts": "a".repeat(64) },
          starts_work: false,
          changes_policy: false,
          credential: "current-owner-controller",
        },
      };
    if (path.endsWith("/confirm")) {
      const result = ownerRequests[input.request_id!] || {
        id: "owner-connection",
        schema_version: 1,
        project_id: id,
        credential_matches: true,
        state: "active",
        expires: input.expires,
        total_calls: input.total_calls,
        remaining_calls: input.total_calls,
        template: { ...input.template, skills: [] },
      };
      if (!ownerRequests[input.request_id!]) ownerConnections.push(result);
      ownerRequests[input.request_id!] = result;
      return result;
    }
  }
  if (path === "/v1/coding-workspaces/preview")
    return {
      plan: {
        version: 1,
        directory: body?.directory,
        name: body?.name?.trim(),
        mode: activatedProjects["folder-project"]?.mode || "read_only",
        execution_enabled: false,
        source_access_granted: false,
      },
      sha256: "a".repeat(64),
      existing_project: folderProject?.id || null,
    };
  if (path === "/v1/coding-workspaces/register") {
    if(body?.open_chat)folderSession=true;
    folderProject ||= {
      id: "folder-project",
      name: body!.name,
      directory: body!.directory,
    };
    localStorage.setItem("fixture.folder-project",JSON.stringify(folderProject));
    return {
      project_id: folderProject.id,
      created: true,
      execution_enabled: false,
      ...(body?.open_chat?{conversation_id:'folder-session'}:{}),
    };
  }
  if (path.endsWith("/coding-workspace"))
    return {
      workspace: path.includes("/folder-project/")
        ? {
            directory: folderProject!.directory,
            available: true,
            execution_enabled: false,
            source_access_granted: false,
          }
        : null,
    };
  if (path.includes("/projects/folder-project/")) {
    if (path.endsWith("/dashboard"))
      return {
        project: {
          id: "folder-project",
          name: folderProject!.name,
          mode: "read_only",
        },
        conversations: folderChatIds().map(id=>({id,message_count:fixtureRows(id).length})),
        approvals: [],
        workspaces: [],
      };
    if (path.endsWith("/coding-connections")) return { connections: [] };
    if (path.endsWith("/conversations") && method === "POST") {
      folderSession = true;const id='folder-session-'+crypto.randomUUID().slice(0,8);normalChatMessages[id]=[];localStorage.setItem('fixture.normal-messages',JSON.stringify(normalChatMessages));
      return {conversation_id:id};
    }
  }
  if (path.includes("/conversations/folder-session/")) {
    if (path.includes("/messages")) return { messages: fixtureRows("folder-session") };
    if (path.includes("/coding-history")) return { jobs: [] };
  }
  if (path.includes("/projects/other-project/")) {
    if (path.endsWith("/dashboard"))
      return {
        project: {
          id: "other-project",
          name: "Internal product lab",
          mode: "ask",
        },
        conversations: [{ id: "other-session", message_count: 0 }],
        approvals: [],
        workspaces: [],
      };
    if (path.endsWith("/coding-connections")) return { connections: [] };
  }
  if (path.includes("/conversations/other-session/")) {
    if (path.includes("/messages")) return { messages: [] };
    if (path.includes("/coding-history")) return { jobs: [] };
  }
  if (path === "/v1/projects")
    return {
      projects: [
        { id: project, name: "Skyra E2E Suite" },
        { id: "other-project", name: "Internal product lab" },
        ...(folderProject ? [folderProject] : []),
      ],
    };
  if (path.endsWith("/dashboard"))
    return {
      project: {
        id: path.split("/")[3],
        name: "Skyra E2E Suite",
        mode: "full",
      },
      conversations: [{ id: session, message_count: messages.length },...(new URLSearchParams(location.search).has("extraChat")?[{id:"second-session",message_count:0}]:[])],
      runtime:{providers:[{name:"fixture-model",model:"fixture-model"},...bindingProviders(project)]},
      approvals: [],
      workspaces: [
        {
          resource: "workspace:e2e",
          files: ["src/runner.ts", "src/actions.ts", "tests/runner.test.ts"],
        },
      ],
    };
  if(path.endsWith("/coding-connections")&&new URLSearchParams(location.search).has("noAccess"))return {connections:ownerConnections};
  if (path.endsWith("/coding-connections"))
    return {
      connections: [
        ...ownerConnections,
        {
          id: connection,
          state: "active",
          credential_matches: true,
          expires: Date.now() / 1000 + 3600,
          remaining_calls: 4,
          total_calls: 8,
          template: {
            resource: "workspace:e2e",
            provider: "fixture-model",
            profile: "protected-tests",
            mode: "feature",
            auto_accept: false,
            max_calls: 2,
            files: ["src/runner.ts", "tests/runner.test.ts"],
            skills: ["bounded-testing"],
          },
        },
      ],
    };
  if (path.includes("/messages"))
    return {
      messages: messages
        .filter(
          (m) =>
            m.id >
            Number(
              new URL("http://preview" + path).searchParams.get("after") || 0,
            ),
        )
        .slice(0, 20),
    };
  if (path.includes("/coding-history"))
    return {
      jobs: task
        ? [{ id: "task", goal: "Implement bounded browser execution", ...task }]
        : [],
    };
  if (method === "POST" && path.endsWith("/coding-command-request"))
    return {
      command: requests[body!.request_id]
        ? { ...(requests[body!.request_id] as object), task: { ...task } }
        : null,
    };
  if (method === "POST" && path.endsWith("/coding-command-withdraw")) {
    if (requests[body!.request_id])
      return {
        schema_version: 1,
        withdrawn: false,
        conversation_id: session,
        connection_id: connection,
        command: requests[body!.request_id],
      };
    messages.push({
      id: messages.length + 1,
      role: "tool",
      content: JSON.stringify({ kind: "coding.withdrawn" }),
    });
    return {
      schema_version: 1,
      withdrawn: true,
      conversation_id: session,
      connection_id: connection,
      command: null,
      message_id: messages.length,
    };
  }
  if (method === "POST" && path.endsWith("/coding-commands")) {
    if (requests[body!.request_id]) return requests[body!.request_id];
    task = {
      schema_version: 1,
      task_id: "task",
      goal: body!.goal,
      connection_id: connection,
      project_id: project,
      session_id: session,
      origin: "desktop",
      state: new URLSearchParams(location.search).has('pendingProposal') ? 'running' : "waiting_review",
      phase: "generate",
      calls: 1,
      steps: 3,
      control: null,
      deadline: Date.now() / 1000 + 3600,
      diagnostics: { observed_at: 1000, last_progress_at: 800, next_due: 999,
        runner_state: new URLSearchParams(location.search).has('stalerunner') ? 'stale' : 'recent',
        runner_age_seconds: new URLSearchParams(location.search).has('stalerunner') ? 300 : 1 },
      proposal_id: "proposal",
      run_id: null,
    };
    messages.push({
      id: messages.length + 1,
      role: "user",
      content: body!.goal,
    });
    messages.push({
      id: messages.length + 1,
      role: "tool",
      content: JSON.stringify({
        kind: "coding.submitted",
        task_id: "task",
        interpretation: "Submission acknowledged; not completion or delivery.",
      }),
    });
    return (requests[body!.request_id] = receipt());
  }
  if (path.startsWith("/v1/coding-tasks/task/source-delivery")) {
    if (path.endsWith("/source-delivery")) { if(new URLSearchParams(location.search).has("resultUnavailable"))throw new Error("Fixture deliveries unavailable"); return {task_id:"task",run_id:"run",targets:["source:fixture"],deliveries:Object.values(deliveryRequests).map(d=>new URLSearchParams(location.search).has("fastdelivery")?{...d,state:"succeeded"}:d)};}
    if (path.endsWith("/preview")) return {sha256:"a".repeat(64),plan:{task_id:"task",project_id:"project",run_id:"run",target:"source:fixture",
      source_directory:"C:/Skyra/e2e",policy_version:1,mode:"ask",grants_source_write:true,
      delivery:{target:"source:fixture",run:"run",changes:[{path:"src/runner.ts",before_sha256:"b".repeat(64),sha256:"c".repeat(64),patch:"-timeout = 0\n+timeout = 30_000"}]}}};
    const id=String(body?.request_id);
    if(path.endsWith("/request")) return {delivery:deliveryRequests[id] || null};
    if(path.endsWith("/withdraw")) {if(!deliveryRequests[id])deliveryWithdrawn.add(id);return {delivery:deliveryRequests[id] || null};}
    if(path.endsWith("/confirm")) {
      if(deliveryWithdrawn.has(id)) throw new Error("Delivery intent was withdrawn");
      deliveryRequests[id] ||= {id:"delivery",run:"run",target:"source:fixture",state:"queued",sha256:"d".repeat(64),evidence:[]};
      if(new URLSearchParams(location.search).has("lostdelivery") && !deliveryResponseLost) {deliveryResponseLost=true;throw new Error("Response lost; reconcile the original request.");}
      return deliveryRequests[id];
    }
  }
  if(path==='/v1/coding-tasks/previous-task'){
    const observed=window as unknown as {savedEvidenceReads?:number};observed.savedEvidenceReads=(observed.savedEvidenceReads||0)+1;
    if(new URLSearchParams(location.search).has('savedResultDelay'))await new Promise(resolve=>setTimeout(resolve,600));
    return {
    schema_version:1,task_id:'previous-task',project_id:new URLSearchParams(location.search).has('foreignHistory')?'other-project':project,session_id:session,connection_id:connection,
    origin:'desktop',state:'completed',phase:'done',calls:1,steps:4,control:null,deadline:1000,proposal_id:'previous-proposal',run_id:'previous-run',
  };}
  if(path==='/v1/repair-proposals/previous-proposal')return {id:'previous-proposal',project,run:'previous-run',state:'accepted',context_sha256:'a'.repeat(64),response_sha256:'b'.repeat(64),
    context:{files:[{path:'src/previous.ts',content:'export const answer = 41;\n',sha256:'c'.repeat(64),protected:false}]},
    response:{summary:'Correct the previous answer.',patches:[{path:'src/previous.ts',expected_sha256:'c'.repeat(64),old:'41',new:'42'}]}};
  if(path==='/v1/coding-runs/previous-run')return {id:'previous-run',project,state:'ready_for_review',steps:[{action:'execute',payload:{operation:'test'},expect:'failure'},{action:'write',payload:{operation:'patch'},expect:'success'},{action:'execute',payload:{operation:'test'},expect:'success'}],results:[{state:'failed',expectation_met:true,evidence:['evidence:baseline']},{state:'succeeded',expectation_met:true,evidence:[]},{state:'succeeded',expectation_met:true,evidence:['evidence:protected-tests']}]};
  if(path==='/v1/coding-runs/run') {
    if(new URLSearchParams(location.search).has('resultDelay')){await new Promise(resolve=>setTimeout(resolve,400));(window as unknown as {resultReadCompleted:boolean}).resultReadCompleted=true;}
    if(new URLSearchParams(location.search).has('resultUnavailable'))throw new Error('Fixture execution unavailable');
    return {id:'run',project,state:'ready_for_review',steps:[{action:'execute',payload:{operation:'test'},expect:'complete'},{action:'write',payload:{operation:'patch'},expect:'success'},{action:'execute',payload:{operation:'test'},expect:'success'},{action:'read',payload:{operation:'diff'},expect:'success'}],results:[{state:'failed',expectation_met:true,evidence:['baseline']},{state:'succeeded',expectation_met:true,evidence:[]},{state:'succeeded',expectation_met:true,evidence:['protected-tests']},{state:'succeeded',expectation_met:true,evidence:['diff']}]};
  }
  if(path==='/v1/coding-tasks/previous-task/source-delivery')return {task_id:'previous-task',run_id:'previous-run',targets:[],deliveries:[{id:'previous-delivery',run:'previous-run',target:'source:fixture',state:'succeeded',sha256:'d'.repeat(64),evidence:[]}]};
  if (path === "/v1/coding-tasks/task") {
    if (pendingProposalSeen && task?.state === 'running') task = {...task, state:'waiting_review', phase:'review'};
    return { ...task };
  }
  if (path === "/v1/repair-proposals/proposal" && new URLSearchParams(location.search).has('pendingProposal') && !pendingProposalSeen) {
    pendingProposalSeen = true;
    return {id:'proposal',project,state:'generating',context_sha256:'a'.repeat(64),response_sha256:'b'.repeat(64),context:{},response:null};
  }
  if (path === "/v1/repair-proposals/proposal")
    return {
      model: 'fixture-model',
      id: "proposal",
      run: new URLSearchParams(location.search).has("resultMismatch")?"foreign-run":task?.run_id||null,
      project: new URLSearchParams(location.search).has('invalidReview')?'foreign':project,
      state: "ready",
      context_sha256: "a".repeat(64),
      response_sha256: "b".repeat(64),
      context: {
        files: [
          {
            path: "src/runner.ts",
            content: new URLSearchParams(location.search).has('multiRegionReview')?navigationSource:new URLSearchParams(location.search).has('largeReview')?'// retained\n'.repeat(6001)+'export const timeout = 0;\n':(new URLSearchParams(location.search).has('longLineReview')?'// '+ 'long source identifier '.repeat(90)+'\n':'')+"// Browser deadline\nexport const timeout = 0;\n// Keep the remaining module\n",
            sha256: "c".repeat(64),
            protected: false,
          },
          ...(new URLSearchParams(location.search).has('multiFileReview')?[{path:'src/new.ts',content:'',sha256:'absent',exists:false,protected:false}]:[]),
        ],
      },
      response: {
        summary: new URLSearchParams(location.search).has("resultSafety")?'Apply a safe deadline <img src=x onerror="window.resultExecuted=1">':"Apply a bounded browser operation deadline.",
        patches: [
          {
            path: "src/runner.ts",
            expected_sha256: "c".repeat(64),
            old: new URLSearchParams(location.search).has('multiRegionReview')?navigationSource:"timeout = 0",
            new: new URLSearchParams(location.search).has('multiRegionReview')?navigationSource.replace('timeout = 0','timeout = 30_000').replace('enabled = false','enabled = true'):"timeout = 30_000",
          },
          ...(new URLSearchParams(location.search).has('multiFileReview')?[{path:'src/new.ts',expected_sha256:'absent',old:'',new:'// <img src=x onerror="window.reviewExecuted=1">\nexport const ready = true;\n'}]:[]),
        ],
      },
    };
  if (path.endsWith("/accept-proposal")) {
    task = {
      ...task,
      state: "completed",
      phase: "test",
      steps: 6,
      run_id: "run",
    };
    return { ...task };
  }
  if (path.endsWith("/observe") || path.endsWith("/cancel")) {
    if (path.endsWith("/cancel") && task?.state !== "completed")
      task = { ...task, state: "cancelled", control: null };
    messages.push({
      id: messages.length + 1,
      role: "tool",
      content: JSON.stringify({ kind: "coding.observed", task: { ...task } }),
    });
    return {
      schema_version: 1,
      conversation_id: session,
      task: { ...task },
      status_message_id: messages.length,
    };
  }
  if (path.endsWith("/conversations") && method === "POST")
    return { conversation_id: session };
  throw new Error("Preview operation unavailable");
}

import { useEffect, useRef, useState } from 'react';
import { invoke, isTauri } from '@tauri-apps/api/core';
import { WorkspaceClient, type WorkspaceReview } from '../../../packages/client/src/workspaces.ts';
import { transport, preview } from './transport';
import Modal from './Modal';

const client = new WorkspaceClient(transport);
const journalKey = 'skyra-code.workspace-intent.v1';
type Intent = { review: WorkspaceReview; requestId: string };
function pendingIntent(): Intent | null {
  const raw = localStorage.getItem(journalKey);
  if (!raw) return null;
  const value = JSON.parse(raw) as Intent;
  if (!value || typeof value.requestId !== 'string' || !value.requestId || value.requestId.length > 256 ||
      !value.review || typeof value.review.name !== 'string' || !value.review.name.trim() || value.review.name.length > 256 ||
      typeof value.review.directory !== 'string' || !value.review.directory || value.review.directory.length > 4096 ||
      !/^[a-f0-9]{64}$/.test(value.review.sha256))
    throw new Error('The saved project opening request is damaged. It has been kept for recovery.');
  return value;
}
function folderName(path: string) { return path.split(/[\\/]/).filter(Boolean).at(-1) || ''; }

export default function WorkspaceOnboarding({close,registered}:{close:()=>void;registered:(id:string,conversation?:string)=>Promise<void>}) {
  const [directory,setDirectory]=useState(''),[name,setName]=useState('');
  const [intent,setIntent]=useState<Intent|null>(null),[corrupt,setCorrupt]=useState(false);
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  const gate=useRef(false);
  useEffect(()=>{
    try { const saved=pendingIntent(); if(saved){setIntent(saved);setDirectory(saved.review.directory);setName(saved.review.name);} }
    catch(e){setCorrupt(true);setError(e instanceof Error?e.message:String(e));}
  },[]);
  async function action(fn:()=>Promise<void>){
    if(gate.current)return;
    gate.current=true;setBusy(true);setError('');
    try{await fn();}catch(e){setError(e instanceof Error?e.message:String(e));}
    finally{gate.current=false;setBusy(false);}
  }
  function choose(value:string){
    if(!name.trim()||name===folderName(directory))setName(folderName(value));
    setDirectory(value);
  }
  function open(){void action(async()=>{
    // Validation and identity binding are internal; opening a folder grants no execution authority.
    const next=intent||{review:await client.preview(directory.trim(),name.trim()),requestId:crypto.randomUUID()};
    localStorage.setItem(journalKey,JSON.stringify(next));setIntent(next);
    const result=await client.register(next.review,next.requestId,true);
    await registered(result.project,result.conversation);
    localStorage.removeItem(journalKey);close();
  });}
  return <Modal titleId="workspace-heading" close={()=>{if(!gate.current)close();}} className="folder-dialog">
    <header className="section-heading"><h2 id="workspace-heading">Open a project folder</h2><button aria-label="Close folder setup" disabled={busy} onClick={close}>×</button></header>
    <form className="folder-open-form" onSubmit={e=>{e.preventDefault();if(!busy&&!corrupt&&(intent||directory.trim()&&name.trim()))open();}}>
      <div className="folder-dialog-body">
        <p className="folder-intro">Choose a folder to open a new chat in that project.</p>
        {preview&&<p className="notice">Design preview only. No real folder is opened.</p>}
        {intent&&<p role="status">Opening was interrupted. Continue to recover the same project and chat.</p>}
        <label>Project folder<div className="folder-field"><input data-initial-focus aria-label="Project folder" value={directory} disabled={busy||!!intent||corrupt} placeholder="C:\\Projects\\my-project" onChange={e=>choose(e.target.value)}/><button type="button" disabled={busy||!!intent||corrupt||(!isTauri()&&!preview)} onClick={()=>void action(async()=>{const selected=preview?'C:\\Projects\\skyra-demo':await invoke<string|null>('choose_project_folder');if(selected)choose(selected);})}>Browse…</button></div></label>
        <label>Project name<input aria-label="Project name" maxLength={256} value={name} disabled={busy||!!intent||corrupt} onChange={e=>setName(e.target.value)}/></label>
        {error&&<p role="alert">{error}</p>}
      </div>
      <footer className="folder-open-footer"><button type="button" disabled={busy} onClick={close}>Cancel</button><button type="submit" className="primary" disabled={busy||corrupt||(!intent&&(!directory.trim()||!name.trim()))}>{busy?'Opening…':intent?'Continue opening':'Open project'}</button></footer>
    </form>
  </Modal>;
}

export function WorkspaceLocation({ project }: { project: string }) {
  const [value, setValue] = useState<{
    directory: string;
    available: boolean;
  } | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    setValue(null);
    setError("");
    if (project)
      void client
        .get(project)
        .then((v) => {
          if (live) setValue(v);
        })
        .catch(() => {
          if (live) setError("Folder status unavailable");
        });
    return () => {
      live = false;
    };
  }, [project]);
  if (error) return <div className="folder-status">{error}</div>;
  return value ? (
    <div className="folder-status" title={value.directory}>
      <span>
        {value.available ? "Local folder" : "Folder missing or replaced"}
      </span>
      <code>{value.directory}</code>
      <small>Folder registration grants no execution access.</small>
    </div>
  ) : null;
}

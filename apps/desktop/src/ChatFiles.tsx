import {useEffect,useRef,useState} from 'react';
import {filePage,originalBytes,type ChatFile} from './chatFileService';
import {clearSelectedAttachments} from './attachments';
import {transport} from './transport';
import {reviewCleanup,applyCleanup,type CleanupReview} from './attachmentCleanup';

/** Inline, opt-in catalogue. Viewing/downloading files never creates model context. */
export default function ChatFiles({project,chat}:{project:string;chat:string}){
 const [open,setOpen]=useState(false),[rows,setRows]=useState<ChatFile[]>([]),[before,setBefore]=useState(0),[more,setMore]=useState(false),[query,setQuery]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[armed,setArmed]=useState<string|null>(null);
 const alive=useRef(true),gate=useRef(false),download=useRef<AbortController|null>(null);
 const [cleanup,setCleanup]=useState<CleanupReview|null>(null),[cleanupNotice,setCleanupNotice]=useState('');
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;download.current?.abort();};},[]);
 async function load(older=false){
  if(gate.current)return;gate.current=true;setBusy(true);setError('');
  try{const page=await filePage(transport,chat,older?before:0);if(!alive.current)return;setRows(value=>older?[...value,...page.items]:page.items);setBefore(page.next_before);setMore(page.has_more);}
  catch(e){if(alive.current)setError(e instanceof Error?e.message:'Saved files unavailable.');}
  finally{gate.current=false;if(alive.current)setBusy(false);}
 }
 async function remove(file:ChatFile){
  if(gate.current||file.referenced)return;
  gate.current=true;setBusy(true);setError('');
  try{
   await transport.post(`/v1/conversations/${chat}/attachments/${file.attachment_id}/remove`,{});
   await clearSelectedAttachments(project,chat,[file.attachment_id]);
   if(alive.current){setRows(value=>value.filter(row=>row.attachment_id!==file.attachment_id));setArmed(null);}
  }catch(e){if(alive.current)setError(e instanceof Error?e.message:'Unable to remove this file.');}
  finally{gate.current=false;if(alive.current)setBusy(false);}
 }
 async function save(file:ChatFile){
  if(gate.current)return;gate.current=true;setBusy(true);setError('');const controller=new AbortController();download.current=controller;
  try{
   const bytes=await originalBytes(transport,chat,file,controller.signal);if(!alive.current||controller.signal.aborted)return;
   const url=URL.createObjectURL(new Blob([bytes.buffer],{type:'application/octet-stream'}));
   const anchor=document.createElement('a');anchor.href=url;anchor.download=file.original_name;anchor.click();
   setTimeout(()=>URL.revokeObjectURL(url),1000);
  }catch(e){if(alive.current)setError(e instanceof Error?e.message:'Download unavailable.');}
  finally{download.current=null;gate.current=false;if(alive.current)setBusy(false);}
 }
 async function reviewOld(after=''){
  if(gate.current)return;gate.current=true;setBusy(true);setError('');setCleanup(null);setCleanupNotice('');
  try{const review=await reviewCleanup(transport,chat,after);if(alive.current)setCleanup(review);}
  catch(e){if(alive.current)setError(e instanceof Error?e.message:'Old uploads unavailable.');}
  finally{gate.current=false;if(alive.current)setBusy(false);}
 }
 async function cleanOld(){
  if(gate.current||!cleanup)return;gate.current=true;setBusy(true);setError('');const review=cleanup;
  try{
   const result=await applyCleanup(transport,chat,review);
   await clearSelectedAttachments(project,chat,review.items.map(row=>row.attachment_id));
   if(alive.current){setCleanup(null);setRows(value=>value.filter(row=>!review.items.some(item=>item.attachment_id===row.attachment_id)));setCleanupNotice(`${result.removed.length} old ${result.removed.length===1?'upload':'uploads'} cleaned.${result.pending.length?' '+result.pending.length+' local files could not be deleted. Review old uploads again to retry.':''}`);}
  }catch(e){if(alive.current){setCleanup(null);setError(e instanceof Error?e.message:'Cleanup could not be confirmed. Review old uploads again.');}}
  finally{gate.current=false;if(alive.current)setBusy(false);}
 }
 return <section className="chat-files"><button type="button" aria-expanded={open} onClick={()=>{const next=!open;setOpen(next);if(next)void load();else download.current?.abort();}}>Chat files</button>{open&&<div className="chat-files-panel" aria-label="Saved chat files">
  <label>Find in loaded files<input value={query} maxLength={120} onChange={event=>setQuery(event.target.value)} /></label>
  <p>Original files saved in this chat. Downloading does not send them to a model. Files referenced by saved history are retained.</p>
  <ul>{rows.filter(row=>row.original_name.toLocaleLowerCase().includes(query.toLocaleLowerCase())).map(row=><li key={row.attachment_id}><span>{row.original_name}</span><small>{Math.ceil(row.size_bytes/1024)} KB · {row.state}{row.referenced?' · In history':''}</small><button disabled={busy||row.state!=='ready'} onClick={()=>void save(row)}>Download original</button>{!row.referenced&&<><button disabled={busy} onClick={()=>armed===row.attachment_id?void remove(row):setArmed(row.attachment_id)}>{armed===row.attachment_id?'Confirm removal':'Remove unused file'}</button>{armed===row.attachment_id&&<button disabled={busy} onClick={()=>setArmed(null)}>Keep file</button>}</>}</li>)}</ul>
  {!rows.length&&!busy&&<p>No saved files in this chat.</p>}{busy&&<p role="status">Loading saved files…</p>}{error&&<p role="alert">{error}</p>}
  {more&&<button disabled={busy} onClick={()=>void load(true)}>Load earlier files</button>}
  <button disabled={busy} onClick={()=>void reviewOld()}>Review old uploads</button>
  {cleanup&&<section aria-label="Old upload cleanup review"><p>Only partial, failed or previously removed uploads older than seven days are eligible. Ready files and saved history are retained. Review these names before confirming.</p><ul>{cleanup.items.map(item=><li key={item.attachment_id}><span>{item.original_name}</span><small>{Math.ceil(item.stored_bytes/1024)} KB · {item.state}</small></li>)}</ul>{!cleanup.items.length&&<p>No eligible uploads in this page.</p>}{cleanup.items.length>0&&<button disabled={busy} onClick={()=>void cleanOld()}>Confirm cleanup of {cleanup.items.length} {cleanup.items.length===1?'upload':'uploads'}</button>}{cleanup.has_more&&<button disabled={busy} onClick={()=>void reviewOld(cleanup.next_after)}>Review next page</button>}<button disabled={busy} onClick={()=>setCleanup(null)}>Keep uploads</button></section>}
  {cleanupNotice&&<p role="status">{cleanupNotice}</p>}
 </div>}</section>;
}

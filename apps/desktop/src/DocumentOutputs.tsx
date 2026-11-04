import {useEffect,useState,useRef,useLayoutEffect} from 'react';
import {invoke,isTauri} from '@tauri-apps/api/core';
import {transport} from './transport';
import {documentStatus,documentFiles,documentBytes,stopDocument,type DocumentStatus,type DocumentFile} from './documentService';
import {documentFailure} from './documentFailure';

/** Owned by chat/job key. Unmount cancels observation/download, not the worker. */
export default function DocumentOutputs({chat,job,layout}:{chat:string;job:string;layout:()=>void}){
 const [status,setStatus]=useState<DocumentStatus|null>(null),[files,setFiles]=useState<DocumentFile[]>([]),[error,setError]=useState(''),[busy,setBusy]=useState(false),[notice,setNotice]=useState(''),[refresh,setRefresh]=useState(0);
 const [image,setImage]=useState<{url:string;name:string}|null>(null);
 useEffect(()=>()=>{if(image)URL.revokeObjectURL(image.url);},[image]);
 useLayoutEffect(()=>layout(),[layout,status,files,error,notice,image]);
 useEffect(()=>{
  let alive=true,timer:ReturnType<typeof setTimeout>|undefined;
  async function update(){
   try{
    const row=await documentStatus(transport,chat,job);if(!alive)return;setStatus(row);setError('');
    if(row.state==='completed'){const outputs=await documentFiles(transport,chat,job);if(alive)setFiles(outputs);}
    else if(row.state==='queued'||row.state==='running')timer=setTimeout(()=>void update(),2000);
   }catch{if(alive){setFiles([]);setImage(null);setError('Document status is unavailable. Check your connection and refresh.');}}
  }
  void update();return()=>{alive=false;if(timer)clearTimeout(timer);};
 },[chat,job,refresh]);
 const controller=useRef(new AbortController()),gate=useRef(false);
 useEffect(()=>{const current=new AbortController();controller.current=current;return()=>current.abort();},[]);
 async function stop(){if(gate.current)return;gate.current=true;setBusy(true);const current=controller.current;try{const row=await stopDocument(transport,chat,job);if(current.signal.aborted)return;setStatus(row);setRefresh(n=>n+1);}catch{if(!current.signal.aborted)setError('Unable to confirm Stop. Refresh the document status.');}finally{gate.current=false;if(!current.signal.aborted)setBusy(false);}}
 async function save(file:DocumentFile,preview=false){
  if(gate.current)return;gate.current=true;setBusy(true);setNotice('');setError('');const current=controller.current;
  try{
   const bytes=await documentBytes(transport,chat,job,file,current.signal);if(current.signal.aborted)return;
   if(preview){
    const {rasterType}=await import('./imagePreview');
    if(current.signal.aborted)return;
    if(rasterType(bytes)!=='image/png')throw new Error('Unsupported document preview');
    setImage({url:URL.createObjectURL(new Blob([bytes.buffer],{type:'image/png'})),name:file.name});
   }else if(isTauri()){
    const saved=await invoke<boolean>('save_document_output',{name:file.name,bytes:Array.from(bytes)});
    if(!current.signal.aborted)setNotice(saved?'Document saved.':'Save cancelled.');
   }else{
    const url=URL.createObjectURL(new Blob([bytes.buffer],{type:'application/octet-stream'}));
    const anchor=document.createElement('a');anchor.href=url;anchor.download=file.name;anchor.click();setTimeout(()=>URL.revokeObjectURL(url),1000);setNotice('Download requested.');
   }
  }catch{if(!current.signal.aborted)setError('Document download failed or access changed. No output was confirmed saved.');}
  finally{gate.current=false;if(!current.signal.aborted)setBusy(false);}
 }
 return <section className="inspection-activity" aria-label="Document output"><strong>Document · {status?.state||'checking status'}</strong>
  {status&&(status.state==='queued'||status.state==='running')&&<button disabled={busy} onClick={()=>void stop()}>Stop document</button>}
  {status?.state==='cancelled'&&<p>Cancelled. Late worker output will be withheld.</p>}
  {status?.state==='failed'&&<p>{documentFailure(status.failure)} Your project files were not overwritten.</p>}
  {status?.state==='interrupted'&&<p>The host stopped before completion was confirmed. This job was not automatically restarted.</p>}
  {files.length>0&&<><p>Output is ready. Visual layout has not been verified.</p><ul>{files.map(file=><li key={file.name}><span>{file.name} · {Math.ceil(file.size_bytes/1024)} KB</span> <button disabled={busy} onClick={()=>void save(file)}>Save {file.name}</button>{file.name.startsWith('preview-')&&file.size_bytes<=1048576&&<button disabled={busy} onClick={()=>void save(file,true)}>View {file.name}</button>}</li>)}</ul></>}
  {image&&<section className="document-output-preview" aria-label="Document preview"><p>Rendered preview · {image.name}. Review the layout before sharing.</p><button onClick={()=>setImage(null)}>Close preview</button><img src={image.url} alt={`Rendered document page ${image.name}`} onLoad={layout}/></section>}
  {error&&<p role="alert">{error} <button disabled={busy} onClick={()=>setRefresh(n=>n+1)}>Refresh document</button></p>}
  {notice&&<p role="status">{notice}</p>}
 </section>;
}

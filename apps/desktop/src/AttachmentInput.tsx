import {forwardRef,useEffect,useImperativeHandle,useRef,useState} from 'react';
import {attachmentKey,capture,discardPayload,saveAttachments,selectedAttachments,upload,previewText,previewImage,type LocalAttachment} from './attachments';
import {transport} from './transport';
import {createPortal} from 'react-dom';
export type AttachmentHandle={paste:(text:string)=>Promise<void>;files:(files:File[])=>Promise<void>};
export default forwardRef<AttachmentHandle,{project:string;chat:string;disabled:boolean;previewHost:HTMLElement|null;changed:(ids:string[],blocked:boolean)=>void}>(function AttachmentInput({project,chat,disabled,previewHost,changed},ref){
 const [items,setItems]=useState<LocalAttachment[]>([]),[error,setError]=useState(''),[uploading,setUploading]=useState(false);
 const [preview,setPreview]=useState<{id:string;text:string;truncated:boolean;url?:string;imageIssue?:string}|null>(null);
 const input=useRef<HTMLInputElement>(null),alive=useRef(true),gate=useRef(false),batchGate=useRef(false),previewTicket=useRef(0);
 useEffect(()=>()=>{if(preview?.url)URL.revokeObjectURL(preview.url);},[preview?.url]);
 function reload(){try{if(alive.current)setItems(selectedAttachments(project,chat));}catch(e){if(alive.current)setError(e instanceof Error?e.message:'Attachment recovery failed.');}}
 useEffect(()=>{alive.current=true;reload();const sync=()=>reload();window.addEventListener('storage',sync);window.addEventListener('skyra-attachments-changed',sync);return()=>{alive.current=false;window.removeEventListener('storage',sync);window.removeEventListener('skyra-attachments-changed',sync);};},[project,chat]);
 useEffect(()=>{changed(items.filter(item=>item.ready&&item.remote).map(item=>item.remote!),uploading||!!error||items.some(item=>!item.ready));},[items,uploading,error]);
 useEffect(()=>{if(preview&&!items.some(item=>item.id===preview.id)){previewTicket.current++;setPreview(null);}},[items,preview?.id]);
 function persist(items:LocalAttachment[],before:string|null){saveAttachments(project,chat,items,before);reload();}
 function progress(item:LocalAttachment){
  const key=attachmentKey(project,chat),raw=localStorage.getItem(key),values=selectedAttachments(project,chat);
  if(!values.some(value=>value.id===item.id))return;
  persist(values.map(value=>value.id===item.id?item:value),raw);
 }
 async function retry(item:LocalAttachment){
  if(gate.current||batchGate.current)return;gate.current=true;if(alive.current){setUploading(true);setError('');}
  try{await upload(transport,chat,item,progress);}catch(e){if(alive.current)setError(e instanceof Error?e.message:'Upload unavailable. Saved content was preserved.');}
  finally{gate.current=false;if(alive.current)setUploading(false);}
 }
 async function add(name:string,bytes:Uint8Array,withinBatch=false){
  if(disabled||gate.current||(batchGate.current&&!withinBatch))throw new Error('Wait for the current operation before adding another file.');
  gate.current=true;if(alive.current){setUploading(true);if(!withinBatch)setError('');}
  try{
   const key=attachmentKey(project,chat),raw=localStorage.getItem(key),values=selectedAttachments(project,chat);
   if(values.length>=5)throw new Error('Attach at most five files per message.');
   const item=await capture(name,bytes);
   try{persist([...values,item],raw);}catch(e){await discardPayload(item.id);throw e;}
   // The durable local copy exists before upload. A network failure must not erase it.
   try{await upload(transport,chat,item,progress);}catch(e){if(alive.current)setError(e instanceof Error?e.message:'Upload unavailable. Saved content was preserved.');return false;}
   return true;
  }finally{gate.current=false;if(alive.current&&!batchGate.current)setUploading(false);}
 }
 async function addFiles(files:File[]){
  if(!files.length)return;
  if(disabled||gate.current||batchGate.current)throw new Error('Wait for the current operation before adding another file.');
  batchGate.current=true;if(alive.current){setUploading(true);setError('');}
  try{
   const existing=selectedAttachments(project,chat);
   if(files.length+existing.length>5)throw new Error('Attach at most five files per message.');
   for(const file of files)if(file.size<1||file.size>1048576)throw new Error('Attachments must be between 1 byte and 1 MiB.');
   for(let index=0;index<files.length;index++){if(!alive.current)return;const file=files[index];if(!await add(file.name,new Uint8Array(await file.arrayBuffer()),true)){if(index+1<files.length)throw new Error('Upload paused. Remaining files were not added; retry the saved file, then add the remaining files.');return;}}
  }finally{batchGate.current=false;if(alive.current)setUploading(false);}
 }
 async function showPreview(item:LocalAttachment){
  const ticket=++previewTicket.current;
  try{
   const value=await previewText(item.id,item.name);let url:string|undefined,imageIssue:string|undefined;
   if(/\.(png|jpe?g)$/i.test(item.name))try{url=await previewImage(item);}catch(e){imageIssue=e instanceof Error?e.message:'Image preview unavailable.';}
   if(!alive.current||ticket!==previewTicket.current){if(url)URL.revokeObjectURL(url);return;}
   setPreview({id:item.id,...value,url,imageIssue});
  }catch{if(alive.current)setError('Attachment preview is unavailable.');}
 }
 useImperativeHandle(ref,()=>({paste:async text=>{await add('pasted-text-'+Date.now()+'.txt',new TextEncoder().encode(text));},files:addFiles}));
 return <div className="attachment-input">
  <input ref={input} className="sr-only" type="file" multiple aria-label="Attach text, code or document file" accept=".png,.jpg,.jpeg,.pdf,.docx,.xlsx,.pptx,.txt,.md,.csv,.json,.yaml,.yml,.xml,.toml,.ts,.tsx,.js,.jsx,.mjs,.cjs,.py,.cs,.csproj,.sln,.java,.go,.rs,.html,.css,.sql,.sh,.ps1,.c,.h,.cpp,.hpp,.kt,.swift,.vue,.svelte,.ini,.cfg" disabled={disabled||uploading} onChange={event=>{const files=Array.from(event.target.files||[]);event.target.value='';void addFiles(files).catch(e=>{if(alive.current)setError(e instanceof Error?e.message:'Unable to attach file.');});}}/>
  <button type="button" className="attach-file" aria-label="Attach text, code or document" title="Attach text, code or document (up to 1 MiB)" disabled={disabled||uploading} onClick={()=>input.current?.click()}>+</button>
  {previewHost&&createPortal(<>{items.length>0&&<ul aria-label="Message attachments">{items.map(item=><li key={item.id}><button className="attachment-name" title="Preview attachment" onClick={()=>void showPreview(item)}>{item.name}</button><small>{Math.ceil(item.size/1024)} KB · {item.ready?'Ready':uploading?'Uploading…':'Saved locally'}</small>{!item.ready&&<button disabled={uploading||disabled} onClick={()=>void retry(item)}>Retry upload</button>}<button aria-label={'Remove '+item.name} disabled={uploading||disabled} onClick={()=>void (async()=>{if(gate.current||batchGate.current)return;try{gate.current=true;setUploading(true);if(item.remote)await transport.post('/v1/conversations/'+chat+'/attachments/'+item.remote+'/remove',{});const raw=localStorage.getItem(attachmentKey(project,chat));persist(selectedAttachments(project,chat).filter(value=>value.id!==item.id),raw);await discardPayload(item.id);setError('');}catch(e){setError(e instanceof Error?e.message:'Unable to remove attachment.');}finally{gate.current=false;setUploading(false);}})()}>×</button></li>)}</ul>}
  {preview&&items.some(item=>item.id===preview.id)&&<div className="attachment-text-preview"><button onClick={()=>{previewTicket.current++;setPreview(null);}}>Close preview</button><small>{preview.truncated?'Preview of the first 4,000 characters; the complete file is saved.':'Attachment preview'}</small><pre>{preview.text}</pre>{preview.url&&<img className="attachment-image-preview" src={preview.url} alt="Local attachment preview" onError={()=>setPreview(value=>value?.id===preview.id?{...value,imageIssue:'The image could not be decoded.'}:value)}/>} {preview.imageIssue&&<p>{preview.imageIssue}</p>}</div>}
  {error&&<p role="alert">{error} Your saved attachment content is retained.</p>}
  {error&&!items.length&&<button onClick={()=>{const key=attachmentKey(project,chat),raw=localStorage.getItem(key);try{selectedAttachments(project,chat);}catch{if(localStorage.getItem(key)===raw)localStorage.removeItem(key);}setError('');reload();}}>Reset invalid attachment selection</button>}
 </>,previewHost)}
 </div>;
});

import {identifier} from '../../../packages/client/src/index';
import type {TaskTransport} from '../../../packages/client/src/tasks';

export type LocalAttachment={id:string;name:string;size:number;sha256:string;remote?:string;ready:boolean};
export const attachmentKey=(project:string,chat:string)=>`skyra-code.attachments.v1:${identifier(project)}:${identifier(chat)}`;
const hex=/^[a-f0-9]{32}$/;
export function selectedAttachments(project:string,chat:string):LocalAttachment[]{
 const raw=localStorage.getItem(attachmentKey(project,chat));if(!raw)return [];
 if(raw.length>12000)throw new Error('Saved attachments are invalid; existing data was preserved.');
 const values:unknown=JSON.parse(raw);
 if(!Array.isArray(values)||values.length>5||values.some(v=>!v||!hex.test(v.id)||typeof v.name!=='string'||!v.name.length||v.name.length>160||!Number.isSafeInteger(v.size)||v.size<1||v.size>1048576||!/^[a-f0-9]{64}$/.test(v.sha256)||typeof v.ready!=='boolean'||v.ready&&!v.remote||v.remote!==undefined&&!hex.test(v.remote))||new Set(values.map(v=>v.id)).size!==values.length)throw new Error('Saved attachments are invalid; existing data was preserved.');
 return values;
}
export function saveAttachments(project:string,chat:string,items:LocalAttachment[],expected:string|null){
 const key=attachmentKey(project,chat);
 if(localStorage.getItem(key)!==expected)throw new Error('Attachments changed in another window. Reload before continuing.');
 if(items.length)localStorage.setItem(key,JSON.stringify(items));else localStorage.removeItem(key);
}
async function database(){
 return new Promise<IDBDatabase>((resolve,reject)=>{
  const request=indexedDB.open('skyra-code-attachments',1);
  request.onupgradeneeded=()=>request.result.createObjectStore('payloads');
  request.onsuccess=()=>resolve(request.result);request.onerror=()=>reject(new Error('Attachment storage unavailable.'));
 });
}
async function payload(id:string,value?:Uint8Array,remove=false):Promise<Uint8Array|undefined>{
 const db=await database();
 try{return await new Promise((resolve,reject)=>{
  const tx=db.transaction('payloads',value||remove?'readwrite':'readonly'),store=tx.objectStore('payloads');
  const request=value?store.put(value,id):remove?store.delete(id):store.get(id);
  let result:Uint8Array|undefined;request.onsuccess=()=>{result=value||remove?undefined:request.result;};
  tx.oncomplete=()=>resolve(result);tx.onerror=()=>reject(new Error('Attachment could not be saved.'));tx.onabort=()=>reject(new Error('Attachment storage transaction failed.'));
 });}finally{db.close();}
}
export async function capture(name:string,bytes:Uint8Array):Promise<LocalAttachment>{
 if(!bytes.length||bytes.length>1048576)throw new Error('Attachments must be between 1 byte and 1 MiB.');
 if(!/^[^\\/:<>"|?*\x00-\x1f]{1,160}$/.test(name))throw new Error('Invalid attachment filename.');
 const sha256=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new Uint8Array(bytes).buffer)),b=>b.toString(16).padStart(2,'0')).join('');
 const id=crypto.randomUUID().replaceAll('-','');await payload(id,bytes);
 return {id,name,size:bytes.length,sha256,ready:false};
}
function remote(value:any,item:LocalAttachment){
 const a=value?.attachment;
 if(!a||!hex.test(a.attachment_id)||a.original_name!==item.name||a.size_bytes!==item.size||a.sha256!==item.sha256||!Number.isSafeInteger(a.received_bytes)||a.received_bytes<0||a.received_bytes>item.size||!['uploading','ready','failed','removed'].includes(a.state))throw new Error('Attachment response does not match the original file.');
 if(item.remote&&item.remote!==a.attachment_id)throw new Error('Attachment identity changed.');
 return a;
}
export async function upload(transport:TaskTransport,chat:string,item:LocalAttachment,progress:(item:LocalAttachment)=>void){
 const bytes=await payload(item.id);
 if(!(bytes instanceof Uint8Array)||bytes.length!==item.size)throw new Error('Saved attachment content is unavailable; attach the original file again.');
 const target=`/v1/conversations/${identifier(chat)}/attachments`;
 let state=remote(await transport.post(target,{name:item.name,size:item.size,sha256:item.sha256,request_id:item.id}),item);
 const next={...item,remote:state.attachment_id};progress(next);
 while(state.state==='uploading'){
  const offset=state.received_bytes,slice=bytes.subarray(offset,offset+32768);
  let binary='';for(const byte of slice)binary+=String.fromCharCode(byte);
  state=remote(await transport.post(`${target}/${identifier(next.remote)}/chunks`,{offset,data:btoa(binary)}),next);
  if(state.received_bytes<=offset)throw new Error('Attachment upload made no progress. Retry to reconcile.');
 }
 if(state.state!=='ready')throw new Error('The attachment could not be verified as a supported file. Remove it and attach a supported file.');
 const ready={...next,ready:true};progress(ready);return ready;
}
export async function clearSelectedAttachments(project:string,chat:string,ids:string[]){
 const before=localStorage.getItem(attachmentKey(project,chat));
 const all=selectedAttachments(project,chat),removed=all.filter(item=>!!item.remote&&ids.includes(item.remote));
 saveAttachments(project,chat,all.filter(item=>!removed.includes(item)),before);
 for(const item of removed)await payload(item.id,undefined,true);
 window.dispatchEvent(new CustomEvent('skyra-attachments-changed'));
}
export async function discardPayload(id:string){await payload(id,undefined,true);}
export async function previewText(id:string,name?:string){
 if(name&&/\.(png|jpg|jpeg)$/i.test(name))return {text:'Image saved for local English OCR. OCR extracts text only; it does not interpret the visual content.',truncated:false};
 if(name&&/\.(pdf|docx|xlsx|pptx)$/i.test(name))return {text:"Document saved for local text extraction. Ask the agent to read it; this preview does not render document layout.",truncated:false};
 const bytes=await payload(id);if(!(bytes instanceof Uint8Array))throw new Error('Saved attachment content is unavailable.');
 const encoding=bytes[0]===255&&bytes[1]===254?'utf-16le':bytes[0]===254&&bytes[1]===255?'utf-16be':'utf-8';
 const text=new TextDecoder(encoding,{fatal:true}).decode(bytes);
 return {text:text.slice(0,4000),truncated:text.length>4000};
}

export async function previewImage(item:LocalAttachment):Promise<string>{
 const bytes=await payload(item.id);
 if(!(bytes instanceof Uint8Array)||bytes.length!==item.size)throw new Error('Saved image content is unavailable.');
 const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new Uint8Array(bytes).buffer)),b=>b.toString(16).padStart(2,'0')).join('');
 if(digest!==item.sha256)throw new Error('Saved image content changed.');
 const {rasterType}=await import('./imagePreview');const mime=rasterType(bytes);
 if(mime==='image/png'&&!/\.png$/i.test(item.name)||mime==='image/jpeg'&&!/\.jpe?g$/i.test(item.name))throw new Error('Image signature does not match its filename.');
 return URL.createObjectURL(new Blob([new Uint8Array(bytes).buffer],{type:mime}));
}

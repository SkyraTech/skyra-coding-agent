import type {TaskTransport} from '../../../packages/client/src/tasks.ts';
import {identifier} from '../../../packages/client/src/index.ts';
import {verifiedDownload} from '../../../packages/client/src/download.ts';

export type ChatFile={attachment_id:string;original_name:string;size_bytes:number;sha256:string;received_bytes:number;state:'uploading'|'ready'|'failed';referenced:boolean};
const hex=/^[a-f0-9]{32}$/,hash=/^[a-f0-9]{64}$/;
export async function filePage(transport:TaskTransport,chat:string,before=0){
 if(!Number.isSafeInteger(before)||before<0)throw new Error('Invalid file cursor.');
 const value=await transport.get(`/v1/conversations/${identifier(chat)}/attachments?before=${before}&limit=20`) as {items:ChatFile[];has_more:boolean;next_before:number};
 if(!value||!Array.isArray(value.items)||value.items.length>20||typeof value.has_more!=='boolean'||!Number.isSafeInteger(value.next_before)||value.next_before<0||value.has_more&&(value.next_before===0||before>0&&value.next_before>=before)||!value.has_more&&value.next_before!==0)throw new Error('Invalid saved-file page.');
 for(const row of value.items)if(!row||!hex.test(row.attachment_id)||typeof row.original_name!=='string'||!/^[^\\/:<>"|?*\x00-\x1f]{1,160}$/.test(row.original_name)||row.original_name.startsWith('.')||/[ .]$/.test(row.original_name)||!hash.test(row.sha256)||!Number.isSafeInteger(row.size_bytes)||row.size_bytes<1||row.size_bytes>1048576||!Number.isSafeInteger(row.received_bytes)||row.received_bytes<0||row.received_bytes>row.size_bytes||!['uploading','ready','failed'].includes(row.state)||typeof row.referenced!=='boolean')throw new Error('Invalid saved-file metadata.');
 if(new Set(value.items.map(row=>row.attachment_id)).size!==value.items.length)throw new Error('Duplicate saved-file identity.');
 return value;
}

export async function originalBytes(transport:TaskTransport,chat:string,file:ChatFile,signal?:AbortSignal){
 if(!hex.test(file.attachment_id)||!hash.test(file.sha256)||file.state!=='ready'||!Number.isSafeInteger(file.size_bytes)||file.size_bytes<1||file.size_bytes>1048576)throw new Error('File is not ready for download.');
 return verifiedDownload(file,async offset=>{
  const row=await transport.get(`/v1/conversations/${identifier(chat)}/attachments/${file.attachment_id}/content?offset=${offset}&limit=32768`) as Record<string,unknown>;
  if(!row||row.attachment_id!==file.attachment_id)throw new Error('Download response identity changed.');
  return row;
 },signal);
}

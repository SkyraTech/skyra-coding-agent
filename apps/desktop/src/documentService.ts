import type {TaskTransport} from '../../../packages/client/src/tasks.ts';
import {identifier} from '../../../packages/client/src/index.ts';
import {verifiedDownload} from '../../../packages/client/src/download.ts';
export type DocumentStatus={job_id:string;operation:string;state:string;execution:string;has_artifacts:boolean;failure?:string|null};
export type DocumentFile={name:string;size_bytes:number;sha256:string;media_type:string;content_class:string};
const hash=/^[a-f0-9]{64}$/,id=/^[a-f0-9]{32}$/;
const names=/^(?:original\.docx|output\.(?:docx|pdf)|content\.(?:md|json)|document\.json|preview-00[1-9]\.png|preview-010\.png)$/;
export function documentPath(chat:string,job:string){if(!id.test(job))throw new Error('Invalid document job.');return `/v1/conversations/${identifier(chat)}/documents/${job}`;}
export function checkedStatus(value:unknown,job:string):DocumentStatus{
 const row=value as DocumentStatus;
 if(row&&row.failure!==undefined&&row.failure!==null&&(typeof row.failure!=='string'||row.failure.length>64))throw new Error('Invalid document failure code.');
 if(!row||row.job_id!==job||!['inspect','read','create','edit','convert','render'].includes(row.operation)||!['queued','running','completed','failed','cancelled','interrupted'].includes(row.state)||!['queued','running','finished','unobserved'].includes(row.execution)||typeof row.has_artifacts!=='boolean'||row.has_artifacts!==(row.state==='completed')||row.state==='completed'&&row.execution!=='finished')throw new Error('Invalid document status.');
 if(row.state==='queued'&&row.execution!=='queued'||row.state==='running'&&row.execution!=='running'||row.state==='failed'&&row.execution!=='finished'||row.state==='interrupted'&&row.execution!=='unobserved')throw new Error('Contradictory document execution state.');
 return row;
}
export async function documentStatus(transport:TaskTransport,chat:string,job:string){return checkedStatus(await transport.get(documentPath(chat,job)),job);}
export async function stopDocument(transport:TaskTransport,chat:string,job:string){return checkedStatus(await transport.post(documentPath(chat,job)+'/stop',{}),job);}
export async function documentFiles(transport:TaskTransport,chat:string,job:string){
 const value=await transport.get(documentPath(chat,job)+'/artifacts') as {job_id:string;files:DocumentFile[];render_verified:boolean};
 if(!value||value.job_id!==job||value.render_verified!==false||!Array.isArray(value.files)||value.files.length>14||new Set(value.files.map(file=>file?.name)).size!==value.files.length)throw new Error('Invalid document output list.');
 for(const file of value.files)if(!file||typeof file.name!=='string'||!names.test(file.name)||!Number.isSafeInteger(file.size_bytes)||file.size_bytes<1||file.size_bytes>24000000||!hash.test(file.sha256)||typeof file.media_type!=='string'||file.media_type.length>128||!['original','reference','original-content-output'].includes(file.content_class))throw new Error('Invalid document output metadata.');
 return value.files;
}
export async function documentBytes(transport:TaskTransport,chat:string,job:string,file:DocumentFile,signal?:AbortSignal){
 if(!names.test(file.name)||!hash.test(file.sha256)||!Number.isSafeInteger(file.size_bytes)||file.size_bytes<1||file.size_bytes>24000000)throw new Error('Invalid document output.');
 const path=documentPath(chat,job);
 return verifiedDownload(file,async offset=>{
  const row=await transport.get(`${path}/content?name=${file.name}&offset=${offset}&limit=32768`,signal) as Record<string,unknown>;
  if(!row||row.job_id!==job||row.name!==file.name)throw new Error('Document download identity changed.');
  return row;
 },signal);
}

import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {documentBytes,documentFiles,documentStatus,stopDocument} from '../apps/desktop/src/documentService.ts';
const job='a'.repeat(32),data=Buffer.from('synthetic document bytes '.repeat(2500));
const file={name:'output.docx',size_bytes:data.length,sha256:createHash('sha256').update(data).digest('hex'),media_type:'application/octet-stream',content_class:'original-content-output'};
const status={job_id:job,operation:'create',state:'completed',execution:'finished',has_artifacts:true};
function transport(mutate=value=>value){return {get:async path=>{
 if(path.endsWith('/artifacts'))return mutate({job_id:job,files:[file],render_verified:false});
 if(!path.includes('/content?'))return mutate(status);
 const offset=Number(new URL(path,'http://local').searchParams.get('offset')),chunk=data.subarray(offset,offset+32768);
 return mutate({job_id:job,name:file.name,size_bytes:data.length,sha256:file.sha256,offset,next_offset:offset+chunk.length,data:chunk.toString('base64'),complete:offset+chunk.length===data.length});
},post:async path=>{assert.match(path,/\/stop$/);return {...status,state:'cancelled',has_artifacts:false,execution:'running'};}};}
test('document downloads verify identity, bytes and progress without writes',async()=>{
 assert.deepEqual(Buffer.from(await documentBytes(transport(),'chat',job,file)),data);
 assert.deepEqual(await documentFiles(transport(),'chat',job),[file]);
 assert.equal((await documentStatus(transport(),'chat',job)).state,'completed');
 assert.equal((await stopDocument(transport(),'chat',job)).state,'cancelled');
});
test('document downloads fail closed on tamper, foreign scope, zero progress and cancellation',async()=>{
 for(const mutate of [r=>({...r,job_id:'b'.repeat(32)}),r=>({...r,next_offset:r.offset}),r=>({...r,data:Buffer.alloc(Buffer.from(r.data,'base64').length).toString('base64')}),r=>({...r,name:'original.docx'})])await assert.rejects(()=>documentBytes(transport(mutate),'chat',job,file));
 const controller=new AbortController();controller.abort();await assert.rejects(()=>documentBytes(transport(),'chat',job,file,controller.signal),/cancelled/);
});
test('output catalogue and status reject unsafe names, duplicate files and false completion',async()=>{
 for(const mutate of [r=>({...r,files:[{...file,name:'../output.docx'}]}),r=>({...r,files:[file,file]}),r=>({...r,render_verified:true})])await assert.rejects(()=>documentFiles(transport(mutate),'chat',job));
 await assert.rejects(()=>documentStatus(transport(r=>({...r,has_artifacts:false})),'chat',job));
 await assert.rejects(()=>documentStatus(transport(r=>({...r,state:'running',execution:'finished',has_artifacts:false})),'chat',job));
});

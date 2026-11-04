import {test} from 'node:test';
import assert from 'node:assert/strict';
import {reviewCleanup,applyCleanup} from '../apps/desktop/src/attachmentCleanup.ts';
const row={attachment_id:'a'.repeat(32),original_name:'notes.txt',state:'uploading',stored_bytes:2};
const review={before:123,sha256:'b'.repeat(64),has_more:false,next_after:'',items:[row]};
test('cleanup review and confirmation send only exact owned metadata and no paths',async()=>{
 const calls=[];const transport={post:async(path,body)=>{calls.push([path,body]);return path.endsWith('cleanup-preview')?review:{removed:[row.attachment_id],pending:[]};}};
 const value=await reviewCleanup(transport,'chat');await applyCleanup(transport,'chat',value);
 assert.deepEqual(calls,[['/v1/conversations/chat/attachments/cleanup-preview',{after:''}],['/v1/conversations/chat/attachments/cleanup',{before:123,ids:[row.attachment_id],sha256:review.sha256}]]);
});
test('ready files, unsafe names, duplicates and foreign receipts fail closed',async()=>{
 for(const item of [{...row,state:'ready'},{...row,original_name:'../secret.txt'}])await assert.rejects(()=>reviewCleanup({post:async()=>({...review,items:[item]})},'chat'));
 await assert.rejects(()=>reviewCleanup({post:async()=>({...review,items:[row,row]})},'chat'));
 for(const result of [{removed:['c'.repeat(32)],pending:[]},{removed:[row.attachment_id],pending:[row.attachment_id]}])await assert.rejects(()=>applyCleanup({post:async()=>result},'chat',review));
});
test('cleanup does not retry an uncertain response or claim physical deletion',async()=>{
 let calls=0;await assert.rejects(()=>applyCleanup({post:async()=>{calls++;throw new Error('offline');}},'chat',review));assert.equal(calls,1);
 const result=await applyCleanup({post:async()=>({removed:[],pending:[row.attachment_id]})},'chat',review);assert.equal(result.pending.length,1);
});

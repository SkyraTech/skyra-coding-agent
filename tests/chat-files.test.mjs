import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {filePage,originalBytes} from '../apps/desktop/src/chatFileService.ts';

const source=Buffer.from('original \u4e16\u754c\r\n'.repeat(5000));
const row=()=>({attachment_id:'a'.repeat(32),original_name:'notes.txt',size_bytes:source.length,sha256:createHash('sha256').update(source).digest('hex'),received_bytes:source.length,state:'ready',referenced:true});
const transport=(mutate=value=>value)=>({get:async path=>{
 const offset=Number(new URL(path,'http://fixture').searchParams.get('offset')),slice=source.subarray(offset,offset+32768);
 return mutate({attachment_id:'a'.repeat(32),offset,next_offset:offset+slice.length,size_bytes:source.length,sha256:row().sha256,data:slice.toString('base64'),complete:offset+slice.length===source.length});
},post:async()=>{throw new Error('Export must never write or dispatch a model');}});
test('chunked export reproduces exact original bytes without a write',async()=>{
 assert.deepEqual(Buffer.from(await originalBytes(transport(),'chat',row())),source);
});
test('download rejects foreign identity, corrupt bytes and zero progress',async()=>{
 for(const mutate of [value=>({...value,attachment_id:'b'.repeat(32)}),value=>({...value,next_offset:value.offset}),value=>({...value,data:Buffer.alloc(Buffer.from(value.data,'base64').length).toString('base64')})])await assert.rejects(()=>originalBytes(transport(mutate),'chat',row()));
 const controller=new AbortController();controller.abort();await assert.rejects(()=>originalBytes(transport(),'chat',row(),controller.signal),/cancelled/);
});
test('catalogue accepts scoped metadata and rejects paths or contradictory pagination',async()=>{
 const page={items:[row()],has_more:false,next_before:0};assert.deepEqual(await filePage({get:async()=>page},'chat'),page);
 for(const value of [{...page,next_before:1},{...page,has_more:true},{...page,items:[{...row(),original_name:'../notes.txt'}]},{...page,items:[row(),row()]}])await assert.rejects(()=>filePage({get:async()=>value},'chat'));
});

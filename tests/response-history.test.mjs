import {test} from 'node:test';
import assert from 'node:assert/strict';
import {responseHistory} from '../apps/desktop/src/responseHistory.ts';
const scope={project:'project',session:'chat'};
const item={turn_id:'turn',message_id:7,state:'failed',failure:'provider_timeout'};
test('response history reads exact selected IDs and strips unrelated fields',async()=>{
 const calls=[];const rows=await responseHistory({post:async(path,body)=>{calls.push([path,body]);return {...scope,conversation:'chat',items:[{...item,context:'PRIVATE'}]};}},scope,[7]);
 assert.deepEqual(calls,[['/v1/conversations/chat/response-status',{message_ids:[7]}]]);assert.deepEqual(rows,[item]);
});
test('foreign, duplicate, unknown and unsafe response projections fail closed',async()=>{
 for(const value of [{project:'other',conversation:'chat',items:[item]},{project:'project',conversation:'other',items:[item]},...[[{...item,message_id:8}],[item,item],[{...item,failure:'PRIVATE'}],[{...item,state:'completed'}]].map(items=>({project:'project',conversation:'chat',items}))])await assert.rejects(()=>responseHistory({post:async()=>value},scope,[7]));
});
test('invalid selections and network failures never retry or dispatch a model',async()=>{
 let calls=0;const transport={post:async()=>{calls++;throw new Error('offline');}};
 for(const ids of [[],[7,7],[0],Array.from({length:61},(_,i)=>i+1)])await assert.rejects(()=>responseHistory(transport,scope,ids));
 assert.equal(calls,0);await assert.rejects(()=>responseHistory(transport,scope,[7]));assert.equal(calls,1);
});
test('unobserved generating work is reported without fabricating a terminal state',async()=>{
 const row={turn_id:'turn',message_id:7,state:'generating',scheduling:'unobserved'};
 const transport={post:async()=>({project:'project',conversation:'chat',items:[row]})};
 assert.deepEqual(await responseHistory(transport,scope,[7]),[row]);
 await assert.rejects(()=>responseHistory({post:async()=>({project:'project',conversation:'chat',items:[{...row,state:'completed'}]})},scope,[7]));
});

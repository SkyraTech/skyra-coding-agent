import {test} from 'node:test';
import assert from 'node:assert/strict';
import {execution,executionNotice,stoppedNotice} from '../apps/desktop/src/chatExecution.ts';
test('Stop preserves bounded document cancellation counts and states uncertainty honestly',async()=>{
 const value={...response,state:'interrupted',scheduling:'terminal',document_cancellation:{cancelled:1,unavailable:0}};
 const result=await execution({post:async()=>value},scope,'turn','stop');
 assert.match(stoppedNotice(result),/document jobs were cancelled/);
 assert.match(stoppedNotice({...result,document_cancellation:{cancelled:0,unavailable:1}}),/could not be confirmed/);
 for(const docs of [{cancelled:-1,unavailable:0},{cancelled:3,unavailable:2},{cancelled:0,unavailable:'SECRET'}])await assert.rejects(()=>execution({post:async()=>({...value,document_cancellation:docs})},scope,'turn','stop'));
});

const scope={project:'project',session:'chat'};
const response={turn_id:'turn',project:'project',conversation:'chat',state:'generating',scheduling:'running'};
test('chat operations use fixed scoped routes and never carry provider or filesystem overrides',async()=>{
 const calls=[],transport={get:async path=>(calls.push(['GET',path]),response),post:async(path,body)=>(calls.push(['POST',path,body]),response)};
 await execution(transport,scope,'turn','status');await execution(transport,scope,'turn','start');await execution(transport,scope,'turn','stop');
 assert.deepEqual(calls,[['GET','/v1/model-turns/turn/dispatch'],['POST','/v1/model-turns/turn/start',{}],['POST','/v1/model-turns/turn/stop',{}]]);
});
test('foreign, wrong-turn and contradictory terminal states cannot control the selected chat',async()=>{
 for(const change of [{project:'other'},{conversation:'other'},{turn_id:'other'},{state:'completed'},{scheduling:'terminal'},{state:'unknown'}])await assert.rejects(()=>execution({get:async()=>({...response,...change})},scope,'turn','status'));
});
test('network failure propagates once without dispatch retry',async()=>{
 let calls=0;await assert.rejects(()=>execution({post:async()=>{calls++;throw new Error('offline');}},scope,'turn','start'),/offline/);assert.equal(calls,1);
});
test('only safe terminal failure codes reach the UI and rate limits do not claim billing knowledge',async()=>{
 const failed={...response,state:'failed',scheduling:'terminal',failure:'provider_http_429'};
 assert.equal((await execution({get:async()=>failed},scope,'turn','status')).failure,'provider_http_429');
 for(const value of [{...failed,failure:'SECRET provider body'},{...response,failure:'provider_timeout'}])await assert.rejects(()=>execution({get:async()=>value},scope,'turn','status'));
 assert.match(executionNotice('failed','provider_http_429'),/rate or quota limit/);
 assert.match(executionNotice('interrupted'),/stopped/);
 assert.match(executionNotice('failed','provider_http_401'),/Settings/);
 assert.equal(executionNotice('completed'),'');
});

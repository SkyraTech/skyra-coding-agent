import test from 'node:test';
import assert from 'node:assert/strict';
import {SourceDeliveryClient,deliveryReview} from '../packages/client/src/delivery.ts';
const receipt={id:'delivery',run:'run',target:'source:project',state:'queued',sha256:'a'.repeat(64),evidence:[]};
test('delivery client uses stable scoped requests and supports missing admission',async()=>{
 const calls=[];
 const client=new SourceDeliveryClient({get:async()=>({task_id:'task',run_id:'run',targets:['source:project'],deliveries:[]}),post:async(path,body)=>{calls.push([path,body]);return path.endsWith('/confirm')?receipt:{delivery:null};}});
 assert.equal((await client.options('task')).run_id,'run');
 assert.deepEqual(await client.confirm('task','source:project','b'.repeat(64),'request'),receipt);
 assert.equal(await client.request('task','request'),null);
 assert.equal(await client.withdraw('task','request'),null);
 assert.equal(calls[0][0],'/v1/coding-tasks/task/source-delivery/confirm');
 assert.deepEqual(calls[0][1],{target:'source:project',expected_sha256:'b'.repeat(64),request_id:'request'});
 await assert.rejects(()=>client.options('../task'));
});
test('delivery review rejects mismatched task and malformed plan instead of displaying it',()=>{
 assert.throws(()=>deliveryReview({sha256:'a'.repeat(64),plan:{task_id:'other',delivery:{}}},'task'));
});

import test from 'node:test';
import assert from 'node:assert/strict';
import {EvidenceReadQueue} from '../apps/desktop/src/evidenceReadQueue.ts';
const tick=()=>new Promise(resolve=>setImmediate(resolve));
test('saved evidence reads bound concurrency and retain FIFO after failures',async()=>{
  const queue=new EvidenceReadQueue(2);const started=[],release=[];
  const jobs=Array.from({length:5},(_,i)=>queue.run(()=>new Promise((resolve,reject)=>{started.push(i);release[i]=()=>i===0?reject(new Error('failed')):resolve(i);}),new AbortController().signal));
  const settled=Promise.allSettled(jobs);await tick();assert.deepEqual(started,[0,1]);
  release[0]();await tick();assert.deepEqual(started,[0,1,2]);release[1]();await tick();assert.deepEqual(started,[0,1,2,3]);
  release[2]();await tick();release[3]();await tick();release[4]();
  const results=await settled;assert.equal(results[0].status,'rejected');assert.deepEqual(results.slice(1).map(r=>r.value),[1,2,3,4]);
});
test('queued cancellation never reads another project after unmount and active reads retain their slot',async()=>{
  const queue=new EvidenceReadQueue(1);const active=new AbortController(),queued=new AbortController();let finish;let invoked=false;
  const first=queue.run(()=>new Promise(resolve=>{finish=resolve;}),active.signal);await tick();
  const second=queue.run(async()=>{invoked=true;},queued.signal);const rejected=assert.rejects(second,/cancelled/);
  queued.abort();active.abort();await rejected;await tick();assert.equal(invoked,false);
  let thirdStarted=false;const third=queue.run(async()=>{thirdStarted=true;},new AbortController().signal);await tick();assert.equal(thirdStarted,false);
  finish();await first;await third;assert.equal(thirdStarted,true);
});
test('queue rejects exhausted capacity and invalid bounds without starting work',async()=>{
  for(const bounds of [[0,1],[1,0],[NaN,1],[9,1],[1,257]])assert.throws(()=>new EvidenceReadQueue(...bounds));
  const queue=new EvidenceReadQueue(1,1);let finish;
  const first=queue.run(()=>new Promise(resolve=>{finish=resolve;}),new AbortController().signal);await tick();
  const controller=new AbortController();const second=queue.run(async()=>{},controller.signal);const rejected=assert.rejects(second,/cancelled/);
  await assert.rejects(queue.run(async()=>assert.fail('capacity exceeded'),new AbortController().signal),/busy/);
  controller.abort();await rejected;finish();await first;
});

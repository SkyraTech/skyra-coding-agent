import test from 'node:test';
import assert from 'node:assert/strict';
import {ActivationClient} from '../packages/client/src/activation.ts';
test('activation SDK binds project and preparation before confirming native access',async()=>{
 const calls=[];const client=new ActivationClient({post:async(path,body)=>{calls.push({path,body});return {sha256:'a'.repeat(64),plan:{version:1,project_id:'p',preparation:'s',starts_work:false}};}});
 const review=await client.preview('p',{preparation:'s'});assert.equal(review.sha256,'a'.repeat(64));assert.equal(calls[0].path,'/v1/projects/p/source-activation/preview');await assert.rejects(client.preview('../p',{preparation:'s'}),TypeError);
 assert.throws(()=>client.decode({activation:{project_id:'other',request_id:'r',config:{project:'other'},active:true,reconciliation_required:false,starts_work:false}},'p','r'),TypeError);
});

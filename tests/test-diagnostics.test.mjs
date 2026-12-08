import test from 'node:test';
import assert from 'node:assert/strict';
import {checkedDiagnostics} from '../packages/client/src/testDiagnostics.ts';
import {checkedVerification} from '../packages/client/src/proposalVerification.ts';
const diagnostic=()=>({origin:'untrusted_test_output',coverage:'bounded',available:true,limited:false,categories:['compiler'],locations:[{path:'src/main.ts',line:12,code:'TS2304'}]});
test('diagnostic projection keeps bounded locations and strips raw output and messages',()=>{
 const d=diagnostic();d.output='SECRET';d.locations[0].message='SECRET';
 assert.deepEqual(checkedDiagnostics(d),diagnostic());assert.doesNotMatch(JSON.stringify(checkedDiagnostics(d)),/SECRET/);
});
test('malformed, absolute, traversal, control and unconfirmed diagnostic evidence fails closed',()=>{
 for(const path of ['/private/a.ts','C:/private/a.ts','../a.ts','a/../a.ts','a\\b.ts','a\n.ts'])assert.throws(()=>checkedDiagnostics({...diagnostic(),locations:[{path,line:1}]}));
 for(const code of ['TS2304\n','SECRET','TS23','CS123456'])assert.throws(()=>checkedDiagnostics({...diagnostic(),locations:[{path:'a.ts',line:1,code}]}));
 for(const change of [{origin:'trusted'},{coverage:'complete'},{available:false},{categories:['SECRET']},{categories:['compiler','compiler']},{locations:Array(9).fill({path:'a.ts',line:1})},{limited:'false'}])assert.throws(()=>checkedDiagnostics({...diagnostic(),...change}));
});
test('verification receipt accepts historical checks without diagnostics and safely decodes new ones',()=>{
 const chat='chat',proposal='a'.repeat(32),receipt={chat,proposal_id:proposal,request_id:'b'.repeat(32),run_id:'c'.repeat(32),assignment_id:'d'.repeat(32),state:'running',run_state:'running',position:1,maximum_steps:4,integrity_confirmed:true,control:null,checks:[{phase:'before',passed:false,exit_code:1,cleanup_confirmed:true}],approval:null,source_delivery:'not_requested',scope:'registered_snapshot'};
 assert.equal(checkedVerification(receipt,chat,proposal).checks[0].diagnostics,undefined);
 receipt.checks[0].diagnostics={...diagnostic(),output:'SECRET'};
 assert.deepEqual(checkedVerification(receipt,chat,proposal).checks[0].diagnostics,diagnostic());
 receipt.checks[0].diagnostics.locations[0].path='../secret';assert.throws(()=>checkedVerification(receipt,chat,proposal));
});

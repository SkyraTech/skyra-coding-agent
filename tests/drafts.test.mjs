import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readDraft,writeDraft,draftKey,draftFingerprint,clearSubmittedDraft} from '../apps/desktop/src/draftStore.ts';

const values=new Map();
Object.defineProperty(globalThis,'localStorage',{configurable:true,value:{getItem:key=>values.get(key)??null,setItem:(key,value)=>values.set(key,value),removeItem:key=>values.delete(key)}});

test('drafts are scoped, preserve conflicts and only remove the exact submitted snapshot',async()=>{
  values.clear();
  const original=writeDraft('project','session','First task',null);
  assert.equal(readDraft('other','session').value,null);
  assert.equal(readDraft('project','another').value,null);
  const snapshot=await draftFingerprint(original);
  const newer=writeDraft('project','session','Next task',original);
  assert.throws(()=>writeDraft('project','session','Stale overwrite',original));
  await clearSubmittedDraft('project','session',snapshot);
  assert.equal(readDraft('project','session').value.text,'Next task');
  const nextSnapshot=await draftFingerprint(newer);
  // Another window saves while asynchronous hashing is in flight.
  const clearing=clearSubmittedDraft('project','session',nextSnapshot);
  const latest=writeDraft('project','session','Newest task',newer);
  await clearing;
  assert.equal(readDraft('project','session').value.text,'Newest task');
  await clearSubmittedDraft('project','session');
  assert.equal(readDraft('project','session').value.text,'Newest task');
  await clearSubmittedDraft('project','session',await draftFingerprint(latest));
  assert.equal(readDraft('project','session').value,null);
});

test('invalid local drafts remain intact instead of becoming another session draft',()=>{
  for(const value of ['{broken',JSON.stringify({version:1,project:'foreign',session:'session',text:'private',updated:1}),JSON.stringify({version:1,project:'project',session:'session',text:'x'.repeat(8001),updated:1})]) {
    values.set(draftKey('project','session'),value);
    assert.throws(()=>readDraft('project','session'));
    assert.equal(values.get(draftKey('project','session')),value);
  }
});

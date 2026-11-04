import {test} from 'node:test';
import assert from 'node:assert/strict';
import {parseIntent,saveIntent,chatKey} from '../apps/desktop/src/chatJournal.ts';

const intent=()=>({provider:'catalogue_test',content:'Please inspect this project',mode:'chat',request_id:'request-1',attachment_ids:[],dispatch_authorized:true});
test('journal round-trip retains exact Unicode content, scope and request identity',()=>{
 const value={...intent(),content:'Hello\r\n\u4e16\u754c',attachment_ids:['a'.repeat(32)],draft_sha256:'b'.repeat(64),turn_id:'turn-1'};
 assert.deepEqual(parseIntent(JSON.stringify(value)),value);
 assert.notEqual(chatKey('project-a','chat'),chatKey('project-b','chat'));
});
test('invalid saved requests fail before transport or overwriting storage',()=>{
 for(const changed of [{mode:'build'},{provider:'arbitrary'},{content:''},{content:'x'.repeat(8001)},{attachment_ids:['bad']},{attachment_ids:['a'.repeat(32),'a'.repeat(32)]},{dispatch_authorized:'true'},{draft_sha256:'bad'},{turn_id:'../elsewhere'},{unexpected:'extra'}])assert.throws(()=>parseIntent(JSON.stringify({...intent(),...changed})));
 assert.throws(()=>parseIntent('{broken'));assert.throws(()=>parseIntent(' '.repeat(60001)));
});
test('compare-and-save refuses an overwritten request without losing either intent',()=>{
 const data=new Map();globalThis.localStorage={getItem:key=>data.get(key)??null,setItem:(key,value)=>data.set(key,value)};
 try{
  const key=chatKey('project','chat'),raw=saveIntent(key,intent(),null);
  data.set(key,'changed-in-another-window');
  assert.throws(()=>saveIntent(key,{...intent(),turn_id:'turn-1'},raw),/another window/);
  assert.equal(data.get(key),'changed-in-another-window');
 }finally{delete globalThis.localStorage;}
});

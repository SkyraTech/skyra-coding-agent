import {test} from 'node:test';
import assert from 'node:assert/strict';
import {messageSearch,messageWindow,chat} from '../packages/client/src/catalog.ts';

test('search and window projections reject scope/cursor/anchor substitutions',()=>{
  const row={conversation_id:'chat',message_id:7,role:'user',title:'Saved chat',archived:false,snippet:'needle'};
  const raw={project_id:'project',query:'needle',snapshot:9,results:[row],has_more:true,next_before:7};
  assert.equal(messageSearch(raw,'project','needle').results[0].message_id,7);
  for(const override of [{project_id:'foreign'},{query:'other'},{next_before:8},{results:[row,row]},{snapshot:6},{results:[{...row,role:'system'}]}])assert.throws(()=>messageSearch({...raw,...override},'project','needle'));
  const page={project_id:'project',conversation_id:'chat',anchor_id:7,has_newer:true,messages:[{id:7,role:'user',content:'needle'}],has_more:false,next_before:0};
  assert.equal(messageWindow(page,'project','chat',7).newer,true);
  assert.throws(()=>messageWindow({...page,anchor_id:8},'project','chat',7));
  assert.throws(()=>messageWindow({...page,project_id:'foreign'},'project','chat',7));
  assert.throws(()=>messageWindow({...page,messages:[]},'project','chat',7));
});

test('Unicode title contracts count code points without truncating emoji',()=>{
  const value={id:'chat',title:'😀'.repeat(120),custom_title:true,pinned:false,archived:false,revision:1,message_count:1};
  assert.equal(chat(value).title,value.title);
  assert.throws(()=>chat({...value,title:'😀'.repeat(121)}));
});

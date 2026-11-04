import {test} from 'node:test';
import assert from 'node:assert/strict';
import {chat,chats} from '../packages/client/src/catalog.ts';

test('chat metadata decoder retains typed display fields and rejects contradictory types',()=>{
  const value={id:'chat-1',title:'Article project',custom_title:true,pinned:true,archived:false,revision:2,message_count:7};
  assert.deepEqual(chat({...value,token:'never expose',policy:'full'}),value);
  for(const override of [{pinned:1},{archived:null},{revision:-1},{revision:Number.MAX_SAFE_INTEGER+1},{title:''},{id:'../foreign'}])assert.throws(()=>chat({...value,...override}));
  assert.throws(()=>chats({chats:[value,value],has_more:false}));
  assert.throws(()=>chats({chats:[value],has_more:'false'}));
  assert.throws(()=>chats({project_id:'foreign',chats:[value],has_more:false},'project')); 
});

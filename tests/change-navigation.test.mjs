import {test} from 'node:test';
import assert from 'node:assert/strict';
import {changeStarts,rowIdentity} from '../apps/desktop/src/changeNavigation.ts';
import {lineDiff} from '../packages/client/src/proposal.ts';
test('change navigation groups adjacent replacements and keeps separate insertion/deletion regions',()=>{
  const diff=lineDiff('a\nb\nc\nd\ne\nf\n','A\nb\nc\nd\nE\nf\n');
  const starts=changeStarts(diff.rows);
  assert.equal(starts.size,2);
  assert.deepEqual([...starts.values()],[0,1]);
  const add={kind:'add',value:'new\n',old:null,next:1},remove={kind:'remove',value:'old\n',old:1,next:null};
  assert.equal(changeStarts([remove,add]).size,1);
  assert.equal(changeStarts([remove,5,add]).size,2);
  assert.notEqual(rowIdentity(add),rowIdentity(remove));
  assert.equal(changeStarts([]).size,0);
});

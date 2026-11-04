import {test} from 'node:test';
import assert from 'node:assert/strict';
import {decodeVisibility} from '../apps/desktop/src/modelVisibilityStore.ts';
const id='11111111-1111-4111-8111-111111111111';
test('visibility accepts bounded per-model choices and rejects unsafe or corrupt saved state',()=>{
  assert.deepEqual(decodeVisibility(null),{});
  assert.deepEqual(decodeVisibility(JSON.stringify({version:1,overrides:{[id]:false,'legacy:fixture-model':true}})),{[id]:false,'legacy:fixture-model':true});
  for(const value of ['invalid',JSON.stringify({version:2,overrides:{}}),JSON.stringify({version:1,overrides:{[id]:'false'}}),'{"version":1,"overrides":{"__proto__":false}}',JSON.stringify({version:1,overrides:{'not-a-model':true}}),JSON.stringify({version:1,overrides:{},key:'unexpected'})])assert.throws(()=>decodeVisibility(value));
});

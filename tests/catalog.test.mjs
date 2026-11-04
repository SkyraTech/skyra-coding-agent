import test from 'node:test';
import assert from 'node:assert/strict';
import { projects, dashboard, messages, connections } from '../packages/client/src/catalog.ts';

test('catalog decoders preserve project boundaries and discard unneeded server fields', () => {
  assert.deepEqual(projects({ projects: [{ id: 'p', name: 'Skyra', private: 'ignored' }] }), [{ id: 'p', name: 'Skyra' }]);
  assert.throws(() => projects({ projects: [{ id: '../p', name: 'Skyra' }] }), TypeError);
  assert.throws(() => dashboard({ project: { id: 'p', name: 'Skyra', mode: 'unrestricted' } }), TypeError);
  assert.throws(() => messages({ messages: [{ id: 1, role: 'system', content: 'Untrusted' }] }), TypeError);
  assert.throws(() => connections({ connections: [{ id: 'c', template: {} }] }), TypeError);
});

test('approved context supports the backend32-file boundary and rejects overflow', () => {
  const connection = count => ({ id: 'connection', state: 'active', credential_matches: true,
    expires: 2000000000, remaining_calls: 1, total_calls: 1,
    template: { resource: 'workspace:test', provider: 'provider', profile: 'tests', mode: 'feature',
      auto_accept: false, max_calls: 1, skills: [], files: Array.from({ length: count }, (_, i) => `src/file-${i}.ts`) } });
  assert.equal(connections({ connections: [connection(32)] })[0].template.files.length, 32);
  assert.throws(() => connections({ connections: [connection(33)] }), TypeError);
});

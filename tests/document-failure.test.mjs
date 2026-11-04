import {test} from 'node:test';
import assert from 'node:assert/strict';
import {documentFailure} from '../apps/desktop/src/documentFailure.ts';
import {documentActivity} from '../apps/desktop/src/conversationPresentation.ts';
import {checkedStatus} from '../apps/desktop/src/documentService.ts';

test('document failure messages use fixed codes and hide untrusted details',()=>{
 assert.match(documentFailure('renderer_version_timeout'),/did not start/);
 assert.match(documentFailure('renderer_conversion_timeout'),/conversion exceeded/);
 for(const value of ['PRIVATE_PATH','<img src=x onerror=alert(1)>','constructor',{},null,undefined]){
  assert.equal(documentFailure(value),'Document processing failed. No completed output is available.');
 }
 const record={kind:'coding.document_status',job_id:'a'.repeat(32),operation:'convert',state:'failed',execution:'finished',has_artifacts:false,failure:'renderer_conversion_timeout'};
 assert.match(documentActivity(JSON.stringify(record)).description,/conversion exceeded/);
 assert.doesNotMatch(documentActivity(JSON.stringify({...record,failure:'PRIVATE_PATH'})).description,/PRIVATE/);
});

test('legacy statuses remain supported; malformed failure metadata is rejected',()=>{
 const row={job_id:'a'.repeat(32),operation:'convert',state:'failed',execution:'finished',has_artifacts:false};
 assert.equal(checkedStatus(row,row.job_id).state,'failed');
 assert.equal(checkedStatus({...row,failure:'renderer_process_failed'},row.job_id).failure,'renderer_process_failed');
 for(const failure of [{},[],42,'x'.repeat(65)])assert.throws(()=>checkedStatus({...row,failure},row.job_id));
});

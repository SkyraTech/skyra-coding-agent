import {test} from 'node:test';
import assert from 'node:assert/strict';
import {proposalReview,lineDiff,splitDiff,newlineStyle} from '../packages/client/src/proposal.ts';
const sample=()=>({id:'proposal',project:'project',state:'ready',context_sha256:'a'.repeat(64),response_sha256:'b'.repeat(64),context:{files:[{path:'src/main.ts',sha256:'c'.repeat(64),protected:false,content:'// context\r\nconst value = 41;\r\n// retained\r\n'}]},response:{summary:'Return the correct value',patches:[{path:'src/main.ts',expected_sha256:'c'.repeat(64),old:'41',new:'42'}]}});
test('proposal projects full captured and proposed files without modifying its input',()=>{
  const raw=sample(),saved=JSON.stringify(raw),p=proposalReview(raw,'proposal','project');
  assert.equal(p.files[0].after,'// context\r\nconst value = 42;\r\n// retained\r\n');
  assert.equal(p.files[0].before,raw.context.files[0].content);
  assert.equal(p.files[0].kind,'modified');assert.equal(JSON.stringify(raw),saved);
  assert.equal(proposalReview({...raw,state:'generating',response:null},'proposal','project'),null);
  assert.throws(()=>proposalReview({...raw,state:'failed',response:null},'proposal','project'),/no reviewable changes/);
});
test('proposal rejects mismatched identities, protected/unselected/duplicate and ambiguous edits',()=>{
  for(const mutate of [p=>p.id='other',p=>p.project='other',p=>p.context_sha256='bad',p=>p.response_sha256=null,p=>p.context.files[0].protected=true,p=>p.response.patches[0].path='../escape',p=>p.response.patches[0].path='unselected.ts',p=>p.response.patches[0].expected_sha256='d'.repeat(64),p=>p.response.patches.push(p.response.patches[0]),p=>p.context.files.push(p.context.files[0]),p=>p.response.patches[0].old='',p=>p.response.patches[0].old='absent',p=>p.context.files[0].content='41 and 41',p=>p.response.patches[0].new='41']) {
    const raw=sample();mutate(raw);assert.throws(()=>proposalReview(raw,'proposal','project'));
  }
});
test('new file requires an explicit absent input; empty replacement is modified, not deleted',()=>{
  const raw=sample();raw.context.files[0]={path:'new.ts',sha256:'absent',exists:false,protected:false,content:''};
  raw.response.patches=[{path:'new.ts',expected_sha256:'absent',old:'',new:'export {};\n'}];
  assert.equal(proposalReview(raw,'proposal','project').files[0].kind,'added');
  raw.context.files[0].exists=true;assert.throws(()=>proposalReview(raw,'proposal','project'));
  const empty=sample();empty.response.patches[0].old=empty.context.files[0].content;empty.response.patches[0].new='';
  assert.deepEqual(proposalReview(empty,'proposal','project').files.map(f=>[f.kind,f.after]),[['modified','']]);
});
function reconstruct(before,after) {
  const diff=lineDiff(before,after);
  assert.equal(diff.rows.filter(r=>r.kind!=='add').map(r=>r.value).join(''),before);
  assert.equal(diff.rows.filter(r=>r.kind!=='remove').map(r=>r.value).join(''),after);
  assert.deepEqual(diff.rows.filter(r=>r.old!==null).map(r=>r.old),Array.from({length:diff.rows.filter(r=>r.old!==null).length},(_,i)=>i+1));
  assert.deepEqual(diff.rows.filter(r=>r.next!==null).map(r=>r.next),Array.from({length:diff.rows.filter(r=>r.next!==null).length},(_,i)=>i+1));
  return diff;
}
test('line diffs preserve exact Unicode, CRLF, blank lines and final newline changes',()=>{
  for(const [value,style] of [['plain','None'],['a\n','LF'],['a\r\n','CRLF'],['a\r','CR'],['a\r\nb\n','Mixed']])assert.equal(newlineStyle(value),style);
  for(const [before,after] of [['','x\n'],['x\n',''],['one\ntwo\nthree\n','one\nchanged\nthree\n'],['a\n','a'],['a\r\n\r\n😀','a\n\nß\n'],['repeat\nrepeat\n','repeat\nother\nrepeat\n']])reconstruct(before,after);
  assert.deepEqual(reconstruct('a\nb\nc\n','a\nx\nc\n').rows.map(r=>r.kind),['same','remove','add','same']);
});
test('large changed regions use bounded alignment with exact reconstruction',()=>{
  const diff=reconstruct('prefix\n'+'old\n'.repeat(600)+'suffix\n','prefix\n'+'new\n'.repeat(600)+'suffix\n');
  assert.equal(diff.coarse,true);assert.equal(diff.added,600);assert.equal(diff.removed,600);
});
test('split review pairs replacements and preserves unmatched additions and deletions',()=>{
  const diff=lineDiff('a\nb\nc\n','a\nx\ny\nc\n'),pairs=splitDiff(diff.rows);
  assert.equal(pairs[1].left.value,'b\n');assert.equal(pairs[1].right.value,'x\n');
  assert.equal(pairs[2].left,null);assert.equal(pairs[2].right.value,'y\n');
  assert.equal(pairs.filter(p=>p.left).map(p=>p.left.value).join(''),'a\nb\nc\n');
  assert.equal(pairs.filter(p=>p.right).map(p=>p.right.value).join(''),'a\nx\ny\nc\n');
  assert.deepEqual(splitDiff([7,...diff.rows,3]).filter(p=>typeof p==='number'),[7,3]);
});
test('repeated-line combinations reconstruct both files deterministically',()=>{
  let seed=42;const random=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed;};
  for(let n=0;n<120;n++) {
    const before=Array.from({length:random()%35},()=>['a\n','b\n','\n','😀\n'][random()%4]).join('');
    const after=Array.from({length:random()%35},()=>['a\n','c\n','\n','ß\n'][random()%4]).join('');
    reconstruct(before,after);
  }
});

import { object, text } from './catalog.ts';

export type FileChange = {path:string; kind:'added'|'modified'; before:string; after:string; expected:string};
export type ProposalReview = {context_sha256:string; response_sha256:string; summary:string; files:FileChange[];model?:string};
const hash = (v:unknown):v is string => typeof v==='string' && /^[a-f0-9]{64}$/.test(v);
/** Only host-defined failure codes become display text; never render provider errors. */
export function proposalFailure(value:unknown, proposal:string, project:string):string|null {
  const p=object(value);
  if(p.id!==proposal || p.project!==project || !hash(p.context_sha256) || !hash(p.response_sha256))
    throw new TypeError('Invalid proposal failure binding');
  if(p.state!=='failed' || p.response!==null)return null;
  const messages:Record<string,string>={
    provider_timeout:'The model request timed out. No reviewable changes were returned. No automatic retry was made.',
    provider_http_429:'The provider rate limit was reached. No reviewable changes were returned. No automatic retry was made.',
    invalid_model_response:'The model response did not pass validation. No reviewable changes are available.',
  };
  return typeof p.error==='string' && Object.hasOwn(messages,p.error)?messages[p.error]!:null;
}
function source(v:unknown):string {
  if(typeof v!=='string' || v.length>1_048_576) throw new TypeError('Invalid bounded proposal text');
  return v;
}
function path(v:unknown):string {
  const name=text(v,1024);
  if(name.includes('\\') || name.startsWith('/') || /[\x00-\x1f:]/.test(name) || name.split('/').some(p=>!p || p==='.' || p==='..')) throw new TypeError('Invalid proposal path');
  return name;
}
/** Read-only projection of the host-normalized patch; never reads or writes disk. */
export function proposalReview(value:unknown, proposal:string, project:string):ProposalReview|null {
  const p=object(value);
  if(p.id!==proposal || p.project!==project || !hash(p.context_sha256) || !hash(p.response_sha256)) throw new TypeError('Invalid proposal review binding');
  if(p.response===null && p.state==='generating') return null;
  if(p.response===null)throw new TypeError('This attempt has no reviewable changes. Inspect task status.');
  const response=object(p.response), context=object(p.context);
  const summary=text(response.summary,4000);
  if(!Array.isArray(context.files) || context.files.length>32 || !Array.isArray(response.patches) || !response.patches.length || response.patches.length>10) throw new TypeError('Invalid proposal change set');
  const records=new Map<string,Record<string,unknown>>();
  for(const raw of context.files) {
    const record=object(raw), name=path(record.path);
    if(records.has(name) || typeof record.protected!=='boolean' || !(hash(record.sha256) || record.sha256==='absent')) throw new TypeError('Invalid proposal file record');
    source(record.content); records.set(name,record);
  }
  const seen=new Set<string>();
  const files=response.patches.map(raw=>{
    const patch=object(raw), name=path(patch.path), record=records.get(name);
    if(!record || record.protected || seen.has(name) || patch.expected_sha256!==record.sha256) throw new TypeError('Proposal target is protected, duplicate or mismatched');
    seen.add(name);
    const before=source(record.content), old=source(patch.old), replacement=source(patch.new);
    let after:string;
    if(record.sha256==='absent') {
      if(before || old || !replacement || record.exists!==false) throw new TypeError('Invalid proposed file creation');
      after=replacement;
    } else {
      const start=before.indexOf(old);
      if(!old || start<0 || before.indexOf(old,start+1)>=0 || old===replacement) throw new TypeError('Proposal replacement is ambiguous or unchanged');
      after=before.slice(0,start)+replacement+before.slice(start+old.length);
    }
    source(after);
    return {path:name,kind:record.sha256==='absent'?'added' as const:'modified' as const,before,after,expected:patch.expected_sha256 as string};
  });
  return {context_sha256:p.context_sha256,response_sha256:p.response_sha256,summary,files,
    ...(p.model===undefined?{}:{model:text(p.model,128)})};
}

export type DiffRow={kind:'same'|'remove'|'add'; value:string; old:number|null; next:number|null};
export function newlineStyle(value:string):string {
  const crlf=value.includes('\r\n'), remaining=value.replace(/\r\n/g,'');
  const lf=remaining.includes('\n'),cr=remaining.includes('\r');
  if(Number(crlf)+Number(lf)+Number(cr)>1)return 'Mixed';
  return crlf?'CRLF':lf?'LF':cr?'CR':'None';
}
export function splitDiff(rows:(DiffRow|number)[]):(number|{left:DiffRow|null;right:DiffRow|null})[] {
  const pairs:(number|{left:DiffRow|null;right:DiffRow|null})[]=[];
  for(let i=0;i<rows.length;) {
    const row=rows[i];
    if(typeof row==='number') {pairs.push(row);i++;continue;}
    if(row.kind==='same') {pairs.push({left:row,right:row});i++;continue;}
    const removed:DiffRow[]=[],added:DiffRow[]=[];
    while(i<rows.length) {
      const edit=rows[i];if(typeof edit==='number'||edit.kind==='same')break;
      (edit.kind==='remove'?removed:added).push(edit);i++;
    }
    for(let n=0;n<Math.max(removed.length,added.length);n++)pairs.push({left:removed[n]??null,right:added[n]??null});
  }
  return pairs;
}
function lines(value:string):string[] { return value.match(/[^\n]*\n|[^\n]+$/g) || []; }
/** Bounded line alignment. Large changed regions use an exact coarse replacement. */
export function lineDiff(before:string,after:string):{rows:DiffRow[];coarse:boolean;added:number;removed:number} {
  const a=lines(before), b=lines(after); let prefix=0,suffix=0;
  while(prefix<a.length && prefix<b.length && a[prefix]===b[prefix])prefix++;
  while(suffix<a.length-prefix && suffix<b.length-prefix && a[a.length-1-suffix]===b[b.length-1-suffix])suffix++;
  const x=a.slice(prefix,a.length-suffix), y=b.slice(prefix,b.length-suffix);
  const coarse=(x.length+1)*(y.length+1)>250_000;
  const edits:{kind:DiffRow['kind'];value:string}[]=a.slice(0,prefix).map(value=>({kind:'same',value}));
  if(coarse) {
    for(const value of x)edits.push({kind:'remove',value});
    for(const value of y)edits.push({kind:'add',value});
  } else {
    const width=y.length+1, table=new Uint32Array((x.length+1)*width);
    for(let i=x.length-1;i>=0;i--)for(let j=y.length-1;j>=0;j--)table[i*width+j]=x[i]===y[j]?1+table[(i+1)*width+j+1]:Math.max(table[(i+1)*width+j],table[i*width+j+1]);
    let i=0,j=0;
    while(i<x.length || j<y.length) {
      if(i<x.length && j<y.length && x[i]===y[j]) {edits.push({kind:'same',value:x[i++]});j++;}
      else if(i<x.length && (j===y.length || table[(i+1)*width+j]>=table[i*width+j+1])) edits.push({kind:'remove',value:x[i++]});
      else edits.push({kind:'add',value:y[j++]});
    }
  }
  for(const value of a.slice(a.length-suffix))edits.push({kind:'same',value});
  let old=0,next=0,added=0,removed=0;
  const rows=edits.map(edit=>{
    if(edit.kind==='add')added++;
    if(edit.kind==='remove')removed++;
    return {...edit,old:edit.kind==='add'?null:++old,next:edit.kind==='remove'?null:++next};
  });
  return {rows,coarse,added,removed};
}

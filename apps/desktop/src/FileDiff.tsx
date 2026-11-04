import { useMemo, useRef, useState } from 'react';
import { lineDiff, splitDiff, newlineStyle, type FileChange, type DiffRow } from '../../../packages/client/src/proposal.ts';
import useCodeHighlight from './useCodeHighlight';
import SyntaxText from './SyntaxText';
import {displayLine,type SyntaxToken} from './syntaxTokens';
import {changeStarts,rowIdentity} from './changeNavigation';

export type DiffPreferences={mode:'unified'|'split'|'files';all:boolean};
function code(value:string) { return value.endsWith('\n')?value.slice(0,-1).replace(/\r$/,''):value; }
function boundedLines(value:string) { let count=0; for(const ch of value)if(ch==='\n'&&++count>6000)return false;return true; }
function Line({row,tokens,start,current}:{row:DiffRow;tokens?:SyntaxToken[];start?:number;current?:number}) {
  return <div data-change-start={start} data-current-change={start!==undefined&&start===current?'true':undefined} className={`diff-row ${row.kind==='remove'?'removed':row.kind==='add'?'added':''}`}>
    {row.kind!=='same'&&<span className="sr-only">{row.kind==='add'?'Added':'Removed'} line {row.next??row.old}: </span>}
    <span className="line-number" aria-hidden="true">{row.old??''}</span><span className="line-number" aria-hidden="true">{row.next??''}</span>
    <span className="line-marker" aria-hidden="true">{row.kind==='remove'?'−':row.kind==='add'?'+':' '}</span>
    <code><SyntaxText text={code(row.value)} tokens={tokens&&displayLine(tokens)}/>{!row.value.endsWith('\n')&&<small className="line-ending"> · No newline at end of file</small>}</code>
  </div>;
}
export default function FileDiff({file,preferences,onPreferences}:{file:FileChange;preferences?:DiffPreferences;onPreferences?:(value:DiffPreferences)=>void}) {
  const [local,setLocal]=useState<DiffPreferences>({mode:'unified',all:false});
  const codeView=useRef<HTMLDivElement>(null);
  const [activeChange,setActiveChange]=useState(0);
  const {mode,all}=preferences||local;
  const highlight=useCodeHighlight(file.path,file.before,file.after);
  const tokensFor=(row:DiffRow)=>row.kind==='remove'?highlight?.before?.lines[(row.old||1)-1]:highlight?.after?.lines[(row.next||1)-1];
  const update=(next:DiffPreferences)=>{if(onPreferences)onPreferences(next);else setLocal(next);};
  const diff=useMemo(()=>file.before.length+file.after.length<=200_000&&boundedLines(file.before)&&boundedLines(file.after)?lineDiff(file.before,file.after):null,[file]);
  const view=diff?mode:'files';
  const rows=useMemo(()=>{
    if(!diff)return [];
    if(all)return diff.rows;
    const visible=new Set<number>();
    diff.rows.forEach((row,index)=>{if(row.kind!=='same')for(let n=Math.max(0,index-3);n<=Math.min(diff.rows.length-1,index+3);n++)visible.add(n);});
    const result:(DiffRow|number)[]=[];let skipped=0;
    diff.rows.forEach((row,index)=>{if(visible.has(index)){if(skipped)result.push(skipped);skipped=0;result.push(row);}else skipped++;});
    if(skipped)result.push(skipped);return result;
  },[diff,all]);
  const limited=rows.length>1200, displayed=rows.slice(0,1200);
  const pairs=useMemo(()=>splitDiff(displayed),[rows]);
  const starts=useMemo(()=>changeStarts(displayed),[rows]);
  const current=Math.min(activeChange,Math.max(0,starts.size-1));
  const jump=(index:number)=>{
    if(index<0||index>=starts.size)return;
    setActiveChange(index);
    const view=codeView.current,target=view?.querySelector<HTMLElement>(`[data-change-start="${index}"]`);
    if(view&&target)view.scrollTop+=target.getBoundingClientRect().top-view.getBoundingClientRect().top-40;
  };
  const beforeStyle=newlineStyle(file.before),afterStyle=newlineStyle(file.after);
  return <section className="file-diff" aria-label={`Changes in ${file.path}`}>
    <div className="diff-toolbar"><div className="diff-file-heading"><strong title={file.path}>{file.path.split('/').at(-1)}</strong><small>{file.kind==='added'?'Added':'Modified'}</small></div><span className="diff-statistics">{diff?`+${diff.added} −${diff.removed} lines`:'Full content'}</span>
      <div className="diff-views" role="group" aria-label="Change view">{(['unified','split','files'] as const).map(value=><button key={value} type="button" aria-label={value==='unified'?'Unified diff':value==='split'?'Split diff':'Full files'} aria-pressed={view===value} disabled={!diff&&value!=='files'} onClick={()=>update({mode:value,all})}>{value==='unified'?'Unified':value==='split'?'Split':'Full files'}</button>)}</div>
    </div>
    <p className="diff-file-path">{file.path}</p>
    <p className="diff-scope-note" title="Before and after belong to the captured proposal, not a live disk comparison. Application to project files is reviewed separately.">Snapshot comparison{(highlight?.before||highlight?.after)&&<span className="syntax-language"> · {highlight?.after?.language||highlight?.before?.language}</span>}</p>
    {beforeStyle!==afterStyle&&<p role="note">Line endings: {beforeStyle} → {afterStyle}</p>}
    {!diff&&<p role="note">Line diff exceeds the display budget. Complete before/after content is available below.</p>}
    {diff?.coarse&&<p role="note">Large changed region: showing a coarse replacement to keep review responsive.</p>}
    {view==='files'?<div className="full-file-pair">
      <section><h4>Before · {file.kind==='added'?'file absent':'captured input'}</h4><pre className="removed" tabIndex={0} aria-label="Captured file content"><SyntaxText text={file.before||'(empty)'} tokens={file.before?highlight?.before?.lines.flat():undefined}/></pre></section>
      <section><h4>After · proposed</h4><pre className="added" tabIndex={0} aria-label="Proposed file content"><SyntaxText text={file.after||'(empty file — not deleted)'} tokens={file.after?highlight?.after?.lines.flat():undefined}/></pre></section>
    </div>:<>
      <div className="diff-navigation"><label className="diff-context"><input type="checkbox" checked={all} onChange={e=>update({mode,all:e.target.checked})}/> Show unchanged lines</label>{starts.size>0&&<div className="change-navigation" role="group" aria-label="Change navigation"><span aria-live="polite">{current+1} of {starts.size} shown changes</span><button type="button" aria-label="Previous change" title="Previous change (Alt+←)" aria-keyshortcuts="Alt+ArrowLeft" disabled={current===0} onClick={()=>jump(current-1)}>↑</button><button type="button" aria-label="Next change" title="Next change (Alt+→)" aria-keyshortcuts="Alt+ArrowRight" disabled={current===starts.size-1} onClick={()=>jump(current+1)}>↓</button></div>}</div>
      {limited&&<p role="note">Diff display limited to 1,200 rows. Select Full files to inspect all captured and proposed content.</p>}
      <div ref={codeView} className={`diff-code ${mode}`} role="region" aria-label={mode==='split'?'Split file diff':'Unified file diff'} tabIndex={0} onKeyDown={event=>{if(event.altKey&&!event.ctrlKey&&!event.metaKey&&!event.shiftKey&&['ArrowLeft','ArrowRight'].includes(event.key)){event.preventDefault();event.stopPropagation();jump(current+(event.key==='ArrowLeft'?-1:1));}}}>
        {mode==='split'?<div className="split-table"><div className="split-head"><span>Before</span><span>Proposed</span></div>{pairs.map((row,index)=>typeof row==='number'?<div className="diff-gap" key={index}>{row} unchanged {row===1?'line':'lines'} hidden</div>:
          <div className="split-row" key={index}>
            <div data-change-start={row.left?starts.get(rowIdentity(row.left)):row.right?starts.get(rowIdentity(row.right)):undefined}>{row.left&&<Line row={{...row.left,next:null}} tokens={highlight?.before?.lines[(row.left.old||1)-1]}/>}</div><div>{row.right&&<Line row={{...row.right,old:null}} tokens={highlight?.after?.lines[(row.right.next||1)-1]}/>}</div>
          </div>)}</div>:displayed.map((row,index)=>typeof row==='number'?<div className="diff-gap" key={index}>{row} unchanged {row===1?'line':'lines'} hidden</div>:<Line key={index} row={row} tokens={tokensFor(row)} start={starts.get(rowIdentity(row))} current={current}/>)}
      </div>
    </>}
  </section>;
}

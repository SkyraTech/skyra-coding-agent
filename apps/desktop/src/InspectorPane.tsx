import {useEffect,useRef,useState,type ReactNode} from 'react';

const preferenceKey='skyra.code.details-width.v1';
const initialWidth=()=>{try{const value=Number(localStorage.getItem(preferenceKey));if(Number.isFinite(value)&&value>=360&&value<=960)return value;}catch{}return 640;};

/** Local layout preference only; no workspace or execution configuration. */
export default function InspectorPane({title,close,children}:{title:string;close:()=>void;children:ReactNode}){
  const [preferred,setPreferred]=useState(initialWidth),[viewport,setViewport]=useState(innerWidth);
  const drag=useRef<{x:number;width:number;last:number;selection:string;cursor:string}|null>(null);
  const maximum=Math.min(960,Math.max(360,viewport-232-320));
  const width=viewport>1000?Math.min(maximum,Math.max(360,preferred)):Math.min(viewport-24,preferred);
  useEffect(()=>{const resize=()=>setViewport(innerWidth);addEventListener('resize',resize);return()=>removeEventListener('resize',resize);},[]);
  const restore=()=>{const current=drag.current;if(current){document.body.style.userSelect=current.selection;document.body.style.cursor=current.cursor;drag.current=null;}};
  useEffect(()=>()=>restore(),[]);
  const save=(value:number)=>{setPreferred(value);try{localStorage.setItem(preferenceKey,String(value));}catch{/* Non-authoritative preference. */}};
  const finish=()=>{const value=drag.current?.last;restore();if(value!==undefined)save(value);};
  const dismiss=()=>{close();queueMicrotask(()=>document.querySelector<HTMLButtonElement>('.inspector-toggle')?.focus());};
  return <aside className="inspector" style={{width}} aria-label="Task details panel">
    {viewport>1000&&<div className="inspector-resize" role="separator" aria-label="Resize details panel" aria-orientation="vertical" tabIndex={0}
      aria-valuemin={360} aria-valuemax={maximum} aria-valuenow={Math.round(width)}
      title="Drag to resize. Arrow keys adjust width; double-click resets."
      onDoubleClick={()=>save(640)}
      onKeyDown={event=>{
        const step=event.shiftKey?50:20;
        const next=event.key==='ArrowLeft'?width+step:event.key==='ArrowRight'?width-step:event.key==='Home'?360:event.key==='End'?maximum:null;
        if(next!==null){event.preventDefault();save(Math.max(360,Math.min(maximum,next)));}
      }}
      onPointerDown={event=>{if(event.button!==0)return;event.preventDefault();event.currentTarget.focus();event.currentTarget.setPointerCapture(event.pointerId);drag.current={x:event.clientX,width,last:width,selection:document.body.style.userSelect,cursor:document.body.style.cursor};document.body.style.userSelect='none';document.body.style.cursor='col-resize';}}
      onPointerMove={event=>{if(!drag.current)return;const next=Math.max(360,Math.min(maximum,drag.current.width+drag.current.x-event.clientX));drag.current.last=next;setPreferred(next);}}
      onPointerUp={finish} onPointerCancel={restore} />}
    <div className="inspector-content">
      <div className="inspector-heading"><strong>{title}</strong><button aria-label="Close details panel" onClick={dismiss}>×</button></div>
      {children}
    </div>
  </aside>;
}

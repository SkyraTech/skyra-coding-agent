import {useId, useState, useRef} from 'react';
import type {Message} from '../../../packages/client/src/catalog';

/** Local text excerpts only. No inference, HTML rendering or remote content. */
export default function ConversationRail({messages,active,jump,more}:{messages:Message[];active:number|null;jump:(id:number)=>void;more:boolean}) {
  const turns=messages.filter(message=>message.role==='user');
  const [preview,setPreview]=useState<number|null>(null);
  const [dismissed,setDismissed]=useState(false);
  const touch=useRef(false);
  const tooltipId=useId();
  if(!turns.length)return null;
  const selected=turns.find(message=>message.id===preview);
  const show=(id:number)=>{setPreview(id);setDismissed(false);};
  return <nav className="conversation-rail" aria-label="Loaded conversation turns"
    onMouseLeave={()=>setPreview(null)}
    onBlur={event=>{if(!event.currentTarget.contains(event.relatedTarget as Node|null))setPreview(null);}}
    onKeyDown={event=>{touch.current=false;if(event.key==='Escape'){setDismissed(true);event.stopPropagation();}}}>
    <div className="conversation-markers">
      {turns.map((message,index)=><button key={message.id} type="button"
        className="conversation-marker" aria-label={`Go to request: ${message.content.replace(/\s+/g,' ').trim().slice(0,100) || `Turn ${index+1}`}`}
        aria-current={active===message.id?'location':undefined}
        aria-describedby={preview===message.id&&!dismissed?tooltipId:undefined}
        onMouseEnter={()=>show(message.id)} onFocus={()=>show(message.id)}
        onPointerDown={event=>{touch.current=event.pointerType==='touch'&&preview!==message.id;}}
        onClick={()=>{if(touch.current){touch.current=false;show(message.id);return;}jump(message.id);setPreview(null);}}><span aria-hidden="true" /></button>)}
    </div>
    {selected&&!dismissed&&<div className="conversation-preview" role="tooltip" id={tooltipId}>
      <strong>Request preview</strong>
      <p>{selected.content.replace(/\s+/g,' ').trim().slice(0,240)}{selected.content.replace(/\s+/g,' ').trim().length>240?'…':''}</p>
      <small>{more?'Loaded history · scroll up to retrieve earlier turns':'Click a marker to jump to its request'}</small>
    </div>}
  </nav>;
}

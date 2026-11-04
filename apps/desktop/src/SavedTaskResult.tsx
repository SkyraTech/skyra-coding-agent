import {useEffect,useRef,useState} from 'react';
import useTaskEvidence from './useTaskEvidence';
import {ResultContent} from './TaskResult';
import type {EvidenceSection} from './OutcomeSummary';

function LoadedResult({id,project,session,open,layout}:{id:string;project:string;session:string;open:(id:string,section:EvidenceSection)=>void;layout:()=>void}) {
  const review=useTaskEvidence(id,project,session,undefined,true);
  if(review.data&&!['completed','cancelled','failed','blocked','budget_limited'].includes(review.data.task.state))return null;
  return <ResultContent review={review} historical open={section=>open(id,section)} layout={layout}/>;
}

/** References never supply content or authority. Read verified evidence only near the viewport. */
export default function SavedTaskResult(props:{id:string;project:string;session:string;open:(id:string,section:EvidenceSection)=>void;layout:()=>void}) {
  const anchor=useRef<HTMLDivElement>(null);
  const [visible,setVisible]=useState(false);
  useEffect(()=>{
    const element=anchor.current;if(!element)return;
    if(typeof IntersectionObserver==='undefined'){setVisible(true);return;}
    const observer=new IntersectionObserver(entries=>{
      if(entries.some(entry=>entry.isIntersecting)){setVisible(true);observer.disconnect();}
    },{root:element.closest('.conversation-scroll'),rootMargin:'200px 0px'});
    observer.observe(element);return()=>observer.disconnect();
  },[]);
  return <div ref={anchor} className="saved-result-anchor" data-result-task={props.id}>
    {visible&&<LoadedResult {...props}/>}
  </div>;
}

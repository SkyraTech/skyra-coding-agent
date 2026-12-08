import {useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import type {Connection} from '../../../packages/client/src/catalog';
import {ModelClient,ranked,observedProbeMs,type Model} from '../../../packages/client/src/models';
import {ModelBindingClient,type ModelBinding} from '../../../packages/client/src/modelBindings';
import {useModelVisibility} from './modelVisibilityStore';
import {transport} from './transport';

export type ModelChoice={value:string;code:string;label:string;provider:string;connectionId?:string;model?:Model;autoProvider?:string};
export function modelLabel(code:string){
  const names:Record<string,string>={'openai/gpt-oss-120b':'GPT-OSS 120B','openai/gpt-oss-20b':'GPT-OSS 20B','gemini-3.5-flash-lite':'Gemini 3.5 Flash-Lite',
    'nvidia/nemotron-3-ultra-550b-a55b':'Nemotron 3 Ultra 550B','nvidia/nemotron-3-super-120b-a12b':'Nemotron 3 Super 120B',
    'nvidia/nemotron-3.5-lightning-30b-a3b':'Nemotron 3.5 Lightning 30B','deepseek-ai/deepseek-v4.1-flash':'DeepSeek V4.1 Flash',
    'moonshotai/kimi-k2.6':'Kimi K2.6','z-ai/glm-5.3':'GLM 5.3','z-ai/glm-5.3-flash':'GLM 5.3 Flash'};
  return names[code]||code.replace(/^openai\//,'');
}

/** Model preference is independent of authority to read source, execute or spend. */
export default function ModelPicker({project,session,connections,bindings,connection,approved,disabled,changed}:{
  project:string;session:string;connections:Connection[];bindings:{binding:string;model:string}[];
  connection:string;approved?:string;disabled:boolean;changed:(choice:ModelChoice|null,explicit:boolean)=>void;
}){
  const [models,setModels]=useState<Model[]>([]),[loaded,setLoaded]=useState(false),[open,setOpen]=useState(false);
  const [modelBindings,setModelBindings]=useState<ModelBinding[]>([]),[catalogueError,setCatalogueError]=useState(false);
  const [autoProvider,setAutoProvider]=useState<string>();
  const visibility=useModelVisibility();
  const key=`skyra.code.model-preference.v1.${project}.${session}`;
  const [value,setValue]=useState<string|null>(()=>{try{return localStorage.getItem(key);}catch{return null;}});
  const trigger=useRef<HTMLButtonElement>(null),root=useRef<HTMLDivElement>(null),menu=useRef<HTMLDivElement>(null);
  const id=useId(),notify=useRef(changed);notify.current=changed;
  useEffect(()=>{let active=true;void Promise.all([new ModelClient(transport).list(),new ModelBindingClient(transport).options(project).catch(()=>undefined)]).then(([rows,registered])=>{if(active){setModels(rows);setModelBindings(registered?.bindings||[]);setAutoProvider(registered?.autoProvider);}}).catch(()=>{if(active)setCatalogueError(true);}).finally(()=>{if(active)setLoaded(true);});return()=>{active=false;};},[project]);
  const choices:ModelChoice[]=!loaded||catalogueError||visibility.error?[]:connections.flatMap(c=>{
    const code=bindings.find(b=>b.binding===c.template.provider)?.model||c.template.provider;
    const registered=modelBindings.find(b=>b.runtime_provider===c.template.provider);
    const matches=models.filter(m=>m.model_code===code);
    const model=registered?models.find(m=>m.model_id===registered.model_id):matches.length===1?matches[0]:undefined;
    if(c.template.provider.startsWith('catalogue_')&&!model)return [];
    if(!visibility.shown(model?.model_id||'legacy:'+code))return [];
    return [{value:c.id,code,label:modelLabel(code),provider:model?.provider_name||'Project model',connectionId:c.id,model}];
  });
  if(!catalogueError&&!visibility.error)for(const model of ranked(models,'probe'))if(visibility.shown(model.model_id)&&!choices.some(c=>c.model?.model_id===model.model_id))choices.push({value:'catalogue:'+model.model_id,code:model.model_code,label:modelLabel(model.model_code),provider:model.provider_name,model});
  if(loaded&&autoProvider)choices.unshift({value:'auto',code:'Auto',label:'Auto',provider:'Approved project models',autoProvider});
  const effective=value===null||(value==='auto'&&!autoProvider)?(choices.find(c=>c.autoProvider)||choices.find(c=>c.value===connection)||choices.find(c=>c.model&&observedProbeMs(c.model)!==null))?.value||'':value;
  const selected=choices.find(c=>c.value===effective)||null;
  const signature=JSON.stringify(choices.map(c=>[c.value,c.code,c.connectionId,c.autoProvider]));
  useEffect(()=>{if(loaded&&value===null&&selected){setValue(selected.value);try{localStorage.setItem(key,selected.value);}catch{/* Layout preference only. */}}},[loaded,value,effective]);
  useEffect(()=>{if(approved){setValue(approved);try{localStorage.setItem(key,approved);}catch{/* Non-authoritative preference. */}}},[approved]);
  useEffect(()=>{notify.current(selected,false);},[effective,signature]);
  useEffect(()=>{if(!open)return;const outside=(e:PointerEvent)=>{if(!root.current?.contains(e.target as Node))setOpen(false);};document.addEventListener('pointerdown',outside);return()=>document.removeEventListener('pointerdown',outside);},[open]);
  useEffect(()=>{if(disabled)setOpen(false);},[disabled]);
  useLayoutEffect(()=>{if(open)(menu.current?.querySelector<HTMLElement>('[aria-selected="true"]')||menu.current?.querySelector<HTMLElement>('[role="option"]'))?.focus();},[open]);
  const close=()=>{setOpen(false);trigger.current?.focus();};
  const choose=(choice:ModelChoice)=>{
    setValue(choice.value);try{localStorage.setItem(key,choice.value);}catch{/* Preference never grants authority. */}
    notify.current(choice,true);close();
  };
  return <div className="model-picker" ref={root}>
    <button type="button" className="model-trigger" ref={trigger} aria-label={`Select model: ${selected?.label||(loaded?'No model selected':'Loading')}`} aria-haspopup="listbox" aria-expanded={open} aria-controls={id}
      data-value={selected?.value||''} data-model={selected?.code||''} disabled={disabled||!loaded}
      onClick={()=>setOpen(!open)} onKeyDown={e=>{if(['ArrowDown','ArrowUp'].includes(e.key)){e.preventDefault();setOpen(true);}}}>
      <span>{selected?.label||(loaded?'Select model':'Loading models…')}</span><span aria-hidden="true" className="model-chevron">⌄</span>
    </button>
    {open&&<div id={id} ref={menu} className="model-menu" role="listbox" aria-label="Available models" onKeyDown={e=>{
      if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close();return;}
      if(e.key==='Tab'){setOpen(false);trigger.current?.focus();return;}
      const nodes=Array.from(menu.current?.querySelectorAll<HTMLElement>('[role="option"]')||[]),index=nodes.indexOf(document.activeElement as HTMLElement);
      if(['ArrowDown','ArrowUp','Home','End'].includes(e.key)&&nodes.length){e.preventDefault();nodes[e.key==='Home'?0:e.key==='End'?nodes.length-1:(index+(e.key==='ArrowDown'?1:-1)+nodes.length)%nodes.length].focus();}
    }}>
      {choices.map(choice=><button key={choice.value} type="button" role="option" aria-selected={choice.value===effective} tabIndex={choice.value===effective?0:-1}
        data-value={choice.value} data-model={choice.code} onClick={()=>choose(choice)}>
        <span><strong>{choice.label}</strong><small>{choice.provider}</small></span><span aria-hidden="true">{choice.value===effective?'✓':''}</span>
      </button>)}
      {!choices.length&&<p>{visibility.error?'Model visibility needs recovery in Settings.':catalogueError?'Model catalogue unavailable. Reload the app to try again.':'No visible models. Enable models in Settings.'}</p>}
    </div>}
  </div>;
}

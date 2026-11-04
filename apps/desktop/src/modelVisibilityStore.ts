import {useEffect,useState} from 'react';
const key='skyra.code.model-visibility.v1',eventName='skyra:model-visibility';
export type Visibility=Record<string,boolean>;
export function decodeVisibility(raw:string|null):Visibility{
  if(raw===null)return {};
  if(raw.length>200_000)throw new Error('Model visibility preferences are too large.');
  const value=JSON.parse(raw);
  if(!value||value.version!==1||!value.overrides||typeof value.overrides!=='object'||Array.isArray(value.overrides)||Object.keys(value).sort().join(',')!=='overrides,version')throw new Error('Model visibility preferences need recovery.');
  const entries=Object.entries(value.overrides);
  if(entries.length>4000||entries.some(([id,shown])=>! /^(?:[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}|legacy:[A-Za-z0-9._/-]{1,160})$/.test(id)||typeof shown!=='boolean'))throw new Error('Model visibility preferences need recovery.');
  return Object.fromEntries(entries) as Visibility;
}
export function useModelVisibility(){
  const read=()=>{try{return {overrides:decodeVisibility(localStorage.getItem(key)),error:''};}catch{return {overrides:{} as Visibility,error:'Saved model visibility could not be read. Restore the defaults to recover.'};}};
  const [state,setState]=useState(read);
  useEffect(()=>{
    const local=()=>setState(read()),external=(event:StorageEvent)=>{if(event.key===key||event.key===null)local();};
    addEventListener(eventName,local);addEventListener('storage',external);
    return()=>{removeEventListener(eventName,local);removeEventListener('storage',external);};
  },[]);
  const update=(changes:Visibility,reset=false)=>{
    try{
      const overrides=reset?changes:{...decodeVisibility(localStorage.getItem(key)),...changes};
      const raw=JSON.stringify({version:1,overrides});decodeVisibility(raw);
      localStorage.setItem(key,raw);dispatchEvent(new Event(eventName));setState({overrides,error:''});
    }catch{setState(current=>({...current,error:'Model visibility could not be saved. Your previous preferences were preserved.'}));}
  };
  return {...state,update,shown:(id:string)=>!state.error&&state.overrides[id]!==false};
}

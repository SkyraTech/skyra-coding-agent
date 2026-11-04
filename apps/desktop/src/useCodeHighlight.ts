import {useEffect,useState} from 'react';
import {sourceLanguage,canHighlight,type HighlightedSource} from './syntaxTokens';
type Result={before:HighlightedSource|null;after:HighlightedSource|null};
export default function useCodeHighlight(path:string,before:string,after:string){
  const [state,setState]=useState<{path:string;before:string;after:string;result:Result}|null>(null);
  useEffect(()=>{
    if(!sourceLanguage(path)||(!canHighlight(before)&&!canHighlight(after)))return;
    let worker:Worker|undefined,live=true;
    const timer=setTimeout(()=>{live=false;worker?.terminate();},1500);
    try{
      worker=new Worker(new URL('./syntax.worker.ts',import.meta.url),{type:'module'});
      worker.onmessage=(event:MessageEvent<Result>)=>{if(live)setState({path,before,after,result:event.data});clearTimeout(timer);worker?.terminate();};
      worker.onerror=()=>{clearTimeout(timer);worker?.terminate();};
      worker.postMessage({path,before,after});
    }catch{clearTimeout(timer);worker?.terminate();}
    return()=>{live=false;clearTimeout(timer);worker?.terminate();};
  },[path,before,after]);
  return state?.path===path&&state.before===before&&state.after===after?state.result:null;
}

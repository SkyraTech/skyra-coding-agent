import {useCallback,useEffect,useRef,useState} from 'react';
import type {Message} from '../../../packages/client/src/catalog.ts';
import {responseHistory,type ResponseState} from './responseHistory';
import {transport} from './transport';

/** Cache immutable terminal records within this transcript; never mutate canonical history. */
export function useResponseHistory(project:string,session:string,messages:Message[]){
 const key=project+':'+session;
 const [revision,setRevision]=useState(0);
 const cache=useRef<{key:string;rows:Map<number,ResponseState|null>}>({key:'',rows:new Map()});
 const [view,setView]=useState<{key:string;rows:Map<number,ResponseState>}>({key:'',rows:new Map()});
 useEffect(()=>{
  if(!project||!session)return;
  if(cache.current.key!==key)cache.current={key,rows:new Map()};
  const saved=cache.current;let live=true;
  const ids=messages.filter(row=>row.role==='user').map(row=>row.id);
  const wanted=ids.filter(id=>!saved.rows.has(id)||['planned','generating'].includes(saved.rows.get(id)?.state||''));
  async function load(){
   try{
    for(let offset=0;offset<wanted.length;offset+=60){
     const batch=wanted.slice(offset,offset+60),rows=await responseHistory(transport,{project,session},batch);if(!live)return;
     for(const id of batch)saved.rows.set(id,null);
     for(const row of rows)saved.rows.set(row.message_id,row);
    }
    if(live)setView({key,rows:new Map(ids.flatMap(id=>{const row=saved.rows.get(id);return row?[[id,row] as [number,ResponseState]]:[];}))});
   }catch{/* Keep known terminal evidence; connection status owns temporary network feedback. */}
  }
  void load();return()=>{live=false;};
 },[project,session,messages,revision]);
 const refresh=useCallback((id:number)=>{if(cache.current.key===key){cache.current.rows.delete(id);setRevision(value=>value+1);}},[key]);
 return {rows:view.key===key?view.rows:new Map<number,ResponseState>(),refresh};
}

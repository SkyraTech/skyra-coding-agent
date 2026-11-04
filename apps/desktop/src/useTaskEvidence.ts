import {useCallback,useEffect,useRef,useState} from 'react';
import {TaskEvidenceClient,EvidenceChanged,type TaskEvidence} from '../../../packages/client/src/taskOutcome.ts';
import type {CodingTask} from '../../../packages/client/src/tasks.ts';
import {transport} from './transport';
import {savedEvidenceReads} from './evidenceReadQueue';
const client=new TaskEvidenceClient({get:path=>transport.get(path)});
export default function useTaskEvidence(id:string,project:string,session:string,expected?:CodingTask,background=false) {
  const key=JSON.stringify([id,project,session,expected?.state,expected?.phase,expected?.proposal_id,expected?.run_id,expected?.control,expected?.calls,expected?.steps,expected?.connection_id]);
  const generation=useRef(0);
  const pendingRead=useRef<AbortController|null>(null);
  const [state,setState]=useState<{key:string;data:TaskEvidence|null;loading:boolean;error:string}>({key:'',data:null,loading:true,error:''});
  const refresh=useCallback(async()=>{
    const ticket=++generation.current;
    pendingRead.current?.abort();const controller=new AbortController();pendingRead.current=controller;
    setState({key,data:null,loading:true,error:''});
    try {
      const read=()=>client.read(id,project,session,expected);
      const data=await (background?savedEvidenceReads.run(read,controller.signal):read());
      if(ticket===generation.current)setState({key,data,loading:false,error:''});
    } catch(error) {
      if(ticket===generation.current)setState({key,data:null,loading:false,error:error instanceof EvidenceChanged?error.message:'Task records could not be verified in the selected project and chat.'});
    }
  },[key,background]);
  useEffect(()=>{void refresh();return()=>{generation.current++;pendingRead.current?.abort();};},[refresh]);
  return {...(state.key===key?state:{key,data:null,loading:true,error:''}),refresh};
}

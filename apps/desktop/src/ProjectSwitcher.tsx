import {useEffect,useState} from 'react';
import type {Project} from '../../../packages/client/src/catalog.ts';
import * as catalog from '../../../packages/client/src/catalog.ts';
import {transport} from './transport';
import Modal from './Modal';

export default function ProjectSwitcher({projects,project,busy,select,openFolder}:{projects:Project[];project:string;busy:boolean;select:(id:string)=>void;openFolder:()=>void}){
 const [open,setOpen]=useState(false),[search,setSearch]=useState('');
 const [loadedProjects,setLoadedProjects]=useState<Project[]>(projects);

 useEffect(()=>{
  setLoadedProjects(projects);
 },[projects]);

 useEffect(()=>{
  if(open){
   transport.get('/v1/projects').then((res:any)=>{
    const p = catalog.projects(res);
    if(p && p.length > 0) setLoadedProjects(p);
   }).catch(()=>{});
  }
 },[open]);

 useEffect(()=>{
  (window as any).__SELECT_PROJECT__ = (id:string)=>{
   select(id);
   setOpen(false);
  };
  return ()=>{ delete (window as any).__SELECT_PROJECT__; };
 },[select]);

 useEffect(()=>{
  const shortcut=(event:KeyboardEvent)=>{
   if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='k'){
    event.preventDefault();
    if(document.querySelector('dialog[open], [role="dialog"]'))return;
    setSearch('');
    setOpen(true);
   }
  };
  window.addEventListener('keydown',shortcut);
  return()=>window.removeEventListener('keydown',shortcut);
 },[]);

 const effectiveList = loadedProjects.length > 0 ? loadedProjects : projects;
 const current=effectiveList.find(row=>row.id===project),matches=effectiveList.filter(row=>row.name.toLocaleLowerCase().includes(search.toLocaleLowerCase()));

 return <>
  <button className="project-switcher" aria-label="Switch project" aria-haspopup="dialog" aria-expanded={open} disabled={busy} onClick={()=>{setSearch('');setOpen(true);}}>
   <span aria-hidden="true">◇</span><span>{current?.name||'Choose a project'}</span><kbd>Ctrl K</kbd>
  </button>
  {open&&<Modal titleId="project-switcher-title" close={()=>setOpen(false)}>
   <header>
    <h2 id="project-switcher-title">Switch project</h2>
    <button aria-label="Close project chooser" onClick={()=>setOpen(false)}>✕</button>
   </header>
   <button className="open-folder" onClick={()=>{setOpen(false);openFolder();}}>＋ Browse for a project folder…</button>
   <label className="search"><input autoFocus data-initial-focus aria-label="Find project" placeholder="Find a project" maxLength={256} value={search} onChange={event=>setSearch(event.target.value)}/></label>
   <nav className="project-choices" aria-label="Projects">
    {matches.map(row=><button key={row.id} className={`project-item ${row.id===project?'selected':''}`} aria-current={row.id===project?'page':undefined} disabled={busy} onClick={()=>{select(row.id);setOpen(false);}}><span aria-hidden="true">◇</span><span>{row.name}</span>{row.id===project&&<small>Current</small>}</button>)}
   </nav>
   {!matches.length&&<p className="muted">No matching projects. Browse for a project folder to open another project.</p>}
  </Modal>}
 </>;
}

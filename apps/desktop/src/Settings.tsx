import { useRef,useState,type ReactNode } from "react";
import Modal from "./Modal";
import codeNotices from '../THIRD_PARTY_CODE.txt?raw';

/** Native dialog owns focus trapping, Escape and restoration to its launcher. */
export default function Settings({close,appearance,models,providers,project,initialSection='appearance'}:{close:()=>void;appearance:ReactNode;models:ReactNode;providers:ReactNode;project:ReactNode;initialSection?:'appearance'|'models'|'project'}) {
  const [active,setActive]=useState<string>(initialSection);
  const content=useRef<HTMLDivElement>(null);
  const sections=[
    {id:'appearance',label:'Appearance',icon:'◐',description:'Choose the theme for your workspace.',body:appearance},
    {id:'models',label:'AI Models',icon:'◇',description:'Configure cloud & local AI providers, session keys, and authorization.',body:models},
    {id:'providers',label:'Providers & keys',icon:'⌘',description:'Manage provider connections and protected key status.',body:providers},
    {id:'project',label:'Project access',icon:'▣',description:'Review the selected folder, runtime and execution permissions.',body:project},
    {id:'about',label:'About',icon:'ⓘ',description:'Skyra Code by Skyra Tech.',body:<><div className="settings-about"><span className="brand-mark" aria-hidden="true">&lt;/&gt;</span><div><h3>Skyra Code</h3><p>Built by Skyra Tech</p></div></div><details className="dependency-notices"><summary>Code highlighting licenses</summary><pre>{codeNotices}</pre></details></>},
  ];
  const select=(id:string)=>{setActive(id);content.current?.scrollTo({top:0});};
  return (
    <Modal titleId="settings-title" close={close} className="preferences-dialog">
      <header className="preferences-header">
        <div>
          <h2 id="settings-title">Settings</h2>
        </div>
        <button autoFocus onClick={close} aria-label="Close settings">
          ✕
        </button>
      </header>
      <div className="preferences-layout">
        <nav className="preferences-nav" aria-label="Settings categories" role="tablist" aria-orientation="vertical" onKeyDown={event=>{
          const index=sections.findIndex(section=>section.id===active);
          const next=event.key==='ArrowDown'?(index+1)%sections.length:event.key==='ArrowUp'?(index+sections.length-1)%sections.length:event.key==='Home'?0:event.key==='End'?sections.length-1:null;
          if(next!==null){event.preventDefault();select(sections[next].id);event.currentTarget.querySelector<HTMLButtonElement>(`#settings-tab-${sections[next].id}`)?.focus();}
        }}>{sections.map(section=><button type="button" key={section.id} id={`settings-tab-${section.id}`} role="tab" aria-selected={active===section.id} aria-controls={`settings-panel-${section.id}`} tabIndex={active===section.id?0:-1} onClick={()=>select(section.id)}><span aria-hidden="true">{section.icon}</span>{section.label}</button>)}<div className="preferences-brand">SKYRA CODE<br/><small>Skyra Tech</small></div></nav>
        <div className="preferences-content" ref={content}>{sections.map(section=><section key={section.id} id={`settings-panel-${section.id}`} role="tabpanel" aria-labelledby={`settings-tab-${section.id}`} hidden={active!==section.id} tabIndex={0}><div className="preferences-page-heading"><h3>{section.label}</h3><p>{section.description}</p></div>{section.body}</section>)}</div>
      </div>
    </Modal>
  );
}

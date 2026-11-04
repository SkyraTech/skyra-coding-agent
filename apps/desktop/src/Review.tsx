import { useEffect, useRef, useState } from "react";
import { proposalReview, type ProposalReview } from "../../../packages/client/src/proposal.ts";
import FileDiff,{type DiffPreferences} from "./FileDiff";
import Modal from "./Modal";
import type { CodingTask } from "../../../packages/client/src/tasks.ts";
import { transport } from "./transport";
import RequestChanges from './RequestChanges';
export default function Review({
  task,
  changed,
  readOnly = false,
  verifiedProposal,
  initialPath,
  attemptView=false,
}: {
  task: CodingTask;
  changed: () => Promise<void>;
  readOnly?: boolean;
  verifiedProposal?:ProposalReview;
  initialPath?:string;
  attemptView?:boolean;
}) {
  const [selectedPath, setSelectedPath] = useState(initialPath||""), [expanded, setExpanded] = useState(false),[filter,setFilter]=useState('');
  const codePane=useRef<HTMLDivElement>(null);
  const [preferences,setPreferences]=useState<DiffPreferences>(()=>{try{const p=JSON.parse(localStorage.getItem('skyra.code.diff-view.v1')||'null');if(p&&['unified','split','files'].includes(p.mode)&&typeof p.all==='boolean')return p;}catch{}return {mode:'unified',all:false};});
  const updatePreferences=(value:DiffPreferences)=>{setPreferences(value);try{localStorage.setItem('skyra.code.diff-view.v1',JSON.stringify(value));}catch{/* Layout preference only. */}};
  const [proposal, setProposal] = useState<ProposalReview | null>(null),
    [reviewed, setReviewed] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const [earlier,setEarlier]=useState<{id:string;value:ProposalReview}|null>(null);
  const [correctionPending,setCorrectionPending]=useState(false);
  const attemptGeneration=useRef(0);
  useEffect(() => {
    let live = true;
    attemptGeneration.current++;
    setProposal(null);
    setReviewed(false);
    setSelectedPath(initialPath||"");
    setFilter('');
    setExpanded(false);
    setError("");
    setEarlier(null);
    if(readOnly&&verifiedProposal){setProposal(verifiedProposal);return ()=>{live=false;attemptGeneration.current++;};}
    if (task.proposal_id)
      void transport
        .get(`/v1/repair-proposals/${task.proposal_id}`)
        .then((raw) => {
          const decoded=proposalReview(raw,task.proposal_id!,task.project_id);
          if(live)setProposal(decoded);
        })
        .catch((e) => {
          if (live)
            setError(
              e instanceof Error ? e.message : "Unable to load proposal",
            );
        });
    return () => {
      live = false;
      attemptGeneration.current++;
    };
  }, [task.proposal_id, task.task_id, task.project_id, task.state, task.phase, verifiedProposal, initialPath]);
  const files=proposal?.files || [];
  const visibleFiles=files.filter(file=>file.path.toLowerCase().includes(filter.toLowerCase()));
  const activeFile=visibleFiles.find(file=>file.path===selectedPath) || visibleFiles[0];
  const fileIndex=activeFile?visibleFiles.indexOf(activeFile):-1;
  const selectOffset=(offset:number)=>{const file=visibleFiles[fileIndex+offset];if(file){setSelectedPath(file.path);queueMicrotask(()=>codePane.current?.focus({preventScroll:true}));}};
  const fileReview=<div className="file-review-surface" onKeyDown={event=>{if(event.altKey&&!event.ctrlKey&&!event.metaKey&&!event.shiftKey&&['ArrowUp','ArrowDown'].includes(event.key)&&!(event.target instanceof HTMLInputElement||event.target instanceof HTMLTextAreaElement)){event.preventDefault();selectOffset(event.key==='ArrowUp'?-1:1);}}}><div className="file-review-layout">
    <div className="review-file-sidebar">
      <label className="sr-only" htmlFor={expanded?'expanded-file-filter':'file-filter'}>Filter changed files</label>
      <input id={expanded?'expanded-file-filter':'file-filter'} className="file-filter" type="search" placeholder="Find a file…" value={filter} onChange={event=>setFilter(event.target.value)} />
      <nav className="changed-files" aria-label="Changed files">
        {visibleFiles.map(file=><button key={file.path} aria-label={`${file.kind==='added'?'Added':'Modified'} ${file.path}`} title={file.path} aria-current={activeFile?.path===file.path?'true':undefined} onClick={()=>setSelectedPath(file.path)}>
          <span className="file-kind">{file.kind==='added'?'A':'M'}</span><span className="file-path-label"><strong>{file.path.split('/').at(-1)}</strong><small>{file.path.includes('/')?file.path.slice(0,file.path.lastIndexOf('/')):''}</small></span>
        </button>)}
      </nav>
      {!visibleFiles.length&&<p className="muted file-empty">No matching files.</p>}
    </div>
    <div className="review-code-pane" ref={codePane} tabIndex={-1}>{activeFile?<><div className="file-navigation" role="group" aria-label="File navigation"><span>{fileIndex+1} of {visibleFiles.length}{filter?' matching files':' files'}</span><button type="button" aria-label="Previous changed file" aria-keyshortcuts="Alt+ArrowUp" title="Previous file (Alt+↑)" disabled={fileIndex<=0} onClick={()=>selectOffset(-1)}>↑</button><button type="button" aria-label="Next changed file" aria-keyshortcuts="Alt+ArrowDown" title="Next file (Alt+↓)" disabled={fileIndex>=visibleFiles.length-1} onClick={()=>selectOffset(1)}>↓</button></div><FileDiff key={activeFile.path} file={activeFile} preferences={preferences} onPreferences={updatePreferences}/></>:<p className="muted">Clear the filter to review this change set.</p>}</div>
  </div></div>;
  if(earlier)return <section aria-label="Earlier proposal review"><button onClick={()=>setEarlier(null)}>← Return to current proposal</button><p className="muted">Earlier proposal · read only. This view does not accept or apply changes.</p><Review task={{...task,proposal_id:earlier.id,run_id:null}} changed={changed} readOnly attemptView verifiedProposal={earlier.value}/></section>;
  return (
    <section className="review-pane">
      {!readOnly&&<div className="section-caption">REVIEW CHANGES</div>}
      {error && <p role="alert">{error}</p>}
      {!proposal && !error && <p>Loading the exact proposal…</p>}
      {proposal && (
        <>
          <div className="review-summary"><span>{files.length} {files.length===1?'file':'files'} in this change set</span><button onClick={()=>setExpanded(true)}>Expand file review</button></div>
          <details className="review-description"><summary>Change summary</summary><p>{proposal.summary}</p></details>
          {!expanded&&fileReview}
          {expanded&&<Modal titleId="expanded-review-title" className="file-review-dialog" close={()=>setExpanded(false)}>
            <header><h2 id="expanded-review-title">File change review</h2><button aria-label="Close file review" onClick={()=>setExpanded(false)}>✕</button></header>
            {fileReview}
          </Modal>}
          <details className="proposal-receipts"><summary>Proposal identity and review receipts</summary>
            <dl><dt>Proposal</dt><dd><code>{task.proposal_id}</code></dd><dt>Context SHA-256</dt><dd><code>{proposal.context_sha256}</code></dd><dt>Response SHA-256</dt><dd><code>{proposal.response_sha256}</code></dd></dl>
          </details>
          {!attemptView&&<RequestChanges task={task} proposal={proposal} changed={changed} readOnly={readOnly} onPendingChange={setCorrectionPending} chooseAttempt={id=>{const ticket=++attemptGeneration.current;void transport.get(`/v1/repair-proposals/${id}`).then(raw=>{if(ticket!==attemptGeneration.current)return;const value=proposalReview(raw,id,task.project_id);if(!value)throw new Error();setEarlier({id,value});}).catch(()=>{if(ticket===attemptGeneration.current)setError('The earlier proposal could not be verified. Refresh task details.');});}}/>}
          {task.state === "waiting_review" && !readOnly && (
            <>
              {filter&&<p className="review-scope-note">Approval covers all {files.length} files in the proposal.</p>}
              <label className="review-check">
                <input
                  type="checkbox"
                  checked={reviewed}
                  disabled={busy||correctionPending}
                  onChange={(e) => setReviewed(e.target.checked)}
                />
                I reviewed the proposed changes
              </label>
              <button
                className="primary"
                disabled={!reviewed || busy || correctionPending}
                onClick={async () => {
                  setBusy(true);
                  setError("");
                  try {
                    await transport.post(
                      `/v1/build-jobs/${task.task_id}/accept-proposal`,
                      {
                        context_sha256: proposal.context_sha256,
                        response_sha256: proposal.response_sha256,
                      },
                    );
                    await changed();
                  } catch (e) {
                    setError(
                      e instanceof Error
                        ? e.message
                        : "Review outcome uncertain; refresh task status.",
                    );
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                Accept proposal and run protected tests
              </button>
            </>
          )}
        </>
      )}
    </section>
  );
}

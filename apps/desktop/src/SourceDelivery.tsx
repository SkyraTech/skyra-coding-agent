import { useEffect, useRef, useState } from "react";
import { SourceDeliveryClient, type DeliveryReview, type DeliveryReceipt } from "../../../packages/client/src/delivery.ts";
import type { CodingTask } from "../../../packages/client/src/tasks.ts";
import { transport } from "./transport";
const client = new SourceDeliveryClient(transport);
type Intent = { target: string; sha256: string; request_id: string };
function saved(key: string): Intent | null {
  const raw = localStorage.getItem(key);
  if (!raw) return null;
  if (raw.length > 2048) throw new Error("Delivery recovery record is invalid; retained for inspection.");
  const v = JSON.parse(raw);
  if (!v || typeof v.target !== "string" || !v.target || v.target.length > 256 ||
      typeof v.sha256 !== "string" || !/^[a-f0-9]{64}$/.test(v.sha256) ||
      typeof v.request_id !== "string" || !/^[a-f0-9-]{36}$/.test(v.request_id))
    throw new Error("Delivery recovery record is invalid; retained for inspection.");
  return {target:v.target,sha256:v.sha256,request_id:v.request_id};
}
export default function SourceDelivery({task, changed}: {task: CodingTask; changed: () => Promise<void>}) {
  const gate = useRef(false);
  const key = `skyra-code.delivery.v1.${task.project_id}.${task.task_id}`;
  const [options,setOptions] = useState<Awaited<ReturnType<typeof client.options>> | null>(null);
  const [target,setTarget] = useState("");
  const [review,setReview] = useState<DeliveryReview | null>(null);
  const [intent,setIntent] = useState<Intent | null>(null);
  const [receipt,setReceipt] = useState<DeliveryReceipt | null>(null);
  const [checked,setChecked] = useState(false), [busy,setBusy] = useState(false), [error,setError] = useState("");
  const [corrupt,setCorrupt] = useState(false);
  useEffect(() => {
    let live = true;
    void (async () => {
      const pending = saved(key);
      const data = await client.options(task.task_id);
      const result = pending ? await client.request(task.task_id,pending.request_id) : null;
      if (result && (result.run !== task.run_id || result.target !== pending?.target)) throw new Error("Delivery receipt binding changed");
      if (!live) return;
      setOptions(data); setTarget(pending?.target || data.targets[0] || "");
      setIntent(pending); setReceipt(result);
      if (result) { localStorage.removeItem(key); setIntent(null); }
    })().catch(e => { if(live) {setError(e instanceof Error ? e.message : "Delivery unavailable");
      try { saved(key); } catch {setCorrupt(true);} } });
    return () => {live=false;};
  },[key,task.task_id]);
  const changedRef = useRef(changed);
  changedRef.current = changed;
  const waiting = options?.deliveries.some(d => ["queued","waiting_approval","running","cancellation_requested"].includes(d.state)) || false;
  useEffect(() => {
    if (!waiting) return;
    let live=true;
    let timer: ReturnType<typeof setTimeout>;
    async function observe() {
      try {
        const next = await client.options(task.task_id);
        if(!live)return;
        setOptions(next);
        setReceipt(previous => previous ? next.deliveries.find(d=>d.id===previous.id) || previous : null);
        await changedRef.current();
      } catch(e) {if(live)setError(e instanceof Error ? e.message : "Delivery status unavailable; last snapshot retained.");}
      if(live)timer=setTimeout(observe,3000);
    }
    timer=setTimeout(observe,1500);
    return ()=>{live=false;clearTimeout(timer);};
  },[waiting,task.task_id]);
  async function action(operation: () => Promise<void>) {
    if (gate.current) return;
    gate.current=true;
    setBusy(true); setError("");
    try { await operation(); } catch(e) {setError(e instanceof Error ? e.message : "Delivery unavailable; reconcile the original request.");}
    finally {gate.current=false;setBusy(false);}
  }
  async function received(result: DeliveryReceipt | null) {
    if (result && (result.run !== task.run_id || result.target !== target)) throw new Error("Delivery receipt binding changed");
    if (result) {setReceipt(result); localStorage.removeItem(key); setIntent(null);setReview(null);setChecked(false);}
    setOptions(await client.options(task.task_id));
    await changed();
  }
  const currentReceipt = receipt ? options?.deliveries.find(d => d.id === receipt.id) || receipt : null;
  return <section className="review-pane" aria-label="Source delivery">
    <div className="section-caption">DELIVER TESTED CHANGES</div>
    <p>Review the tested snapshot before writing to your project folder. Delivery does not stage, commit, push or deploy.</p>
    {error && <p role="alert">{error}</p>}
    {!options && !error && <p>Loading delivery targets…</p>}
    {options && !options.targets.length && <p>No source target is registered for this task.</p>}
    {!!options?.targets.length && <>
      <label>Source target<select aria-label="Source delivery target" value={target} disabled={busy || !!intent || corrupt}
        onChange={e=>{setTarget(e.target.value);setReview(null);setChecked(false);}}>
        {options.targets.map(t=><option key={t}>{t}</option>)}
      </select></label>
      <button disabled={busy || !!intent || corrupt} onClick={()=>void action(async()=>{
        setReview(null);setChecked(false);const r=await client.preview(task.task_id,target);
        if(r.project_id!==task.project_id || r.run_id!==task.run_id) throw new Error("Delivery project or run changed");
        setReview(r);
      })}>Review source delivery</button>
    </>}
    {review && <>
      <p>Destination: <code>{review.source_directory}</code></p>
      <p>Permission mode: {review.mode}. {review.grants_source_write ? "Confirmation adds write access to this source resource and invalidates older coding connection approvals." : "Source resource write access is already granted."}</p>
      <p>Source writes use your Windows account. Multi-file delivery is journaled; an interruption can leave partial changes requiring review.</p>
      {review.changes.map(c=><details className="patch" key={c.path} open><summary>{c.path}</summary><pre>{c.patch}</pre></details>)}
      <label className="review-check"><input type="checkbox" checked={checked} disabled={busy} onChange={e=>setChecked(e.target.checked)}/>
        I reviewed the destination, tested changes and source-write permission.</label>
      <button className="primary" disabled={busy || !checked || !!intent || corrupt} onClick={()=>void action(async()=>{
        const next={target:review.target,sha256:review.sha256,request_id:crypto.randomUUID()};
        localStorage.setItem(key,JSON.stringify(next));setIntent(next);
        await received(await client.confirm(task.task_id,next.target,next.sha256,next.request_id));
      })}>Queue reviewed source delivery</button>
    </>}
    {intent && <div role="status">
      <p>Saved delivery request. Reconcile it before creating another.</p>
      <button disabled={busy} onClick={()=>void action(async()=>{await received(await client.request(task.task_id,intent.request_id));})}>Reconcile delivery request</button>
      <button disabled={busy} onClick={()=>void action(async()=>{await received(await client.confirm(task.task_id,intent.target,intent.sha256,intent.request_id));})}>Retry same delivery request</button>
      <button disabled={busy} onClick={()=>void action(async()=>{
        const result=await client.withdraw(task.task_id,intent.request_id);
        if(result) await received(result);
        else {localStorage.removeItem(key);setIntent(null);setReview(null);setChecked(false);}
      })}>Withdraw unadmitted delivery</button>
    </div>}
    {currentReceipt && <p role="status">Delivery {currentReceipt.id.slice(0,8)} · {currentReceipt.state.replaceAll("_"," ")}</p>}
    {options && <>
      <button disabled={busy} onClick={()=>void action(async()=>{const next=await client.options(task.task_id);setOptions(next);setReceipt(previous=>previous ? next.deliveries.find(d=>d.id===previous.id) || previous : null);await changed();})}>Refresh deliveries</button>
      {options.deliveries.map(d=><details key={d.id}><summary>{d.id.slice(0,8)} · {d.state.replaceAll("_"," ")}</summary>
        <p>Target: {d.target}</p><p>Manifest: <code>{d.sha256}</code></p>
        {d.evidence.map(e=><p key={e}>Evidence: {e}</p>)}
        {['failed','interrupted','cancellation_unconfirmed'].includes(d.state) && <p>Inspect the recovery evidence and source files. This task will not be replayed automatically.</p>}
      </details>)}
    </>}
  </section>;
}

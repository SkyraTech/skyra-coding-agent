import { useEffect, useRef, useState } from "react";
import {
  OwnerSetupClient,
  reviewValue,
  type SetupInput,
  type SetupOptions,
  type SetupReview,
} from "../../../packages/client/src/ownerSetup.ts";
import { transport } from "./transport";
import { SELECTED_CONTEXT_FILES } from "../../../packages/client/src/limits.ts";
const client = new OwnerSetupClient(transport);
type Intent = { input: SetupInput; review: SetupReview; requestId: string };

export default function OwnerSetup({
  project,
  close,
  approved,
  initialProvider,
}: {
  project: string;
  close: () => void;
  approved: (id: string) => Promise<void>;
  initialProvider?: string;
}) {
  const [options, setOptions] = useState<SetupOptions | null>(null),
    [resource, setResource] = useState(""),
    [profile, setProfile] = useState(""),
    [provider, setProvider] = useState("");
  const [files, setFiles] = useState<string[]>([]),
    [budget, setBudget] = useState(2);
  const [callsPerTask,setCallsPerTask]=useState(1);
  const [review, setReview] = useState<SetupReview | null>(null),
    [input, setInput] = useState<SetupInput | null>(null),
    [intent, setIntent] = useState<Intent | null>(null);
  const [busy, setBusy] = useState(false),
    [checked, setChecked] = useState(false),
    [error, setError] = useState(""),
    [corrupt, setCorrupt] = useState(false);
  const gate = useRef(false),
    heading = useRef<HTMLHeadingElement>(null);
  const key = "skyra-code.owner-setup.v1:" + project;
  const scope = options?.scopes.find((s) => s.resource === resource),
    selectedProfile = scope?.profiles.find((p) => p.name === profile);
  useEffect(() => {
    let live = true;
    const previous = document.activeElement as HTMLElement | null;
    const background = Array.from(
      document.querySelectorAll<HTMLElement>(".workbench > :not(.modal-shade)"),
    );
    background.forEach((e) => (e.inert = true));
    heading.current?.focus();
    try {
      const raw = localStorage.getItem(key);
      if (raw) {
        const value = JSON.parse(raw) as Intent;
        const stored = reviewValue(value.review);
        if (
          !value.input ||
          stored.plan.project_id !== project ||
          typeof value.requestId !== "string" ||
          !value.requestId ||
          value.requestId.length > 200
        )
          throw new Error("Invalid saved owner approval");
        setIntent(value);
        setInput(value.input);
        setReview(stored);
      }
    } catch {
      setCorrupt(true);
      setError(
        "Saved owner approval is invalid. Review its local journal before creating another connection.",
      );
    }
    void client
      .options(project)
      .then((o) => {
        if (!live) return;
        setOptions(o);
        setResource(o.scopes[0]?.resource || "");
        if(initialProvider&&!o.providers.some(p=>p.name===initialProvider)){
          setProvider('');setError('The selected model binding is unavailable. Check its key/provider status and register a new binding if needed.');
        }else setProvider(initialProvider||o.providers[0]?.name||'');
      })
      .catch((e) => {
        if (live) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      live = false;
      background.forEach((e) => (e.inert = false));
      previous?.focus();
    };
  }, [project, key]);
  useEffect(() => {
    setProfile(scope?.profiles[0]?.name || "");
    setFiles(scope?.files.slice(0, SELECTED_CONTEXT_FILES) || []);
  }, [scope]);
  useEffect(() => {
    if (selectedProfile)
      setFiles((old) => [
        ...new Set([...old, ...selectedProfile.protected_paths]),
      ]);
  }, [selectedProfile]);
  async function action(fn: () => Promise<void>) {
    if (gate.current) return;
    gate.current = true;
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      gate.current = false;
      setBusy(false);
    }
  }
  function invalidate() {
    setReview(null);
    setInput(null);
    setChecked(false);
  }
  const locked = busy || !!intent || corrupt;
  return (
    <div
      className="modal-shade"
      onKeyDown={(e) => {
        if (e.key === "Escape" && !busy) close();
        if (e.key === "Tab") {
          const nodes = Array.from(
            e.currentTarget.querySelectorAll<HTMLElement>(
              "button:not(:disabled),input:not(:disabled),select:not(:disabled)",
            ),
          );
          const first = nodes[0],
            last = nodes.at(-1);
          if (
            e.shiftKey &&
            (document.activeElement === first ||
              document.activeElement === heading.current)
          ) {
            e.preventDefault();
            last?.focus();
          } else if (!e.shiftKey && document.activeElement === last) {
            e.preventDefault();
            first?.focus();
          }
        }
      }}
    >
      <section
        className="workspace-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="owner-heading"
      >
        <div className="section-heading">
          <h2 id="owner-heading" tabIndex={-1} ref={heading}>
            Approve coding connection
          </h2>
          <button
            aria-label="Close coding setup"
            disabled={busy}
            onClick={close}
          >
            ×
          </button>
        </div>
        <p>
          Bind this desktop to an existing host-reviewed workspace. This does
          not change project permissions or start work.
        </p>
        {options && (
          <p>
            Current permissions: <strong>{options.permission_mode}</strong>
          </p>
        )}
        {!options && !error && (
          <p role="status">Loading approved host configuration…</p>
        )}
        {options &&
          (!options.scopes.length ||
            options.permission_mode === "read_only") && (
            <p role="status">
              Host setup required: approve source admission, a protected test
              profile and project permissions first. Selecting a folder alone
              does not enable coding.
            </p>
          )}
        {options &&
          options.scopes.length > 0 &&
          options.permission_mode !== "read_only" &&
          !intent && (
            <>
              <label>
                Approved workspace
                <select
                  aria-label="Approved workspace"
                  value={resource}
                  disabled={locked}
                  onChange={(e) => {
                    setResource(e.target.value);
                    invalidate();
                  }}
                >
                  {options.scopes.map((s) => (
                    <option key={s.resource}>{s.resource}</option>
                  ))}
                </select>
              </label>
              <label>
                Protected test profile
                <select
                  aria-label="Protected test profile"
                  value={profile}
                  disabled={locked}
                  onChange={(e) => {
                    setProfile(e.target.value);
                    invalidate();
                  }}
                >
                  {scope?.profiles.map((p) => (
                    <option key={p.name}>{p.name}</option>
                  ))}
                </select>
              </label>
              <label>
                Online provider
                <select
                  aria-label="Online provider"
                  value={provider}
                  disabled={locked}
                  onChange={(e) => {
                    setProvider(e.target.value);
                    invalidate();
                  }}
                >
                  {options.providers.map((p) => (
                    <option key={p.name} value={p.name}>
                      {p.name} · {p.model}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Total model-call budget
                <input
                  aria-label="Total model-call budget"
                  type="number"
                  min={1}
                  max={64}
                  value={budget}
                  disabled={locked}
                  onChange={(e) => {
                    setBudget(Number(e.target.value));
                    invalidate();
                  }}
                />
              </label>
              <label>Model calls reserved per task
                <input aria-label="Model calls reserved per task" type="number" min={1} max={Math.min(8,budget)} value={callsPerTask} disabled={locked} onChange={e=>{setCallsPerTask(Number(e.target.value));invalidate();}}/>
              </label>
              <p className="muted">One call creates the first proposal. Reserve additional calls here if you want to request corrections within the same task. The full per-task allowance is reserved when a task starts, even if some calls are unused.</p>
              <fieldset disabled={locked}>
                <legend>Selected context · {files.length}/{SELECTED_CONTEXT_FILES} files</legend>
                {scope?.files.map((path) => (
                  <label className="review-check" key={path}>
                    <input
                      type="checkbox"
                      checked={files.includes(path)}
                      disabled={selectedProfile?.protected_paths.includes(path)}
                      onChange={(e) => {
                        setFiles((old) =>
                          e.target.checked
                            ? [...old, path]
                            : old.filter((p) => p !== path),
                        );
                        invalidate();
                      }}
                    />
                    {path}
                    {selectedProfile?.protected_paths.includes(path)
                      ? " · protected"
                      : ""}
                  </label>
                ))}
              </fieldset>
              <button
                disabled={
                  locked ||
                  !profile ||
                  !provider ||
                  !files.length ||
                  files.length > SELECTED_CONTEXT_FILES ||
                  !Number.isInteger(budget) ||
                  budget < 1 ||
                  budget > 64 || !Number.isInteger(callsPerTask) || callsPerTask<1 || callsPerTask>Math.min(8,budget)
                }
                onClick={() =>
                  void action(async () => {
                    const next: SetupInput = {
                      template: {
                        resource,
                        profile,
                        provider,
                        files,
                        max_calls: callsPerTask,
                        max_cycles: callsPerTask,
                        max_steps: 30,
                        duration_seconds: 3600,
                        allow_model_calls: true,
                        mode: "feature",
                        auto_accept: false,
                      },
                      total_calls: budget,
                      expires: Math.floor(Date.now() / 1000) + 3600,
                    };
                    setChecked(false);
                    setReview(null);
                    const result = await client.preview(project, next);
                    setInput(next);
                    setReview(result);
                  })
                }
              >
                Review connection
              </button>
            </>
          )}
        {intent && (
          <p role="status">
            A saved approval needs reconciliation. Recover the existing
            connection before creating another.
            <button
              disabled={busy || corrupt}
              onClick={() =>
                void action(async () => {
                  const result = await client.withdraw(
                    project,
                    intent.requestId,
                  );
                  if (result.connection) {
                    await approved(result.connection.id);
                    localStorage.removeItem(key);
                    close();
                  } else {
                    localStorage.removeItem(key);
                    setIntent(null);
                    setReview(null);
                    setInput(null);
                    setChecked(false);
                  }
                })
              }
            >
              Withdraw unconfirmed approval / recover connection
            </button>
          </p>
        )}
        {review && input && (
          <div className="folder-review">
            <h3>Exact connection scope</h3>
            <p>
              Up to {input.total_calls} model calls in total; one reserved per
              task. Expires {new Date(input.expires * 1000).toLocaleString()}.
              Every proposal requires review.
            </p>
            <details>
              <summary>
                Inspect files, hashes, provider and protected command
              </summary>
              <pre className="setup-plan">
                {JSON.stringify(review.plan, null, 2)}
              </pre>
            </details>
            <label className="review-check">
              <input
                type="checkbox"
                checked={checked}
                disabled={busy || corrupt}
                onChange={(e) => setChecked(e.target.checked)}
              />
              I approve sending the selected source, protected tests,
              diagnostics and project paths to this provider when I start tasks.
            </label>
            <button
              disabled={busy || !checked || corrupt}
              onClick={() =>
                void action(async () => {
                  const next = intent || {
                    input,
                    review,
                    requestId: crypto.randomUUID(),
                  };
                  localStorage.setItem(key, JSON.stringify(next));
                  setIntent(next);
                  const existing = await client.lookup(project, next.requestId);
                  const connection =
                    existing ||
                    (await client.confirm(
                      project,
                      next.input,
                      next.review,
                      next.requestId,
                    ));
                  await approved(connection.id);
                  localStorage.removeItem(key);
                  close();
                })
              }
            >
              {intent
                ? "Recover / confirm original approval"
                : "Approve scoped connection"}
            </button>
          </div>
        )}
        {error && <p role="alert">{error}</p>}
      </section>
    </div>
  );
}

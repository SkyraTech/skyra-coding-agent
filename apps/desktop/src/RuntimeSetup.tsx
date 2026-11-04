import { useEffect, useRef, useState } from "react";
import {
  ActivationClient,
  activationReview,
  type ActivationInput,
  type ActivationReview,
  type ActivationOptions,
  type Activation,
} from "../../../packages/client/src/activation.ts";
import { SourceSetupClient } from "../../../packages/client/src/sourceSetup.ts";
import { transport } from "./transport";
const client = new ActivationClient(transport),
  sources = new SourceSetupClient(transport);
type Intent = {
  input: ActivationInput;
  review: ActivationReview;
  requestId: string;
};
export default function RuntimeSetup({
  project,
  close,
  activated,
}: {
  project: string;
  close: () => void;
  activated: () => Promise<void>;
}) {
  const [options, setOptions] = useState<ActivationOptions | null>(null),
    [preparations, setPreparations] = useState<string[]>([]);
  const [preparation, setPreparation] = useState(""),
    [runtime, setRuntime] = useState(""),
    [worker, setWorker] = useState(""),
    [mode, setMode] = useState<"ask" | "full">("ask"),
    [timeout, setTimeoutSeconds] = useState(60);
  const [review, setReview] = useState<ActivationReview | null>(null),
    [input, setInput] = useState<ActivationInput | null>(null),
    [intent, setIntent] = useState<Intent | null>(null),
    [result, setResult] = useState<Activation | null>(null);
  const [busy, setBusy] = useState(false),
    [checked, setChecked] = useState(false),
    [error, setError] = useState(""),
    [corrupt, setCorrupt] = useState(false);
  const gate = useRef(false),
    heading = useRef<HTMLHeadingElement>(null),
    key = "skyra-code.activation.v1:" + project;
  async function reload() {
    const [o, s] = await Promise.all([
      client.options(project),
      sources.history(project),
    ]);
    return {
      options: o,
      preparations: s
        .filter(
          (v) =>
            v.state === "prepared" &&
            !o.activations.some((a) => a.preparation === v.request_id),
        )
        .map((v) => v.request_id),
    };
  }
  useEffect(() => {
    let live = true;
    const before = document.activeElement as HTMLElement | null;
    const background = Array.from(
      document.querySelectorAll<HTMLElement>(".workbench > :not(.modal-shade)"),
    );
    background.forEach((v) => (v.inert = true));
    heading.current?.focus();
    try {
      const raw = localStorage.getItem(key);
      if (raw) {
        const v = JSON.parse(raw) as Intent;
        const r = activationReview(v.review);
        if (
          !v.input ||
          r.plan.project_id !== project ||
          r.plan.preparation !== v.input.preparation ||
          typeof v.requestId !== "string" ||
          !v.requestId ||
          v.requestId.length > 200
        )
          throw new Error("Invalid activation journal");
        setIntent(v);
        setReview(r);
        setInput(v.input);
      }
    } catch {
      setCorrupt(true);
      setError(
        "Saved runtime activation is invalid. Review its journal before replacing it.",
      );
    }
    void reload()
      .then((v) => {
        if (!live) return;
        setOptions(v.options);
        setPreparations(v.preparations);
        setPreparation(v.preparations[0] || "");
        setRuntime(v.options.runtimes[0]?.id || "");
        setWorker(v.options.workers[0]?.id || "");
      })
      .catch((e) => {
        if (live) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      live = false;
      background.forEach((v) => (v.inert = false));
      before?.focus();
    };
  }, [project, key]);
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
  function changed() {
    setReview(null);
    setInput(null);
    setChecked(false);
    setResult(null);
  }
  async function adopt(value: Activation) {
    setResult(value);
    await activated();
    if (value.active) {
      const v = await reload();
      setOptions(v.options);
      setPreparations(v.preparations);
      setPreparation(v.preparations[0] || "");
      localStorage.removeItem(key);
      setIntent(null);
      setReview(null);
      setInput(null);
    }
  }
  const locked = busy || corrupt || !!intent;
  return (
    <div
      className="modal-shade"
      onKeyDown={(e) => {
        if (e.key === "Escape" && !busy) close();
        if (e.key === "Tab") {
          const nodes = Array.from(
            e.currentTarget.querySelectorAll<HTMLElement>(
              "button:not(:disabled),input:not(:disabled),select:not(:disabled),summary",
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
        aria-labelledby="runtime-heading"
      >
        <div className="section-heading">
          <h2 id="runtime-heading" tabIndex={-1} ref={heading}>
            Activate runtime and tests
          </h2>
          <button
            aria-label="Close runtime activation"
            disabled={busy}
            onClick={close}
          >
            ×
          </button>
        </div>
        <p>
          Choose an existing trusted host runtime and its fixed test preset.
          Activation grants this project's snapshot access to one background
          worker. It starts no job or model call.
        </p>
        {options && !options.available && (
          <p role="status">
            Host setup required: an owner-enabled Windows native runtime and
            scoped worker credential must already be configured.
          </p>
        )}
        {options?.available && !preparations.length && !intent && (
          <p role="status">
            Prepare a fresh source/test snapshot first, or recover a saved
            activation below.
          </p>
        )}
        {options?.available && !!preparations.length && !intent && (
          <>
            <label>
              Prepared snapshot
              <select
                aria-label="Prepared snapshot"
                value={preparation}
                disabled={locked}
                onChange={(e) => {
                  setPreparation(e.target.value);
                  changed();
                }}
              >
                {preparations.map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </select>
            </label>
            <label>
              Trusted runtime
              <select
                aria-label="Trusted runtime"
                value={runtime}
                disabled={locked}
                onChange={(e) => {
                  setRuntime(e.target.value);
                  changed();
                }}
              >
                {options.runtimes.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.kind} · {v.executable}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Background worker
              <select
                aria-label="Background worker"
                value={worker}
                disabled={locked}
                onChange={(e) => {
                  setWorker(e.target.value);
                  changed();
                }}
              >
                {options.workers.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Project execution permissions
              <select
                aria-label="Project execution permissions"
                value={mode}
                disabled={locked}
                onChange={(e) => {
                  setMode(e.target.value as "ask" | "full");
                  changed();
                }}
              >
                <option value="ask">Ask for action approval</option>
                <option value="full">
                  Full access within approved resources
                </option>
              </select>
            </label>
            <label>
              Test timeout in seconds
              <input
                aria-label="Test timeout in seconds"
                type="number"
                min={1}
                max={300}
                value={timeout}
                disabled={locked}
                onChange={(e) => {
                  setTimeoutSeconds(Number(e.target.value));
                  changed();
                }}
              />
            </label>
            <button
              disabled={
                locked ||
                !runtime ||
                !worker ||
                !preparation ||
                !Number.isInteger(timeout) ||
                timeout < 1 ||
                timeout > 300
              }
              onClick={() =>
                void action(async () => {
                  const next: ActivationInput = {
                    preparation,
                    runtime_id: runtime,
                    worker_id: worker,
                    mode,
                    timeout,
                  };
                  setReview(null);
                  setChecked(false);
                  const value = await client.preview(project, next);
                  setInput(next);
                  setReview(value);
                })
              }
            >
              Review runtime activation
            </button>
          </>
        )}
        {intent && (
          <p role="status">
            A saved runtime approval needs reconciliation.
            <button
              disabled={busy || corrupt}
              onClick={() =>
                void action(async () => {
                  const v = await client.withdraw(
                    project,
                    intent.requestId,
                    intent.review,
                  );
                  if (v.activation) await adopt(v.activation);
                  else if (v.withdrawn) {
                    localStorage.removeItem(key);
                    setIntent(null);
                    changed();
                  }
                })
              }
            >
              Withdraw unconfirmed activation / recover existing
            </button>
          </p>
        )}
        {review && input && (
          <div className="folder-review">
            <h3>Exact runtime and permission review</h3>
            <details>
              <summary>
                Inspect command, runtime hash, resources and worker scope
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
              I approve this exact test command running with my Windows account,
              the selected project permissions and the scoped background worker.
              This is trusted native execution, without an OS sandbox.
            </label>
            <button
              disabled={busy || corrupt || !checked}
              onClick={() =>
                void action(async () => {
                  const next = intent || {
                    input,
                    review,
                    requestId: crypto.randomUUID(),
                  };
                  localStorage.setItem(key, JSON.stringify(next));
                  setIntent(next);
                  const old = await client.status(project, next.requestId);
                  await adopt(
                    old ||
                      (await client.confirm(
                        project,
                        next.input,
                        next.review,
                        next.requestId,
                      )),
                  );
                })
              }
            >
              {intent
                ? "Recover / confirm runtime activation"
                : "Approve runtime and permissions"}
            </button>
          </div>
        )}
        {result && (
          <div className="folder-review" role="status">
            <h3>
              {result.active
                ? "Runtime active"
                : "Runtime requires reconciliation"}
            </h3>
            <p>
              Source files remain unchanged. Create a scoped coding connection
              to submit a task. Source promotion is a separate reviewed action.
            </p>
          </div>
        )}
        {!!options?.activations.length && (
          <div className="folder-review">
            <h3>Saved activations</h3>
            {options.activations.map((v) => (
              <button
                key={v.request_id}
                disabled={busy || !!intent}
                onClick={() =>
                  void action(async () => {
                    setResult(await client.status(project, v.request_id));
                  })
                }
              >
                {v.preparation.slice(0, 16)} · {v.request_id.slice(0, 8)}
              </button>
            ))}
          </div>
        )}
        {error && <p role="alert">{error}</p>}
      </section>
    </div>
  );
}

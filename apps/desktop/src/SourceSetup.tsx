import { useEffect, useRef, useState } from "react";
import {
  SourceSetupClient,
  sourceReview,
  type SourceInput,
  type SourceReview,
  type Preparation,
} from "../../../packages/client/src/sourceSetup.ts";
import { transport } from "./transport";
const client = new SourceSetupClient(transport);
type Intent = { input: SourceInput; review: SourceReview };
function paths(value: string) {
  return value
    .split(/\r?\n/)
    .map((v) => v.trim())
    .filter(Boolean);
}
function validate(input: SourceInput) {
  if (
    !input ||
    !Array.isArray(input.files) ||
    !Array.isArray(input.protected_paths) ||
    !input.files.length ||
    input.files.length > 20 ||
    input.files.some((v) => typeof v !== "string" || !v || v.length > 256) ||
    !input.protected_paths.length ||
    input.protected_paths.some((v) => !input.files.includes(v)) ||
    typeof input.request_id !== "string" ||
    !input.request_id ||
    input.request_id.length > 200
  )
    throw new Error("Invalid saved source selection");
}
export default function SourceSetup({
  project,
  close,
}: {
  project: string;
  close: () => void;
}) {
  const [files, setFiles] = useState(""),
    [protectedPaths, setProtectedPaths] = useState("");
  const [selection, setSelection] = useState<SourceInput | null>(null),
    [review, setReview] = useState<SourceReview | null>(null),
    [intent, setIntent] = useState<Intent | null>(null);
  const [result, setResult] = useState<Preparation | null>(null),
    [history, setHistory] = useState<{ request_id: string; state: string }[]>(
      [],
    );
  const [checked, setChecked] = useState(false),
    [busy, setBusy] = useState(false),
    [corrupt, setCorrupt] = useState(false),
    [error, setError] = useState("");
  const gate = useRef(false),
    heading = useRef<HTMLHeadingElement>(null);
  const key = "skyra-code.source-setup.v1:" + project;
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
        const stored = JSON.parse(raw) as Intent;
        validate(stored.input);
        const value = sourceReview(stored.review);
        if (
          value.plan.project_id !== project ||
          value.plan.request_id !== stored.input.request_id
        )
          throw new Error("Source journal scope mismatch");
        setIntent(stored);
        setSelection(stored.input);
        setReview(value);
        setFiles(stored.input.files.join("\n"));
        setProtectedPaths(stored.input.protected_paths.join("\n"));
      }
    } catch {
      setCorrupt(true);
      setError(
        "Saved source preparation is invalid. Review the local journal before replacing it.",
      );
    }
    void client
      .history(project)
      .then((rows) => {
        if (live) setHistory(rows);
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
    setSelection(null);
    setChecked(false);
    setResult(null);
  }
  async function adopt(value: Preparation) {
    setResult(value);
    if (value.state === "prepared" || value.state === "withdrawn") {
      localStorage.removeItem(key);
      setIntent(null);
      setChecked(false);
      setReview(null);
      setSelection(null);
    }
    setHistory(await client.history(project));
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
              "button:not(:disabled),input:not(:disabled),textarea:not(:disabled),summary",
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
        aria-labelledby="source-heading"
      >
        <div className="section-heading">
          <h2 id="source-heading" tabIndex={-1} ref={heading}>
            Prepare source and tests
          </h2>
          <button
            aria-label="Close source preparation"
            disabled={busy}
            onClick={close}
          >
            ×
          </button>
        </div>
        <p>
          Copy an explicit selection from this registered folder into an
          isolated snapshot. No source edits, project scripts, provider calls or
          permission changes.
        </p>
        <label>
          Selected source and test paths
          <textarea
            aria-label="Selected source and test paths"
            value={files}
            disabled={locked}
            placeholder={"src/runner.ts\ntests/runner.test.ts"}
            onChange={(e) => {
              setFiles(e.target.value);
              changed();
            }}
          />
        </label>
        <label>
          Protected test paths
          <textarea
            aria-label="Protected test paths"
            value={protectedPaths}
            disabled={locked}
            placeholder="tests/runner.test.ts"
            onChange={(e) => {
              setProtectedPaths(e.target.value);
              changed();
            }}
          />
        </label>
        <p>
          One relative path per line, using /. Select 1–20 existing UTF-8 files,
          including every protected test. Credential files, links and generated
          directories are rejected.
        </p>
        {!intent && (
          <button
            disabled={locked || !files.trim() || !protectedPaths.trim()}
            onClick={() =>
              void action(async () => {
                const input: SourceInput = {
                  files: paths(files),
                  protected_paths: paths(protectedPaths),
                  request_id: crypto.randomUUID(),
                };
                validate(input);
                setReview(null);
                setChecked(false);
                setResult(null);
                const value = await client.preview(project, input);
                setSelection(input);
                setReview(value);
              })
            }
          >
            Review selected files
          </button>
        )}
        {intent && (
          <p role="status">
            An interrupted preparation is saved. Reconcile it before selecting
            another source set.
            <button
              disabled={busy || corrupt}
              onClick={() =>
                void action(async () => {
                  await adopt(
                    await client.withdraw(project, intent.input, intent.review),
                  );
                })
              }
            >
              Withdraw unstarted preparation / recover snapshot
            </button>
          </p>
        )}
        {review && selection && (
          <div className="folder-review">
            <h3>Selected source review</h3>
            <details>
              <summary>Inspect selected files and hashes</summary>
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
              I reviewed this selection and approve copying it to private
              snapshot storage.
            </label>
            <button
              disabled={busy || corrupt || !checked}
              onClick={() =>
                void action(async () => {
                  const next = intent || { input: selection, review };
                  localStorage.setItem(key, JSON.stringify(next));
                  setIntent(next);
                  const old = await client.status(
                    project,
                    next.input.request_id,
                  );
                  const value =
                    old && old.state !== "preparing"
                      ? old
                      : await client.prepare(project, next.input, next.review);
                  await adopt(value);
                })
              }
            >
              {intent ? "Reconcile preparation" : "Prepare isolated snapshot"}
            </button>
          </div>
        )}
        {result && (
          <div className="folder-review" role="status">
            <h3>Preparation: {result.state}</h3>
            <p>
              Execution remains disabled. A protected command/runtime, project
              permissions and coding connection require separate review.
            </p>
            {result.state !== "withdrawn" && (
              <p>
                Snapshot integrity:{" "}
                {result.snapshot_intact ? "verified" : "needs reconciliation"}.
                Source freshness:{" "}
                {result.source_current ? "unchanged" : "changed or unavailable"}
                .
              </p>
            )}
            {result.reconciliation_required && (
              <p>
                Retained files need review. No partial snapshot is silently
                deleted or reused.
              </p>
            )}
          </div>
        )}
        {!!history.length && (
          <div className="folder-review">
            <h3>Saved preparations</h3>
            {history.map((row) => (
              <button
                key={row.request_id}
                disabled={busy || !!intent}
                onClick={() =>
                  void action(async () => {
                    setResult(await client.status(project, row.request_id));
                  })
                }
              >
                {row.state} · {row.request_id.slice(0, 8)}
              </button>
            ))}
          </div>
        )}
        {error && <p role="alert">{error}</p>}
      </section>
    </div>
  );
}

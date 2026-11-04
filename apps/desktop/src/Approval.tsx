import { useState } from "react";
import { transport } from "./transport";

export default function Approval({
  approval,
  changed,
}: {
  approval: {
    id: string;
    action: string;
    resource: string;
    decidable: boolean;
  };
  changed: () => Promise<void>;
}) {
  const [detail, setDetail] = useState<unknown>(null),
    [reviewed, setReviewed] = useState(false),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  return (
    <section className="approval">
      <strong>
        {approval.action} · {approval.resource}
      </strong>
      <small>Exact action · {approval.id.slice(0, 8)}</small>
      {!detail && (
        <button
          onClick={async () => {
            try {
              setDetail(await transport.get(`/v1/approvals/${approval.id}`));
            } catch (e) {
              setError(String(e));
            }
          }}
        >
          Inspect exact action
        </button>
      )}
      {detail !== null && (
        <>
          <pre>{JSON.stringify(detail, null, 2)}</pre>
          <label className="review-check">
            <input
              type="checkbox"
              checked={reviewed}
              disabled={busy}
              onChange={(e) => setReviewed(e.target.checked)}
            />
            I reviewed this exact action
          </label>
          <div className="button-row">
            {[true, false].map((approve) => (
              <button
                key={String(approve)}
                disabled={busy || !approval.decidable || (approve && !reviewed)}
                onClick={async () => {
                  setBusy(true);
                  setError("");
                  try {
                    await transport.post(
                      `/v1/approvals/${approval.id}/decision`,
                      { approve },
                    );
                    await changed();
                  } catch (e) {
                    setError(String(e));
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                {approve ? "Approve exact action" : "Deny"}
              </button>
            ))}
          </div>
        </>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}

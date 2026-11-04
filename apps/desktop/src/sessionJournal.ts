import * as catalog from "../../../packages/client/src/catalog.ts";
import { identifier } from "../../../packages/client/src/index.ts";

export type Pending = {
  connection: string;
  goal: string;
  requestId: string;
  draft_sha256?: string;
};
export const pendingKey = (session: string) =>
  `skyra-code.pending.v1:${session}`;
export function saved(session: string): Pending | null {
  const raw = localStorage.getItem(pendingKey(session));
  if (!raw) return null;
  const p = catalog.object(JSON.parse(raw));
  identifier(catalog.text(p.connection, 64));
  if (
    p.draft_sha256 !== undefined &&
    (typeof p.draft_sha256 !== "string" ||
      !/^[a-f0-9]{64}$/.test(p.draft_sha256))
  )
    throw new Error("Invalid draft snapshot");
  return {
    connection: String(p.connection),
    goal: catalog.text(p.goal, 8000),
    requestId: catalog.text(p.requestId),
    ...(typeof p.draft_sha256 === "string"
      ? { draft_sha256: p.draft_sha256 }
      : {}),
  };
}

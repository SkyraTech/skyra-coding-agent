import { identifier } from "../../../packages/client/src/index.ts";

export type Draft = {
  version: 1;
  project: string;
  session: string;
  text: string;
  updated: number;
};
export const draftKey = (project: string, session: string) =>
  `skyra-code.draft.v1:${identifier(project)}:${identifier(session)}`;
export function readDraft(
  project: string,
  session: string,
): { raw: string | null; value: Draft | null } {
  const raw = localStorage.getItem(draftKey(project, session));
  if (raw === null) return { raw, value: null };
  if (raw.length > 60000)
    throw new Error("Saved draft is too large. It was preserved.");
  const value = JSON.parse(raw) as Partial<Draft> | null;
  if (
    !value ||
    value.version !== 1 ||
    value.project !== project ||
    value.session !== session ||
    typeof value.text !== "string" ||
    value.text.length > 8000 ||
    typeof value.updated !== "number" ||
    !Number.isSafeInteger(value.updated) ||
    value.updated < 0
  )
    throw new Error("Saved draft is invalid. It was preserved.");
  return { raw, value: value as Draft };
}
export function writeDraft(
  project: string,
  session: string,
  text: string,
  expected: string | null,
): string | null {
  if (typeof text !== "string" || text.length > 8000)
    throw new Error("Draft exceeds the supported size.");
  const key = draftKey(project, session);
  if (localStorage.getItem(key) !== expected)
    throw new Error(
      "The saved draft changed in another window. Load it before editing.",
    );
  if (!text) {
    localStorage.removeItem(key);
    return null;
  }
  const raw = JSON.stringify({
    version: 1,
    project,
    session,
    text,
    updated: Date.now(),
  });
  localStorage.setItem(key, raw);
  return raw;
}
export async function draftFingerprint(
  raw: string | null,
): Promise<string | undefined> {
  if (raw === null) return undefined;
  return Array.from(
    new Uint8Array(
      await crypto.subtle.digest("SHA-256", new TextEncoder().encode(raw)),
    ),
    (byte) => byte.toString(16).padStart(2, "0"),
  ).join("");
}
export async function clearSubmittedDraft(
  project: string,
  session: string,
  fingerprint?: string,
) {
  // Legacy pending requests have no snapshot; retain any separate local draft.
  if (!fingerprint) return;
  const { raw } = readDraft(project, session);
  if (
    raw !== null &&
    (await draftFingerprint(raw)) === fingerprint &&
    localStorage.getItem(draftKey(project, session)) === raw
  )
    localStorage.removeItem(draftKey(project, session));
}

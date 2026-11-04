/** Target service contracts. They do not claim a deployed orchestration endpoint. */
export type Capability =
  | "workspace.inspect"
  | "workspace.patch"
  | "tests.execute"
  | "documents.read"
  | "documents.write"
  | "browser.test";
export type PermissionMode = "read_only" | "ask" | "full";
export type SkillManifest = {
  schemaVersion: 1;
  id: string;
  version: string;
  instructionsSha256: string;
  capabilities: Capability[];
  dependencies: { tool: string; version: string }[];
};
export type CodingIntent = {
  schemaVersion: 1;
  requestId: string;
  projectId: string;
  sessionId: string;
  /** Provenance hint only; the service must bind identity/scope to authenticated credentials. */
  origin: "desktop" | "jarvis";
  goal: string;
  selectedResources: string[];
  skillBindings: { id: string; version: string; sha256: string }[];
  mode: "plan" | "review" | "execute";
  budget: { modelCalls: number; deadline: number };
};
export type ModelCapabilities = {
  provider: string;
  model: string;
  location: "hosted" | "local";
  contextTokens: number;
  outputTokens: number;
  structuredOutput: boolean;
  toolCalls: boolean;
  cancellation: boolean;
};
export interface CodingServicePort {
  submit(intent: CodingIntent): Promise<{ taskId: string }>;
  cancel(
    taskId: string,
  ): Promise<{ state: "requested" | "confirmed" | "uncertain" }>;
}

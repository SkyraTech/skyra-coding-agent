import type { CodingTask } from "../../../packages/client/src/tasks.ts";

export function stateLabel(task: CodingTask) {
  if (task.control === "cancel") return "Stopping · cancellation pending";
  const labels: Record<string, string> = {
    queued: "Queued · awaiting runner",
    running: "Working",
    waiting_review: "Proposal ready for review",
    waiting_approval: "Action approval required",
    completed: "Snapshot tests passed",
    cancelled: "Cancelled",
    failed: "Failed",
    blocked: "Blocked · review required",
    budget_limited: "Budget exhausted",
  };
  return labels[task.state] || task.state.replaceAll("_", " ");
}

export function taskProgress(task: CodingTask): string[] {
  const d = task.diagnostics;
  if (!d) return ["Runner observation unavailable from this host."];
  const messages: string[] = [];
  if (["completed", "cancelled", "failed"].includes(task.state)) return [];
  const elapsed = Math.max(0, Math.floor(d.observed_at - d.last_progress_at));
  if (d.next_due > d.observed_at)
    messages.push(`Next eligible check in ${Math.ceil(d.next_due - d.observed_at)} seconds.`);
  if (d.runner_state === "never_seen")
    messages.push("No worker contact observed. Check that the configured background runner is started.");
  else if (d.runner_state === "stale")
    messages.push("Worker contact is stale. Check the background runner and its local logs before retrying work.");
  else
    messages.push("Core observed recent worker contact; this does not prove the worker is still running.");
  messages.push(`Last recorded task progress was ${elapsed} seconds before this observation.`);
  if (["blocked", "waiting_review", "waiting_approval", "budget_limited"].includes(task.state))
    messages.push("Inspect the recorded task and required review. Refresh does not restart work or renew model permissions.");
  return messages;
}

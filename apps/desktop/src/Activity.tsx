import type { CodingTask } from "../../../packages/client/src/tasks.ts";
import { stateLabel } from "./taskPresentation";

export default function Activity({
  task,
  onReview,
}: {
  task: CodingTask | null;
  onReview: () => void;
}) {
  if (!task) return null;
  const active =
    task.state === "running" &&
    task.control !== "cancel" &&
    ["recent", "in_progress"].includes(task.diagnostics?.runner_state ?? "");
  const review = ["waiting_review", "waiting_approval"].includes(task.state);
  return (
    <div
      className={`activity-line ${active ? "activity-active" : ""}`}
      aria-label="Current task activity"
    >
      <span className="activity-orb" aria-hidden="true">
        <i />
        <i />
        <i />
      </span>
      <span>
        {task.control !== "cancel" &&
        task.state === "running" &&
        task.diagnostics?.runner_state === "stale"
          ? "Worker contact is stale"
          : stateLabel(task)}
      </span>
      {review && (
        <button onClick={onReview}>
          {task.state === "waiting_approval"
            ? "Review approval"
            : "Review changes"}
        </button>
      )}
    </div>
  );
}

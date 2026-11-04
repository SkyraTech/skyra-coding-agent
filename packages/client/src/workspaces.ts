import { object, text } from "./catalog.ts";
import { identifier } from "./index.ts";
import type { TaskTransport } from "./tasks.ts";

export type WorkspaceReview = {
  directory: string;
  name: string;
  sha256: string;
  existingProject: string | null;
  permissionMode?:'read_only'|'ask'|'full';
};
export class WorkspaceClient {
  private transport: TaskTransport;
  constructor(transport: TaskTransport) {
    this.transport = transport;
  }
  async preview(directory: string, name: string): Promise<WorkspaceReview> {
    const value = object(
      await this.transport.post("/v1/coding-workspaces/preview", {
        directory,
        name,
      }),
    );
    const plan = object(value.plan);
    if (
      plan.version !== 1 ||
      !['read_only','ask','full'].includes(String(plan.mode)) ||
      plan.execution_enabled !== false ||
      plan.source_access_granted !== false ||
      typeof value.sha256 !== "string" ||
      !/^[a-f0-9]{64}$/.test(value.sha256)
    )
      throw new TypeError("Invalid workspace review");
    if(plan.mode!=='read_only'&&value.existing_project===null)throw new TypeError('New folders cannot grant execution permissions');
    return {
      directory: text(plan.directory, 4096),
      name: text(plan.name),
      sha256: value.sha256,
      permissionMode:plan.mode as 'read_only'|'ask'|'full',
      existingProject:
        value.existing_project === null
          ? null
          : identifier(text(value.existing_project, 64)),
    };
  }
  async register(review: WorkspaceReview, requestId: string, openChat=false) {
    const result = object(
      await this.transport.post("/v1/coding-workspaces/register", {
        directory: review.directory,
        name: review.name,
        expected_sha256: review.sha256,
        request_id: requestId,
        ...(openChat?{open_chat:true}:{}),
      }),
    );
    if (
      result.execution_enabled !== false ||
      typeof result.created !== "boolean"
    )
      throw new TypeError("Invalid workspace receipt");
    return {
      project: identifier(text(result.project_id, 64)),
      created: result.created,
      ...(openChat?{conversation:identifier(text(result.conversation_id,64))}:{}),
    };
  }
  async get(project: string) {
    const result = object(
      await this.transport.get(
        `/v1/projects/${identifier(project)}/coding-workspace`,
      ),
    );
    if (result.workspace === null) return null;
    const workspace = object(result.workspace);
    if (
      typeof workspace.available !== "boolean" ||
      workspace.execution_enabled !== false ||
      workspace.source_access_granted !== false
    )
      throw new TypeError("Invalid workspace metadata");
    return {
      directory: text(workspace.directory, 4096),
      available: workspace.available,
    };
  }
}

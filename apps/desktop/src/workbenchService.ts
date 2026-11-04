import { ConversationCodingClient } from "../../../packages/client/src/conversation.ts";
import { CodingTaskClient } from "../../../packages/client/src/tasks.ts";
import { transport } from "./transport";
export const commands = new ConversationCodingClient(transport);
export const tasks = new CodingTaskClient(transport);

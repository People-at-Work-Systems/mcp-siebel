// The chat's display model: what the message list renders. Two inputs feed
// it — a stored conversation (GET /api/conversations/{id}) and the live
// events of a streamed turn — and both end in the same list of items, so a
// reloaded conversation looks like the one that was just streamed.
// Pure functions, no React: unit-tested in e2e/model.spec.ts.

import type { StoredMessage, StreamEvent } from "./api";

export type ToolStatus = "running" | "awaiting" | "done" | "interrupted";

export type ToolItem = {
  kind: "tool";
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  status: ToolStatus;
  content: string;
  isError: boolean;
  durationMs?: number;
  truncated: boolean;
  confirmation?: "approved" | "denied";
  refused: boolean;
};

export type Item =
  | { kind: "user"; text: string }
  // `code` is set for notices that come from an error event (a guardrail
  // stopped the request, the model was unreachable, …): the page shows a
  // localized text for the codes it knows. Stored notes have no code.
  | { kind: "assistant"; text: string; note: boolean; code?: string }
  | ToolItem;

export function fromStored(messages: StoredMessage[]): Item[] {
  const items: Item[] = [];
  const tools = new Map<string, ToolItem>();
  for (const message of messages) {
    if (message.role === "user") {
      items.push({ kind: "user", text: message.content });
    } else if (message.role === "assistant") {
      if (message.content !== "") {
        // Stored assistant messages flagged meta.note are system notes
        // ("⚠ …", e.g. a failed turn) — shown distinctly, not as the model.
        items.push({ kind: "assistant", text: message.content, note: message.meta.note === true });
      }
      for (const call of message.tool_calls) {
        const tool: ToolItem = {
          kind: "tool",
          id: call.id,
          name: call.name,
          arguments: call.arguments,
          status: "interrupted",
          content: "",
          isError: false,
          truncated: false,
          refused: false,
        };
        tools.set(call.id, tool);
        items.push(tool);
      }
    } else if (message.tool_call_id !== null) {
      const tool = tools.get(message.tool_call_id);
      if (tool === undefined) continue;
      tool.status = "done";
      tool.content = message.content;
      tool.isError = message.is_error;
      if (typeof message.meta.duration_ms === "number") tool.durationMs = message.meta.duration_ms;
      tool.truncated = message.meta.truncated === true;
      if (message.meta.confirmation === "approved" || message.meta.confirmation === "denied") {
        tool.confirmation = message.meta.confirmation;
      }
      tool.refused = message.meta.refused === true;
    }
  }
  return items;
}

function updateTool(items: Item[], id: string, change: (tool: ToolItem) => ToolItem): Item[] {
  return items.map((item) => (item.kind === "tool" && item.id === id ? change(item) : item));
}

export function applyEvent(items: Item[], event: StreamEvent): Item[] {
  switch (event.type) {
    case "text": {
      const last = items[items.length - 1];
      if (last !== undefined && last.kind === "assistant" && !last.note) {
        return [...items.slice(0, -1), { ...last, text: last.text + event.data.delta }];
      }
      return [...items, { kind: "assistant", text: event.data.delta, note: false }];
    }
    case "tool_call":
      return [
        ...items,
        {
          kind: "tool",
          id: event.data.id,
          name: event.data.name,
          arguments: event.data.arguments,
          status: "running",
          content: "",
          isError: false,
          truncated: false,
          refused: false,
        },
      ];
    case "confirmation_required":
      return updateTool(items, event.data.id, (tool) => ({ ...tool, status: "awaiting" }));
    case "tool_result":
      return updateTool(items, event.data.id, (tool) => ({
        ...tool,
        status: "done",
        content: event.data.content,
        isError: event.data.is_error,
        durationMs: event.data.duration_ms,
        truncated: event.data.truncated === true,
        confirmation: event.data.confirmation,
        refused: event.data.refused === true,
      }));
    case "error":
      return [...items, { kind: "assistant", text: `⚠ ${event.data.message}`, note: true, code: event.data.code }];
    default:
      return items;
  }
}

// Called when a stream has ended: a tool that never got its result (the turn
// failed or was cancelled) must not keep spinning.
export function settle(items: Item[]): Item[] {
  return items.map((item) =>
    item.kind === "tool" && (item.status === "running" || item.status === "awaiting")
      ? { ...item, status: "interrupted" }
      : item,
  );
}

// The tool call that currently waits for the user's yes/no, if any.
export function pendingConfirmation(items: Item[]): ToolItem | undefined {
  return items.find((item): item is ToolItem => item.kind === "tool" && item.status === "awaiting");
}

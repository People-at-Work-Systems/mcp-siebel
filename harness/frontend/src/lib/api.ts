// Client for the harness BFF API (backend/src/mcp_siebel_harness/api/chat.py).
// Same origin, cookie session: the browser never holds a token. Every unsafe
// request carries the CSRF header the backend requires.

export type Me = { username: string; siebel_login: string; roles: string[]; admin: boolean };

export type ConversationSummary = {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
};

export type ToolCallRef = { id: string; name: string; arguments: Record<string, unknown> };

export type StoredMessage = {
  role: "user" | "assistant" | "tool";
  content: string;
  tool_calls: ToolCallRef[];
  tool_call_id: string | null;
  tool_name: string | null;
  is_error: boolean;
  meta: Record<string, unknown>;
  created_at: string;
};

export type ConversationDetail = ConversationSummary & { messages: StoredMessage[] };

// The events of the streamed POST .../messages (see WP4 handoff).
export type StreamEvent =
  | { type: "turn"; data: { conversation_id: string } }
  | { type: "text"; data: { delta: string } }
  | { type: "tool_call"; data: { id: string; name: string; arguments: Record<string, unknown>; needs_confirmation: boolean } }
  | { type: "confirmation_required"; data: { id: string; name: string; arguments: Record<string, unknown> } }
  | {
      type: "tool_result";
      data: {
        id: string;
        name: string;
        content: string;
        is_error: boolean;
        duration_ms?: number;
        truncated?: boolean;
        confirmation?: "approved" | "denied";
        refused?: boolean;
      };
    }
  | { type: "done"; data: Record<string, never> }
  | { type: "error"; data: { code: string; message: string } };

const CSRF = { "X-CSRF-Protection": "1" };

export class ApiError extends Error {
  constructor(public status: number) {
    super(`HTTP ${status}`);
  }
}

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const unsafe = init.method !== undefined && init.method !== "GET";
  const headers: Record<string, string> = { ...(unsafe ? CSRF : {}) };
  if (init.body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(path, { credentials: "same-origin", ...init, headers });
  if (response.status === 401) {
    // The session is gone (expired, signed out elsewhere): sign in again.
    // /auth/login belongs to the BFF, not to this app — a full navigation.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign("/auth/login");
    throw new ApiError(401);
  }
  if (!response.ok) throw new ApiError(response.status);
  return response;
}

export async function getMe(): Promise<Me> {
  return (await request("/api/me")).json();
}

export async function listConversations(): Promise<ConversationSummary[]> {
  return (await request("/api/conversations")).json();
}

export async function createConversation(): Promise<ConversationSummary> {
  return (await request("/api/conversations", { method: "POST", body: "{}" })).json();
}

export async function getConversation(id: string): Promise<ConversationDetail> {
  return (await request(`/api/conversations/${id}`)).json();
}

export async function renameConversation(id: string, title: string): Promise<void> {
  await request(`/api/conversations/${id}`, { method: "PATCH", body: JSON.stringify({ title }) });
}

export async function deleteConversation(id: string): Promise<void> {
  await request(`/api/conversations/${id}`, { method: "DELETE" });
}

export async function answerConfirmation(conversationId: string, callId: string, approve: boolean): Promise<void> {
  await request(`/api/conversations/${conversationId}/confirmations/${callId}`, {
    method: "POST",
    body: JSON.stringify({ approve }),
  });
}

// Splits a text/event-stream body into complete events. EventSource cannot
// POST (and cannot carry the CSRF header), so the stream is read with fetch.
// Pure function over the buffered text so it is unit-testable: returns the
// parsed events and the unconsumed remainder.
export function parseSse(buffer: string): { events: StreamEvent[]; rest: string } {
  const events: StreamEvent[] = [];
  const blocks = buffer.split("\n\n");
  const rest = blocks.pop() ?? "";
  for (const block of blocks) {
    let type = "";
    let data = "";
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) type = line.slice(6).trim();
      else if (line.startsWith("data:")) data += line.slice(5).trim();
      // ": keep-alive" comment lines fall through.
    }
    if (type === "" || data === "") continue;
    try {
      events.push({ type, data: JSON.parse(data) } as StreamEvent);
    } catch {
      // A malformed frame is skipped rather than ending the whole turn.
    }
  }
  return { events, rest };
}

// Sends a message and yields the events of its turn until the stream ends.
// Aborting the signal closes the stream, which cancels the turn server-side.
export async function* sendMessage(
  conversationId: string,
  content: string,
  signal: AbortSignal,
): AsyncGenerator<StreamEvent> {
  const response = await request(`/api/conversations/${conversationId}/messages`, {
    method: "POST",
    body: JSON.stringify({ content }),
    signal,
  });
  if (response.body === null) return;
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    const parsed = parseSse(buffer);
    buffer = parsed.rest;
    for (const event of parsed.events) yield event;
  }
}

// -- admin audit view -----------------------------------------------------------

export type AuditItem = {
  id: number;
  time: string;
  kind: "tool" | "guardrail";
  user: string;
  sub: string;
  conversation_id: string;
  name: string;
  outcome: string;
  summary: string;
  duration_ms: number | null;
};

export type AuditPage = { items: AuditItem[]; total: number; limit: number; offset: number };

export type AuditFilter = { kind: string; user: string; tool: string; outcome: string };

// 403 means "signed in, but not an administrator" — the page shows that, so it
// is thrown as an ApiError for the caller to look at (401 redirects, as always).
export async function listAudit(filter: AuditFilter, limit: number, offset: number): Promise<AuditPage> {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  for (const [key, value] of Object.entries(filter)) if (value !== "") params.set(key, value);
  return (await request(`/api/admin/audit?${params.toString()}`)).json();
}

// Sign-out: the BFF ends the session and says where the browser goes next
// (the IdP's logout page, which returns to the chat).
export async function signOut(): Promise<void> {
  const response = await fetch("/auth/logout", {
    method: "POST",
    credentials: "same-origin",
    headers: CSRF,
  });
  const body = (await response.json()) as { redirect_to: string };
  window.location.assign(body.redirect_to);
}

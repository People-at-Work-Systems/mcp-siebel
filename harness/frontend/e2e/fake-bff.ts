// A small fake of the harness BFF for the "ui" Playwright project: serves the
// built static export (out/) and the /api routes the chat page uses, with
// scripted turns. It exists because the real stack cannot produce on demand
// what the UI must handle — a tool that needs the user's confirmation (the
// bundled server spec disables every write tool), a held-open stream, a
// failed turn. The shapes follow the WP4 handoff (the API contract).

import { createServer, IncomingMessage, Server, ServerResponse } from "node:http";
import { existsSync, readFileSync } from "node:fs";
import { extname, join, normalize } from "node:path";
import { AddressInfo } from "node:net";

const OUT = join(__dirname, "..", "out");
const TYPES: Record<string, string> = {
  ".html": "text/html",
  ".js": "text/javascript",
  ".css": "text/css",
  ".woff2": "font/woff2",
  ".ico": "image/x-icon",
  ".svg": "image/svg+xml",
};

type Stored = Record<string, unknown>;

const AUDIT = [
  { id: 3, time: "2026-12-18T10:03:00+01:00", kind: "guardrail", user: "CABLE", sub: "s1", conversation_id: "c1", name: "topic_blocked", outcome: "blocked", summary: "what is the weather", duration_ms: null },
  { id: 2, time: "2026-12-18T10:02:00+01:00", kind: "tool", user: "CCHENG", sub: "s2", conversation_id: "c2", name: "create_record", outcome: "declined", summary: '{"business_component":"Account"}', duration_ms: null },
  { id: 1, time: "2026-12-18T10:01:00+01:00", kind: "tool", user: "CABLE", sub: "s1", conversation_id: "c1", name: "count_records", outcome: "ok", summary: '{"business_object":"Account"}', duration_ms: 17 },
];
type Conversation = { id: string; title: string; created_at: string; updated_at: string; messages: Stored[] };

export type FakeBff = {
  url: string;
  close: () => Promise<void>;
  // Confirmation answers received so far (call id → approve).
  answers: Map<string, boolean>;
  // Whether the signed-in person is an administrator (audit view open).
  setAdmin: (admin: boolean) => void;
  reset: () => void;
};

export async function startFakeBff(): Promise<FakeBff> {
  let conversations: Conversation[] = [];
  let admin = true;
  const answers = new Map<string, boolean>();
  const waiting = new Map<string, (approve: boolean) => void>();
  let next = 1;

  const summary = (c: Conversation) => ({ id: c.id, title: c.title, created_at: c.created_at, updated_at: c.updated_at });

  function json(res: ServerResponse, status: number, body: unknown) {
    res.writeHead(status, { "Content-Type": "application/json" });
    res.end(JSON.stringify(body));
  }

  async function readBody(req: IncomingMessage): Promise<Record<string, unknown>> {
    const chunks: Buffer[] = [];
    for await (const chunk of req) chunks.push(chunk as Buffer);
    const text = Buffer.concat(chunks).toString("utf-8");
    return text === "" ? {} : (JSON.parse(text) as Record<string, unknown>);
  }

  const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

  async function turn(res: ServerResponse, conversation: Conversation, content: string) {
    res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
    const send = (type: string, data: unknown) => res.write(`event: ${type}\ndata: ${JSON.stringify(data)}\n\n`);
    send("turn", { conversation_id: conversation.id });
    conversation.messages.push({ role: "user", content, tool_calls: [], tool_call_id: null, tool_name: null, is_error: false, meta: {}, created_at: "" });
    if (conversation.title === "") conversation.title = content.slice(0, 40);

    const reply = async (text: string) => {
      for (const word of text.split(/(?<= )/)) {
        send("text", { delta: word });
        await sleep(5);
      }
      conversation.messages.push({ role: "assistant", content: text, tool_calls: [], tool_call_id: null, tool_name: null, is_error: false, meta: {}, created_at: "" });
    };

    if (/table/i.test(content)) {
      await reply("| Name | Location |\n|---|---|\n| Acme | Berlin |\n| Globex | Munich |\n\n![tracker](https://example.invalid/pixel.png)");
    } else if (/write/i.test(content)) {
      const id = `call_${next++}`;
      const args = { business_component: "Account", data: { Name: "New Account" } };
      send("tool_call", { id, name: "create_record", arguments: args, needs_confirmation: true });
      send("confirmation_required", { id, name: "create_record", arguments: args });
      const approve = await new Promise<boolean>((resolve) => waiting.set(id, resolve));
      if (approve) {
        send("tool_result", { id, name: "create_record", content: "created 1-ABC", is_error: false, duration_ms: 12, truncated: false, confirmation: "approved" });
        await reply("The account was created.");
      } else {
        send("tool_result", { id, name: "create_record", content: "The user declined this action.", is_error: true, confirmation: "denied" });
        await reply("Understood, I did not create it.");
      }
    } else if (/fail/i.test(content)) {
      send("error", { code: "llm_unavailable", message: "The language model is not reachable right now." });
      conversation.messages.push({ role: "assistant", content: "⚠ The language model is not reachable right now.", tool_calls: [], tool_call_id: null, tool_name: null, is_error: false, meta: { note: true }, created_at: "" });
      res.end();
      return;
    } else if (/offtopic/i.test(content)) {
      // A guardrail stops the request before the model: an error event with a code, nothing stored.
      conversation.messages.pop();
      send("error", { code: "topic_blocked", message: "English fallback text of the backend." });
      res.end();
      return;
    } else if (/ratelimit/i.test(content)) {
      conversation.messages.pop();
      send("error", { code: "rate_limited", message: "English fallback text of the backend." });
      res.end();
      return;
    } else if (/slowly/i.test(content)) {
      await reply("one two three four five six seven eight nine ten");
    } else {
      await reply("Hello from the fake assistant.");
    }
    send("done", {});
    res.end();
  }

  const server: Server = createServer(async (req, res) => {
    const url = new URL(req.url ?? "/", "http://localhost");
    const path = url.pathname;
    try {
      if (path === "/api/me") {
        return json(res, 200, { username: "tester", siebel_login: "TESTER", roles: ["siebel-writer"], admin });
      }
      if (path === "/api/admin/audit") {
        if (!admin) return json(res, 403, { detail: "admin_role_required" });
        const kind = url.searchParams.get("kind") ?? "";
        const user = url.searchParams.get("user") ?? "";
        const all = AUDIT.filter((r) => (kind === "" || r.kind === kind) && (user === "" || r.user.toLowerCase() === user.toLowerCase()));
        const limit = Number(url.searchParams.get("limit") ?? 50);
        const offset = Number(url.searchParams.get("offset") ?? 0);
        return json(res, 200, { items: all.slice(offset, offset + limit), total: all.length, limit, offset });
      }
      if (path === "/auth/logout") return json(res, 200, { redirect_to: "/" });
      if (path === "/api/conversations" && req.method === "GET") {
        return json(res, 200, conversations.map(summary));
      }
      if (path === "/api/conversations" && req.method === "POST") {
        const conversation: Conversation = { id: `c${next++}`, title: "", created_at: "", updated_at: "", messages: [] };
        conversations = [conversation, ...conversations];
        return json(res, 201, summary(conversation));
      }
      const message = path.match(/^\/api\/conversations\/([^/]+)\/messages$/);
      const confirmation = path.match(/^\/api\/conversations\/([^/]+)\/confirmations\/([^/]+)$/);
      const single = path.match(/^\/api\/conversations\/([^/]+)$/);
      if (message && req.method === "POST") {
        const conversation = conversations.find((c) => c.id === message[1]);
        if (!conversation) return json(res, 404, {});
        const body = await readBody(req);
        return await turn(res, conversation, String(body.content));
      }
      if (confirmation && req.method === "POST") {
        const body = await readBody(req);
        const resolve = waiting.get(confirmation[2]);
        if (!resolve) return json(res, 404, {});
        answers.set(confirmation[2], body.approve === true);
        waiting.delete(confirmation[2]);
        resolve(body.approve === true);
        res.writeHead(204);
        return res.end();
      }
      if (single) {
        const conversation = conversations.find((c) => c.id === single[1]);
        if (!conversation) return json(res, 404, {});
        if (req.method === "GET") return json(res, 200, conversation);
        if (req.method === "PATCH") {
          conversation.title = String((await readBody(req)).title);
          return json(res, 200, conversation);
        }
        if (req.method === "DELETE") {
          conversations = conversations.filter((c) => c !== conversation);
          res.writeHead(204);
          return res.end();
        }
      }
      // Static files of the export.
      const file = normalize(join(OUT, path.endsWith("/") ? join(path, "index.html") : path));
      if (file.startsWith(OUT) && existsSync(file)) {
        res.writeHead(200, { "Content-Type": TYPES[extname(file)] ?? "application/octet-stream" });
        return res.end(readFileSync(file));
      }
      res.writeHead(404);
      res.end();
    } catch {
      if (!res.headersSent) res.writeHead(500);
      res.end();
    }
  });

  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const port = (server.address() as AddressInfo).port;
  return {
    url: `http://127.0.0.1:${port}`,
    answers,
    setAdmin: (value: boolean) => {
      admin = value;
    },
    reset: () => {
      admin = true;
      conversations = [];
      answers.clear();
      waiting.clear();
    },
    close: () => new Promise((resolve) => server.close(() => resolve())),
  };
}

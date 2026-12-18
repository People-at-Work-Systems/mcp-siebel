// Unit tests of the pure parts: the SSE parser and the display model.
// No browser involved (Playwright's runner is used as the test runner).

import { expect, test } from "@playwright/test";
import { parseSse, StoredMessage } from "../src/lib/api";
import { applyEvent, fromStored, Item, settle } from "../src/lib/model";

test("parseSse splits complete events and keeps the remainder", () => {
  const buffer = 'event: text\ndata: {"delta":"Hel"}\n\n: keep-alive\n\nevent: text\ndata: {"delta":"lo"}\n\nevent: do';
  const { events, rest } = parseSse(buffer);
  expect(events).toEqual([
    { type: "text", data: { delta: "Hel" } },
    { type: "text", data: { delta: "lo" } },
  ]);
  expect(rest).toBe("event: do");
});

test("parseSse skips a malformed frame instead of failing", () => {
  const { events } = parseSse('event: text\ndata: {oops\n\nevent: done\ndata: {}\n\n');
  expect(events).toEqual([{ type: "done", data: {} }]);
});

test("streamed events build the same items as the stored conversation", () => {
  let items: Item[] = [{ kind: "user", text: "How many accounts?" }];
  const stream = [
    { type: "tool_call", data: { id: "c1", name: "count_records", arguments: { a: 1 }, needs_confirmation: false } },
    { type: "tool_result", data: { id: "c1", name: "count_records", content: "12", is_error: false, duration_ms: 7, truncated: false } },
    { type: "text", data: { delta: "You have " } },
    { type: "text", data: { delta: "12." } },
    { type: "done", data: {} },
  ] as const;
  for (const event of stream) items = applyEvent(items, event);

  const stored: StoredMessage[] = [
    { role: "user", content: "How many accounts?", tool_calls: [], tool_call_id: null, tool_name: null, is_error: false, meta: {}, created_at: "" },
    { role: "assistant", content: "", tool_calls: [{ id: "c1", name: "count_records", arguments: { a: 1 } }], tool_call_id: null, tool_name: null, is_error: false, meta: {}, created_at: "" },
    { role: "tool", content: "12", tool_calls: [], tool_call_id: "c1", tool_name: "count_records", is_error: false, meta: { duration_ms: 7, truncated: false }, created_at: "" },
    { role: "assistant", content: "You have 12.", tool_calls: [], tool_call_id: null, tool_name: null, is_error: false, meta: {}, created_at: "" },
  ];
  expect(fromStored(stored)).toEqual(items);
});

test("a confirmation moves a tool to awaiting, and settle() ends an unfinished tool", () => {
  let items: Item[] = [];
  items = applyEvent(items, { type: "tool_call", data: { id: "w1", name: "create_record", arguments: {}, needs_confirmation: true } });
  items = applyEvent(items, { type: "confirmation_required", data: { id: "w1", name: "create_record", arguments: {} } });
  expect(items[0]).toMatchObject({ kind: "tool", status: "awaiting" });
  expect(settle(items)[0]).toMatchObject({ status: "interrupted" });
});

test("an error event becomes a note, and stored notes are flagged", () => {
  const items = applyEvent([], { type: "error", data: { code: "llm_unavailable", message: "down" } });
  expect(items).toEqual([{ kind: "assistant", text: "⚠ down", note: true, code: "llm_unavailable" }]);
  const stored: StoredMessage[] = [
    { role: "assistant", content: "⚠ down", tool_calls: [], tool_call_id: null, tool_name: null, is_error: false, meta: { note: true }, created_at: "" },
  ];
  // A stored note has the text and the flag, but no code.
  expect(fromStored(stored)).toEqual([{ kind: "assistant", text: "⚠ down", note: true }]);
});

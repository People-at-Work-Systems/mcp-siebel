"use client";

// The chat page. State lives here and flows down to small components:
//   Sidebar        conversation list (select, new, rename, delete)
//   Markdown       assistant text, GFM tables
//   ToolCard       one tool call, collapsible
//   ConfirmDialog  yes/no before a tool that is not read-only
// Talking to the backend: src/lib/api.ts. Turning stored messages and live
// stream events into what is drawn: src/lib/model.ts.

import { useCallback, useEffect, useRef, useState } from "react";
import ConfirmDialog from "@/components/ConfirmDialog";
import Markdown from "@/components/Markdown";
import Sidebar from "@/components/Sidebar";
import ToolCard from "@/components/ToolCard";
import { LANGUAGES, Lang, MessageKey, initialLang, isLang, t } from "@/i18n";
import {
  ApiError,
  ConversationSummary,
  Me,
  answerConfirmation,
  createConversation,
  deleteConversation,
  getConversation,
  getMe,
  listConversations,
  renameConversation,
  sendMessage,
} from "@/lib/api";
import { Item, applyEvent, fromStored, pendingConfirmation, settle } from "@/lib/model";

const STORAGE_KEY = "harness.language";

type Session = { state: "checking" } | { state: "unavailable" } | { state: "signedIn"; me: Me };

export default function Page() {
  const [lang, setLang] = useState<Lang>("en");
  const [session, setSession] = useState<Session>({ state: "checking" });
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [draft, setDraft] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [errorKey, setErrorKey] = useState<MessageKey | null>(null);

  const abort = useRef<AbortController | null>(null);
  const loadToken = useRef(0);
  const endOfLog = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // The language preference lives in localStorage (per viewer). It is read
    // *after* the first render, not in a useState initializer, so the client's
    // first render matches the statically exported HTML — reading it during
    // hydration would flash and risk a mismatch. This is the one legitimate
    // sync-setState-in-effect case, hence the targeted rule disable.
    const stored = window.localStorage.getItem(STORAGE_KEY);
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (stored !== null && isLang(stored)) setLang(stored);
    else setLang(initialLang());
  }, []);

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const refreshList = useCallback(async () => {
    setConversations(await listConversations());
  }, []);

  useEffect(() => {
    // Session gate (PLAN.md section 6.2): no session means the API answers
    // 401 and api.ts sends the browser to the BFF's login, which returns here.
    getMe()
      .then(async (me) => {
        setSession({ state: "signedIn", me });
        await refreshList();
      })
      .catch((error: unknown) => {
        if (!(error instanceof ApiError && error.status === 401)) setSession({ state: "unavailable" });
      });
  }, [refreshList]);

  useEffect(() => {
    endOfLog.current?.scrollIntoView?.({ block: "end" });
  }, [items]);

  function signOut() {
    // POST with the CSRF header; the BFF ends the session and says where the
    // browser goes next (the IdP's logout page, which returns here).
    fetch("/auth/logout", { method: "POST", credentials: "same-origin", headers: { "X-CSRF-Protection": "1" } })
      .then((response) => response.json())
      .then((body: { redirect_to: string }) => window.location.assign(body.redirect_to))
      .catch(() => setSession({ state: "unavailable" }));
  }

  function choose(value: Lang) {
    setLang(value);
    window.localStorage.setItem(STORAGE_KEY, value);
  }

  function startNew() {
    loadToken.current += 1;
    setActiveId(null);
    setItems([]);
    setErrorKey(null);
  }

  async function select(id: string) {
    const token = ++loadToken.current;
    setErrorKey(null);
    try {
      const detail = await getConversation(id);
      if (token !== loadToken.current) return; // a newer selection won
      setActiveId(id);
      setItems(fromStored(detail.messages));
    } catch {
      if (token === loadToken.current) setErrorKey("error.load");
    }
  }

  async function rename(id: string, title: string) {
    await renameConversation(id, title).catch(() => undefined);
    await refreshList().catch(() => undefined);
  }

  async function remove(id: string) {
    await deleteConversation(id).catch(() => undefined);
    if (id === activeId) startNew();
    await refreshList().catch(() => undefined);
  }

  async function send() {
    const content = draft.trim();
    if (content === "" || streaming) return;
    setErrorKey(null);
    setStreaming(true);
    const controller = new AbortController();
    abort.current = controller;
    try {
      let conversationId = activeId;
      if (conversationId === null) {
        conversationId = (await createConversation()).id;
        loadToken.current += 1;
        setActiveId(conversationId);
      }
      setDraft("");
      setItems((current) => [...current, { kind: "user", text: content }]);
      for await (const event of sendMessage(conversationId, content, controller.signal)) {
        setItems((current) => applyEvent(current, event));
      }
    } catch (error) {
      if (controller.signal.aborted) return;
      if (error instanceof ApiError && error.status === 409) setErrorKey("error.busy");
      else if (error instanceof ApiError && error.status === 413) setErrorKey("error.tooLong");
      else setErrorKey("error.send");
    } finally {
      abort.current = null;
      setItems((current) => settle(current));
      setStreaming(false);
      refreshList().catch(() => undefined);
    }
  }

  function stop() {
    abort.current?.abort();
  }

  function answer(approve: boolean) {
    const pending = pendingConfirmation(items);
    if (pending === undefined || activeId === null) return;
    // Leave the "awaiting" state at once so the dialog closes and a second
    // click cannot answer twice; the stream's tool_result carries the outcome.
    setItems((current) =>
      current.map((item) => (item.kind === "tool" && item.id === pending.id ? { ...item, status: "running" } : item)),
    );
    answerConfirmation(activeId, pending.id, approve).catch(() => setErrorKey("error.send"));
  }

  const pending = pendingConfirmation(items);
  const signedIn = session.state === "signedIn";

  return (
    <div className="mx-auto flex h-screen w-full max-w-7xl flex-col px-4 py-4">
      <header className="flex flex-wrap items-start justify-between gap-4 pb-4">
        <div>
          <h1 className="text-xl font-semibold">{t(lang, "app.title")}</h1>
          <p className="text-sm opacity-70">{t(lang, "app.subtitle")}</p>
        </div>
        <div className="flex flex-wrap items-center gap-4">
          {session.state === "signedIn" && (
            <div className="flex items-center gap-3 text-sm">
              <span data-testid="whoami">
                {t(lang, "session.signedInAs")} <strong>{session.me.username}</strong>
                {session.me.siebel_login ? ` (${session.me.siebel_login})` : ""}
              </span>
              <button
                type="button"
                onClick={signOut}
                data-testid="sign-out"
                className="rounded-md border border-current/20 px-3 py-1 focus-visible:outline-2 focus-visible:outline-offset-2"
              >
                {t(lang, "session.signOut")}
              </button>
            </div>
          )}
          <nav aria-label={t(lang, "common.language")} className="flex gap-2">
            {LANGUAGES.map((value) => (
              <button
                key={value}
                type="button"
                onClick={() => choose(value)}
                aria-pressed={lang === value}
                className="rounded-md border border-current/20 px-3 py-1 text-sm uppercase aria-pressed:bg-current/10 focus-visible:outline-2 focus-visible:outline-offset-2"
              >
                {value}
              </button>
            ))}
          </nav>
        </div>
      </header>

      {session.state === "checking" && <p className="text-sm opacity-70">{t(lang, "session.checking")}</p>}
      {session.state === "unavailable" && (
        <p role="alert" className="text-sm">
          {t(lang, "session.unavailable")}
        </p>
      )}

      {signedIn && (
        <div className="grid min-h-0 flex-1 gap-4 md:grid-cols-[16rem_1fr]">
          <aside className="flex min-h-0 flex-col md:border-r md:border-current/10 md:pr-4">
            <Sidebar
              lang={lang}
              conversations={conversations}
              activeId={activeId}
              busy={streaming}
              onSelect={select}
              onNew={startNew}
              onRename={rename}
              onDelete={remove}
            />
          </aside>

          <main className="flex min-h-0 flex-col rounded-xl border border-current/10">
            <div
              role="log"
              aria-live="polite"
              aria-label={t(lang, "chat.log")}
              data-testid="message-log"
              className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-4"
            >
              {items.length === 0 && (
                <div className="m-auto max-w-md text-center">
                  <h2 className="text-lg font-semibold">{t(lang, "chat.emptyTitle")}</h2>
                  <p className="mt-2 text-sm opacity-70">{t(lang, "chat.emptyHint")}</p>
                </div>
              )}
              {items.map((item, index) => {
                if (item.kind === "tool") return <ToolCard key={`${item.id}`} tool={item} lang={lang} />;
                if (item.kind === "user") {
                  return (
                    <div key={index} data-testid="user-message" className="ml-auto max-w-[85%] rounded-xl bg-current/10 px-4 py-2">
                      <div className="sr-only">{t(lang, "chat.you")}</div>
                      <p className="whitespace-pre-wrap text-sm">{item.text}</p>
                    </div>
                  );
                }
                if (item.note) {
                  return (
                    <p
                      key={index}
                      role="status"
                      data-testid="note"
                      className="rounded-md border border-amber-600/40 px-3 py-2 text-sm"
                    >
                      <span className="sr-only">{t(lang, "chat.noteLabel")}: </span>
                      {item.text}
                    </p>
                  );
                }
                return (
                  <div key={index} data-testid="assistant-message" className="max-w-[95%] text-sm">
                    <div className="sr-only">{t(lang, "chat.assistant")}</div>
                    <Markdown text={item.text} />
                  </div>
                );
              })}
              {streaming && !pending && (
                <p className="text-xs opacity-60" data-testid="working">
                  {t(lang, "chat.thinking")}
                </p>
              )}
              <div ref={endOfLog} />
            </div>

            {errorKey !== null && (
              <p role="alert" className="border-t border-current/10 px-4 py-2 text-sm text-red-700 dark:text-red-400">
                {t(lang, errorKey)}
              </p>
            )}

            <form
              className="flex gap-2 border-t border-current/10 p-3"
              onSubmit={(event) => {
                event.preventDefault();
                void send();
              }}
            >
              <textarea
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  // Enter sends, Shift+Enter breaks the line; not while an IME
                  // composition is being confirmed.
                  if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault();
                    void send();
                  }
                }}
                rows={2}
                aria-label={t(lang, "chat.messageLabel")}
                placeholder={t(lang, "chat.placeholder")}
                data-testid="composer"
                className="flex-1 resize-none rounded-md border border-current/30 bg-transparent px-3 py-2 text-sm"
              />
              {streaming ? (
                <button
                  type="button"
                  onClick={stop}
                  className="rounded-md border border-current/30 px-4 py-2 text-sm focus-visible:outline-2 focus-visible:outline-offset-2"
                >
                  {t(lang, "chat.stop")}
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={draft.trim() === ""}
                  data-testid="send"
                  className="rounded-md bg-foreground px-4 py-2 text-sm text-background focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-50"
                >
                  {t(lang, "chat.send")}
                </button>
              )}
            </form>
          </main>
        </div>
      )}

      {pending !== undefined && <ConfirmDialog key={pending.id} tool={pending} lang={lang} onAnswer={answer} />}
    </div>
  );
}

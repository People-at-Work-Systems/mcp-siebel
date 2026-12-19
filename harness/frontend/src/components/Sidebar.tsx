"use client";

// Conversation list: select, new, rename (inline), delete. The list comes
// from the server and is per user — the backend filters every query on the
// signed-in person, so this component only ever sees their own.

import { useState } from "react";
import { Lang, t } from "@/i18n";
import type { ConversationSummary } from "@/lib/api";

export default function Sidebar({
  lang,
  conversations,
  activeId,
  busy,
  onSelect,
  onNew,
  onRename,
  onDelete,
}: {
  lang: Lang;
  conversations: ConversationSummary[];
  activeId: string | null;
  busy: boolean;
  onSelect: (id: string) => void;
  onNew: () => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
}) {
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");

  function startRename(conversation: ConversationSummary) {
    setEditing(conversation.id);
    setDraft(conversation.title);
  }

  function commitRename(id: string) {
    const title = draft.trim();
    setEditing(null);
    if (title !== "") onRename(id, title);
  }

  function remove(id: string) {
    if (window.confirm(t(lang, "conv.deleteConfirm"))) onDelete(id);
  }

  const button =
    "rounded-md border border-current/20 px-2 py-1 text-xs focus-visible:outline-2 focus-visible:outline-offset-2";

  return (
    <nav aria-label={t(lang, "conv.listLabel")} className="flex min-h-0 flex-col gap-3">
      <button
        type="button"
        onClick={onNew}
        disabled={busy}
        data-testid="new-conversation"
        className="rounded-md bg-foreground px-3 py-2 text-sm text-background focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-50"
      >
        {t(lang, "chat.newConversation")}
      </button>
      {conversations.length === 0 && <p className="text-sm opacity-60">{t(lang, "conv.empty")}</p>}
      <ul className="flex min-h-0 flex-col gap-1 overflow-y-auto">
        {conversations.map((conversation) => {
          const active = conversation.id === activeId;
          return (
            <li
              key={conversation.id}
              data-testid="conversation-item"
              className={`rounded-md border ${active ? "border-current/40 bg-current/5" : "border-transparent"}`}
            >
              {editing === conversation.id ? (
                <form
                  className="flex flex-col gap-2 p-2"
                  onSubmit={(event) => {
                    event.preventDefault();
                    commitRename(conversation.id);
                  }}
                >
                  <input
                    autoFocus
                    value={draft}
                    onChange={(event) => setDraft(event.target.value)}
                    aria-label={t(lang, "conv.renameLabel")}
                    maxLength={120}
                    className="rounded-md border border-current/30 bg-transparent px-2 py-1 text-sm"
                  />
                  <div className="flex gap-2">
                    <button type="submit" className={button}>
                      {t(lang, "conv.save")}
                    </button>
                    <button type="button" onClick={() => setEditing(null)} className={button}>
                      {t(lang, "conv.cancel")}
                    </button>
                  </div>
                </form>
              ) : (
                <div className="flex flex-col gap-1 p-1">
                  <button
                    type="button"
                    onClick={() => onSelect(conversation.id)}
                    aria-current={active ? "true" : undefined}
                    disabled={busy && !active}
                    className="truncate rounded-md px-2 py-1 text-left text-sm focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-50"
                  >
                    {conversation.title || t(lang, "conv.untitled")}
                  </button>
                  {active && (
                    <div className="flex gap-2 px-2" role="group" aria-label={t(lang, "conv.menuLabel")}>
                      <button type="button" onClick={() => startRename(conversation)} disabled={busy} className={button}>
                        {t(lang, "conv.rename")}
                      </button>
                      <button type="button" onClick={() => remove(conversation.id)} disabled={busy} className={button}>
                        {t(lang, "conv.delete")}
                      </button>
                    </div>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

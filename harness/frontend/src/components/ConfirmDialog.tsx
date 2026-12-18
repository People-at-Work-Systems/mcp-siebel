"use client";

// The user's yes/no before a tool that is not read-only runs. A native modal
// <dialog>: focus is trapped, Escape means "decline" (never "allow"), and the
// safe answer is the one focused first. The turn on the server waits for this
// answer — no answer for 5 minutes is a denial there too.

import { useEffect, useRef } from "react";
import { Lang, t } from "@/i18n";
import type { ToolItem } from "@/lib/model";

export default function ConfirmDialog({
  tool,
  lang,
  onAnswer,
}: {
  tool: ToolItem;
  lang: Lang;
  onAnswer: (approve: boolean) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const element = dialog.current;
    if (element !== null && !element.open) element.showModal();
  }, []);

  return (
    <dialog
      ref={dialog}
      data-testid="confirm-dialog"
      aria-labelledby="confirm-title"
      onCancel={(event) => {
        event.preventDefault();
        onAnswer(false);
      }}
      className="m-auto w-full max-w-lg rounded-xl border border-current/20 bg-background p-6 text-foreground backdrop:bg-black/50"
    >
      <h2 id="confirm-title" className="text-lg font-semibold">
        {t(lang, "confirm.title")}
      </h2>
      <p className="mt-2 text-sm">{t(lang, "confirm.body")}</p>
      <p className="mt-3">
        <code className="font-mono font-semibold">{tool.name}</code>
      </p>
      <pre className="mt-2 max-h-60 overflow-auto rounded-md bg-current/5 p-3 font-mono text-xs">
        {JSON.stringify(tool.arguments, null, 2)}
      </pre>
      <div className="mt-5 flex justify-end gap-3">
        <button
          type="button"
          autoFocus
          onClick={() => onAnswer(false)}
          className="rounded-md border border-current/30 px-4 py-2 text-sm focus-visible:outline-2 focus-visible:outline-offset-2"
        >
          {t(lang, "confirm.deny")}
        </button>
        <button
          type="button"
          onClick={() => onAnswer(true)}
          className="rounded-md bg-foreground px-4 py-2 text-sm text-background focus-visible:outline-2 focus-visible:outline-offset-2"
        >
          {t(lang, "confirm.approve")}
        </button>
      </div>
    </dialog>
  );
}

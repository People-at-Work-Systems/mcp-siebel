"use client";

// Page header: title, who is signed in, sign-out, language switch. Shared by
// the chat and the admin pages. `nav` is an optional extra link (the admin
// audit link, or the way back to the chat).

import type { ReactNode } from "react";
import { LANGUAGES, Lang, t } from "@/i18n";
import type { Me } from "@/lib/api";

export default function Header({
  lang,
  onLang,
  me,
  onSignOut,
  nav,
}: {
  lang: Lang;
  onLang: (value: Lang) => void;
  me: Me | null;
  onSignOut: () => void;
  nav?: ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-start justify-between gap-4 pb-4">
      <div>
        <h1 className="text-xl font-semibold">{t(lang, "app.title")}</h1>
        <p className="text-sm opacity-70">{t(lang, "app.subtitle")}</p>
      </div>
      <div className="flex flex-wrap items-center gap-4">
        {nav}
        {me !== null && (
          <div className="flex items-center gap-3 text-sm">
            <span data-testid="whoami">
              {t(lang, "session.signedInAs")} <strong>{me.username}</strong>
              {me.siebel_login ? ` (${me.siebel_login})` : ""}
            </span>
            <button
              type="button"
              onClick={onSignOut}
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
              onClick={() => onLang(value)}
              aria-pressed={lang === value}
              className="rounded-md border border-current/20 px-3 py-1 text-sm uppercase aria-pressed:bg-current/10 focus-visible:outline-2 focus-visible:outline-offset-2"
            >
              {value}
            </button>
          ))}
        </nav>
      </div>
    </header>
  );
}

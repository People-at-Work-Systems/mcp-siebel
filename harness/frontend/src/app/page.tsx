"use client";

// WP1 skeleton page: header with the language switcher, placeholder for the
// chat area. The real chat UI (streaming, Markdown, tool cards, conversation
// list) ships in WP5; the i18n plumbing here is final.

import { useEffect, useState } from "react";
import { LANGUAGES, Lang, initialLang, isLang, t } from "@/i18n";

const STORAGE_KEY = "harness.language";

export default function Page() {
  const [lang, setLang] = useState<Lang>("en");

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

  function choose(value: Lang) {
    setLang(value);
    window.localStorage.setItem(STORAGE_KEY, value);
  }

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-4xl flex-col gap-8 px-6 py-10">
      <header className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">{t(lang, "app.title")}</h1>
          <p className="mt-1 text-sm opacity-70">{t(lang, "app.subtitle")}</p>
        </div>
        <nav aria-label={t(lang, "common.language")} className="flex gap-2">
          {LANGUAGES.map((value) => (
            <button
              key={value}
              type="button"
              onClick={() => choose(value)}
              aria-pressed={lang === value}
              className="rounded-md border border-current/20 px-3 py-1 text-sm uppercase focus-visible:outline-2 focus-visible:outline-offset-2"
            >
              {value}
            </button>
          ))}
        </nav>
      </header>

      <section className="flex flex-1 flex-col items-center justify-center gap-4 rounded-xl border border-current/10 p-10 text-center">
        <p className="max-w-md text-sm opacity-70">{t(lang, "app.skeletonNote")}</p>
        <div className="mt-4 flex w-full max-w-md gap-2">
          <input
            type="text"
            disabled
            placeholder={t(lang, "chat.placeholder")}
            className="flex-1 rounded-md border border-current/20 bg-transparent px-3 py-2 text-sm"
          />
          <button
            type="button"
            disabled
            className="rounded-md border border-current/20 px-4 py-2 text-sm opacity-60"
          >
            {t(lang, "chat.send")}
          </button>
        </div>
      </section>
    </main>
  );
}

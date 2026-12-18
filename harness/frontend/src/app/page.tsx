"use client";

// WP1 skeleton page: header with the language switcher, placeholder for the
// chat area. The real chat UI (streaming, Markdown, tool cards, conversation
// list) ships in WP5; the i18n plumbing here is final.

import { useEffect, useState } from "react";
import { LANGUAGES, Lang, initialLang, isLang, t } from "@/i18n";

const STORAGE_KEY = "harness.language";

// What /api/me returns: who is signed in. Never a token — those stay on the
// server (the browser only holds an HttpOnly session cookie).
type Me = { username: string; siebel_login: string; roles: string[] };
type Session = { state: "checking" } | { state: "unavailable" } | { state: "signedIn"; me: Me };

export default function Page() {
  const [lang, setLang] = useState<Lang>("en");
  const [session, setSession] = useState<Session>({ state: "checking" });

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
    // Session gate (PLAN.md section 6.2): no session means /api/me answers
    // 401 and the browser goes to the BFF's login, which returns here.
    fetch("/api/me", { credentials: "same-origin" })
      .then(async (response) => {
        if (response.status === 401) {
          // /auth/login is a route of the BFF, not a page of this app: a full
          // navigation is the point (the browser leaves for the IdP).
          // eslint-disable-next-line @next/next/no-location-assign-relative-destination
          window.location.assign("/auth/login");
        } else if (response.ok) {
          setSession({ state: "signedIn", me: (await response.json()) as Me });
        } else {
          setSession({ state: "unavailable" });
        }
      })
      .catch(() => setSession({ state: "unavailable" }));
  }, []);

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

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-4xl flex-col gap-8 px-6 py-10">
      <header className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">{t(lang, "app.title")}</h1>
          <p className="mt-1 text-sm opacity-70">{t(lang, "app.subtitle")}</p>
        </div>
        <div className="flex items-center gap-4">
        {session.state === "signedIn" && (
          <div className="flex items-center gap-3 text-sm">
            <span>
              {t(lang, "session.signedInAs")} <strong>{session.me.username}</strong>
              {session.me.siebel_login ? ` (${session.me.siebel_login})` : ""}
            </span>
            <button
              type="button"
              onClick={signOut}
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
              className="rounded-md border border-current/20 px-3 py-1 text-sm uppercase focus-visible:outline-2 focus-visible:outline-offset-2"
            >
              {value}
            </button>
          ))}
        </nav>
        </div>
      </header>

      <section className="flex flex-1 flex-col items-center justify-center gap-4 rounded-xl border border-current/10 p-10 text-center">
        {session.state === "checking" && <p className="text-sm opacity-70">{t(lang, "session.checking")}</p>}
        {session.state === "unavailable" && (
          <p role="alert" className="text-sm">{t(lang, "session.unavailable")}</p>
        )}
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

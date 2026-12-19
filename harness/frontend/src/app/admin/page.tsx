"use client";

// The admin audit view (people with the harness-admin role). The BFF enforces
// the role — this page only shows what /api/admin/audit returns, and says so
// when the answer is 403.

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useState } from "react";
import Header from "@/components/Header";
import { t } from "@/i18n";
import { ApiError, AuditFilter, AuditPage, Me, getMe, listAudit, signOut } from "@/lib/api";
import { useLanguage } from "@/lib/useLanguage";

const PAGE_SIZE = 25;
const NO_FILTER: AuditFilter = { kind: "", user: "", tool: "", outcome: "" };

type Load = { state: "loading" } | { state: "forbidden" } | { state: "error" } | { state: "ready"; page: AuditPage };

export default function AdminPage() {
  const [lang, setLang] = useLanguage();
  const [me, setMe] = useState<Me | null>(null);
  const [draft, setDraft] = useState<AuditFilter>(NO_FILTER);
  const [applied, setApplied] = useState<AuditFilter>(NO_FILTER);
  const [offset, setOffset] = useState(0);
  const [load, setLoad] = useState<Load>({ state: "loading" });

  useEffect(() => {
    getMe()
      .then(setMe)
      .catch(() => undefined);
  }, []);

  const fetchPage = useCallback((filter: AuditFilter, from: number) => {
    listAudit(filter, PAGE_SIZE, from)
      .then((page) => setLoad({ state: "ready", page }))
      .catch((error: unknown) => {
        if (error instanceof ApiError && error.status === 403) setLoad({ state: "forbidden" });
        else if (!(error instanceof ApiError && error.status === 401)) setLoad({ state: "error" });
      });
  }, []);

  useEffect(() => {
    fetchPage(applied, offset);
  }, [applied, offset, fetchPage]);

  function apply(event: FormEvent) {
    event.preventDefault();
    setOffset(0);
    setApplied(draft);
  }

  function reset() {
    setDraft(NO_FILTER);
    setOffset(0);
    setApplied(NO_FILTER);
  }

  const field = "rounded-md border border-current/30 bg-transparent px-2 py-1 text-sm";
  const label = "flex flex-col gap-1 text-xs font-semibold uppercase opacity-80";

  return (
    <div className="mx-auto flex min-h-screen w-full max-w-7xl flex-col px-4 py-4">
      <Header
        lang={lang}
        onLang={setLang}
        me={me}
        onSignOut={() => void signOut()}
        nav={
          <Link href="/" className="rounded-md border border-current/20 px-3 py-1 text-sm" data-testid="back-to-chat">
            {t(lang, "nav.chat")}
          </Link>
        }
      />
      <main className="flex flex-col gap-4">
        <div>
          <h2 className="text-lg font-semibold">{t(lang, "admin.title")}</h2>
          <p className="text-sm opacity-70">{t(lang, "admin.intro")}</p>
        </div>

        {load.state === "forbidden" && (
          <p role="alert" data-testid="forbidden" className="text-sm">
            {t(lang, "admin.forbidden")}
          </p>
        )}
        {load.state === "error" && (
          <p role="alert" className="text-sm text-red-700 dark:text-red-400">
            {t(lang, "admin.loadError")}
          </p>
        )}

        {load.state !== "forbidden" && (
          <>
            <form onSubmit={apply} className="flex flex-wrap items-end gap-3" data-testid="audit-filters">
              <label className={label}>
                {t(lang, "admin.filterKind")}
                <select value={draft.kind} onChange={(e) => setDraft({ ...draft, kind: e.target.value })} className={field}>
                  <option value="">{t(lang, "admin.kindAll")}</option>
                  <option value="tool">{t(lang, "admin.kindTool")}</option>
                  <option value="guardrail">{t(lang, "admin.kindGuardrail")}</option>
                </select>
              </label>
              <label className={label}>
                {t(lang, "admin.filterUser")}
                <input value={draft.user} onChange={(e) => setDraft({ ...draft, user: e.target.value })} className={field} />
              </label>
              <label className={label}>
                {t(lang, "admin.filterTool")}
                <input value={draft.tool} onChange={(e) => setDraft({ ...draft, tool: e.target.value })} className={field} />
              </label>
              <label className={label}>
                {t(lang, "admin.filterOutcome")}
                <input value={draft.outcome} onChange={(e) => setDraft({ ...draft, outcome: e.target.value })} className={field} />
              </label>
              <button type="submit" className="rounded-md bg-foreground px-3 py-1.5 text-sm text-background">
                {t(lang, "admin.apply")}
              </button>
              <button type="button" onClick={reset} className="rounded-md border border-current/30 px-3 py-1.5 text-sm">
                {t(lang, "admin.reset")}
              </button>
            </form>

            {load.state === "ready" && (
              <>
                <div className="overflow-x-auto">
                  <table className="min-w-full border-collapse text-sm" data-testid="audit-table">
                    <thead>
                      <tr>
                        {(["colTime", "colUser", "colType", "colName", "colOutcome", "colSummary", "colDuration"] as const).map((key) => (
                          <th key={key} scope="col" className="border border-current/20 bg-current/5 px-3 py-1.5 text-left font-semibold">
                            {t(lang, `admin.${key}`)}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {load.page.items.map((item) => (
                        <tr key={item.id} data-testid="audit-row">
                          <td className="border border-current/20 px-3 py-1.5 whitespace-nowrap">{item.time.replace("T", " ")}</td>
                          <td className="border border-current/20 px-3 py-1.5">{item.user}</td>
                          <td className="border border-current/20 px-3 py-1.5">
                            {item.kind === "tool" ? t(lang, "admin.kindTool") : t(lang, "admin.kindGuardrail")}
                          </td>
                          <td className="border border-current/20 px-3 py-1.5 font-mono">{item.name}</td>
                          <td className="border border-current/20 px-3 py-1.5">{item.outcome}</td>
                          <td className="border border-current/20 px-3 py-1.5 font-mono text-xs break-all">{item.summary}</td>
                          <td className="border border-current/20 px-3 py-1.5 whitespace-nowrap">
                            {item.duration_ms === null ? "" : `${item.duration_ms} ms`}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {load.page.items.length === 0 && <p className="text-sm opacity-70">{t(lang, "admin.empty")}</p>}
                <div className="flex items-center gap-3 text-sm">
                  <span data-testid="audit-total">
                    {t(lang, "admin.total")}: {load.page.total}
                  </span>
                  <button
                    type="button"
                    disabled={offset === 0}
                    onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                    className="rounded-md border border-current/30 px-3 py-1 disabled:opacity-40"
                  >
                    {t(lang, "admin.prev")}
                  </button>
                  <button
                    type="button"
                    disabled={offset + PAGE_SIZE >= load.page.total}
                    onClick={() => setOffset(offset + PAGE_SIZE)}
                    className="rounded-md border border-current/30 px-3 py-1 disabled:opacity-40"
                  >
                    {t(lang, "admin.next")}
                  </button>
                </div>
              </>
            )}
          </>
        )}
      </main>
    </div>
  );
}

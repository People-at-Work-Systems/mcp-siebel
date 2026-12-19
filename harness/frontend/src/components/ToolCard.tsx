"use client";

// One tool call as a collapsible card: name and status in the summary,
// arguments and (truncated) result inside. Collapsed by default — the
// answer matters more than the plumbing — but one click shows exactly what
// the assistant asked Siebel and what came back.

import { Lang, MessageKey, t } from "@/i18n";
import type { ToolItem } from "@/lib/model";

function statusKey(tool: ToolItem): MessageKey {
  if (tool.status === "running") return "tool.running";
  if (tool.status === "awaiting") return "tool.awaiting";
  if (tool.status === "interrupted") return "tool.interrupted";
  if (tool.refused) return "tool.refused";
  if (tool.confirmation === "denied") return "tool.denied";
  return tool.isError ? "tool.failed" : "tool.done";
}

const RESULT_PREVIEW_CHARS = 4000;

export default function ToolCard({ tool, lang }: { tool: ToolItem; lang: Lang }) {
  const failed = tool.isError || tool.status === "interrupted";
  const preview =
    tool.content.length > RESULT_PREVIEW_CHARS ? `${tool.content.slice(0, RESULT_PREVIEW_CHARS)}…` : tool.content;
  return (
    <details
      data-testid="tool-card"
      data-tool={tool.name}
      data-status={tool.status}
      className="rounded-lg border border-current/15 text-sm"
    >
      <summary className="flex cursor-pointer flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 focus-visible:outline-2 focus-visible:outline-offset-2">
        <span className="opacity-60">{t(lang, "tool.label")}</span>
        <code className="font-mono font-semibold">{tool.name}</code>
        <span
          className={`rounded-full border px-2 py-0.5 text-xs ${failed ? "border-red-600/50 text-red-700 dark:text-red-400" : "border-current/20 opacity-80"}`}
        >
          {t(lang, statusKey(tool))}
        </span>
        {tool.confirmation === "approved" && <span className="text-xs opacity-70">{t(lang, "tool.approved")}</span>}
        {tool.durationMs !== undefined && <span className="text-xs opacity-60">{tool.durationMs} ms</span>}
      </summary>
      <div className="space-y-3 border-t border-current/10 px-3 py-3">
        <div>
          <div className="mb-1 text-xs font-semibold uppercase opacity-60">{t(lang, "tool.arguments")}</div>
          <pre className="overflow-x-auto rounded-md bg-current/5 p-2 font-mono text-xs">
            {JSON.stringify(tool.arguments, null, 2)}
          </pre>
        </div>
        <div>
          <div className="mb-1 text-xs font-semibold uppercase opacity-60">{t(lang, "tool.result")}</div>
          {preview === "" ? (
            <p className="text-xs opacity-60">{t(lang, "tool.noResult")}</p>
          ) : (
            <pre className="max-h-72 overflow-auto rounded-md bg-current/5 p-2 font-mono text-xs whitespace-pre-wrap">
              {preview}
            </pre>
          )}
          {tool.truncated && <p className="mt-1 text-xs opacity-70">{t(lang, "tool.truncated")}</p>}
        </div>
      </div>
    </details>
  );
}

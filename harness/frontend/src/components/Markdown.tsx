"use client";

// Renders the assistant's Markdown, GFM tables included. Two deliberate
// restrictions, because the text comes from a model that reads CRM data:
//  - no raw HTML (react-markdown's default: HTML is shown as text);
//  - no images: an image URL the model emits would make the browser call
//    that host on its own, which is a way to leak data out of a chat. The
//    alt text is shown instead.
// Links open in a new tab without referrer.

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

export default function Markdown({ text }: { text: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          img: ({ alt }) => <span>{alt ?? ""}</span>,
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noopener noreferrer" className="underline">
              {children}
            </a>
          ),
          table: ({ children }) => (
            <div className="my-3 overflow-x-auto">
              <table className="min-w-full border-collapse text-sm">{children}</table>
            </div>
          ),
          th: ({ children }) => (
            <th className="border border-current/20 bg-current/5 px-3 py-1.5 text-left font-semibold">{children}</th>
          ),
          td: ({ children }) => <td className="border border-current/20 px-3 py-1.5 align-top">{children}</td>,
          code: ({ children }) => (
            <code className="rounded bg-current/10 px-1 py-0.5 font-mono text-[0.9em]">{children}</code>
          ),
          pre: ({ children }) => (
            <pre className="my-3 overflow-x-auto rounded-md bg-current/5 p-3 font-mono text-sm">{children}</pre>
          ),
          ul: ({ children }) => <ul className="my-2 list-disc pl-6">{children}</ul>,
          ol: ({ children }) => <ol className="my-2 list-decimal pl-6">{children}</ol>,
          p: ({ children }) => <p className="my-2 first:mt-0 last:mb-0">{children}</p>,
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}
